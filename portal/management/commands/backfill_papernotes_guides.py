from collections import Counter, defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from django.core.management.base import BaseCommand, CommandError
import requests

from portal.models import PaperNotesGuide
from portal.paper_data import folded
from portal.papernotes import ORIGIN, clean_title
from portal.papernotes_guides import DOC_PATH, FORMAT_VERSION, guide_targets, parse_guide, save_guides, valid_guide_sections


AGENT = "PersonalOS academic reader"
RETRY_STATUSES = {408, 429, 500, 502, 503, 504}
RETRY_DELAYS = (5, 20, 60)


def retry_delay(value, default):
    if not value:
        return default
    if value.strip().isascii() and value.strip().isdigit():
        return max(default, int(value))
    try:
        deadline = parsedate_to_datetime(value)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        return max(default, (deadline - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return default


def article_path(url):
    if urlsplit(url).netloc == "papernotes.org" and url.startswith(ORIGIN):
        return DOC_PATH.fullmatch(unquote(url.removeprefix(ORIGIN)))
    return None


class Command(BaseCommand):
    help = "核查中文站现行书目并补入缺失的解读。可断点重跑，默认仅核查索引。"

    def add_arguments(self, parser):
        parser.add_argument("--year", type=int, default=2026)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--report", type=Path, help="保存逐条核查结果，便于复查和断点重跑")

    def handle(self, *args, **options):
        remaining = guide_targets(options["year"])
        for url, sections in PaperNotesGuide.objects.values_list("source_url", "sections").iterator():
            if valid_guide_sections(sections):
                remaining.pop(url, None)
        if not remaining:
            self.stdout.write("目标书目已全部入库。")
            return
        with requests.Session() as http:
            http.headers["User-Agent"] = AGENT
            try:
                self.backfill(http, remaining, options["apply"], options["report"])
            except (requests.RequestException, OSError, ValueError, ElementTree.ParseError) as exc:
                raise CommandError(str(exc)) from exc

    def backfill(self, http, remaining, apply, report):
        robots = RobotFileParser()
        delay = 1.0
        last_request = monotonic() - delay

        def fetch(url, *, check_robots=True):
            nonlocal last_request
            if not url.startswith(ORIGIN) or (check_robots and not robots.can_fetch(AGENT, url)):
                raise ValueError(f"站点抓取规则不允许访问 {url}")
            for backoff in (*RETRY_DELAYS, None):
                sleep(max(0, delay - (monotonic() - last_request)))
                last_request = monotonic()
                try:
                    page = http.get(url, timeout=(8, 20), allow_redirects=False)
                except (requests.ConnectionError, requests.Timeout) as exc:
                    if backoff is None:
                        raise
                    wait = backoff
                    reason = type(exc).__name__
                else:
                    if page.status_code not in RETRY_STATUSES:
                        return page
                    reason = f"HTTP {page.status_code}"
                    wait = retry_delay(page.headers.get("Retry-After"), backoff or RETRY_DELAYS[-1])
                self.stdout.write(f"{reason} · {wait:g} 秒后{'重试' if backoff is not None else '继续'} · {url}")
                self.stdout.flush()
                sleep(wait)
                if backoff is None:
                    return page

        response = fetch(ORIGIN + "robots.txt", check_robots=False)
        response.raise_for_status()
        robots.parse(response.text.splitlines())
        delay = max(delay, robots.crawl_delay(AGENT) or 0)

        sitemap = fetch(ORIGIN + "sitemap.xml")
        sitemap.raise_for_status()
        locations = {loc.text for loc in ElementTree.fromstring(sitemap.content).findall(".//{*}loc") if loc.text}
        search = fetch(ORIGIN + "search/search_index.json")
        search.raise_for_status()
        by_title = defaultdict(list)
        for item in search.json()["docs"]:
            url = ORIGIN + item["location"]
            route = article_path(url)
            if route and url in locations:
                by_title[route[1], folded(clean_title(item["title"]))].append(url)

        plan = []
        counts = Counter()
        for original, title in remaining.items():
            route = article_path(original)
            candidates = by_title.get((route[1], folded(title)), [])
            if original in locations:
                url, result = original, "现行地址"
            elif len(candidates) == 1:
                url, result = candidates[0], "已变更地址"
            else:
                url, result = "", "需复核重名" if candidates else "现行索引未找到"
            counts[result] += 1
            plan.append({"original": original, "title": title, "url": url, "match": result})
        self.stdout.write(f"缺少解读 {len(remaining)} 篇 · {dict(counts)} · 请求间隔 {delay:g} 秒")
        self.stdout.flush()
        if report:
            report.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        if not apply:
            return

        pending = [entry for entry in plan if entry["url"]]
        totals = Counter()
        for round_number in range(1, 4):
            if not pending:
                break
            retry = []
            for number, item in enumerate(pending, 1):
                result, detail, temporary = self.import_page(fetch, item)
                if temporary:
                    retry.append(item)
                else:
                    totals[result] += 1
                if report:
                    with report.with_suffix(".jsonl").open("a", encoding="utf-8") as log:
                        log.write(json.dumps({**item, "round": round_number, "result": result, "detail": detail},
                                             ensure_ascii=False) + "\n")
                if number % 25 == 0 or number == len(pending):
                    self.stdout.write(f"第 {round_number} 轮 {number}/{len(pending)} · {dict(totals)} · 本轮待重试 {len(retry)} 篇")
                    self.stdout.flush()
            pending = retry
            if pending and round_number < 3:
                sleep(60)
        self.stdout.write(f"最终结果 {dict(totals)} · 仍需重试 {len(pending)} 篇 · 索引待复核 {sum(not item['url'] for item in plan)} 篇")

    def import_page(self, fetch, item):
        url = item["url"]
        try:
            page = fetch(url)
            if page.is_redirect:
                redirect = urljoin(url, page.headers["Location"])
                if article_path(redirect):
                    url = redirect
                    page = fetch(url)
            if page.status_code != 200:
                return f"HTTP {page.status_code}", url, page.status_code in RETRY_STATUSES
            raw = page.content
            guide = parse_guide(raw, url, item["title"], hosted=True)
            if not guide:
                return "正文或题名待复核", url, False
            digest = sha256(FORMAT_VERSION + raw).hexdigest()
            save_guides([PaperNotesGuide(source_url=item["original"], origin_url=url, source_digest=digest, **guide)])
            return "已导入", url, False
        except requests.RequestException as exc:
            return "网络请求失败", str(exc), True
        except ValueError as exc:
            return "网址或正文待复核", str(exc), False
