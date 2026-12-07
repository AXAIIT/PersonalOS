from collections import Counter, defaultdict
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
from portal.papernotes_guides import DOC_PATH, FORMAT_VERSION, guide_targets, parse_guide, save_guides


AGENT = "PersonalOS academic reader"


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
        for url in PaperNotesGuide.objects.values_list("source_url", flat=True).iterator():
            remaining.pop(url, None)
        with requests.Session() as http:
            http.headers["User-Agent"] = AGENT
            try:
                self.backfill(http, remaining, options["apply"], options["report"])
            except (requests.RequestException, OSError, ValueError, ElementTree.ParseError) as exc:
                raise CommandError(str(exc)) from exc

    def backfill(self, http, remaining, apply, report):
        robots = RobotFileParser()
        response = http.get(ORIGIN + "robots.txt", timeout=15)
        response.raise_for_status()
        robots.parse(response.text.splitlines())
        delay = max(1.0, robots.crawl_delay(AGENT) or 0)
        last_request = monotonic()

        def fetch(url):
            nonlocal last_request
            if not url.startswith(ORIGIN) or not robots.can_fetch(AGENT, url):
                raise ValueError(f"站点抓取规则不允许访问 {url}")
            sleep(max(0, delay - (monotonic() - last_request)))
            last_request = monotonic()
            return http.get(url, timeout=(8, 20), allow_redirects=False)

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

        outcomes = Counter()
        for number, item in enumerate((entry for entry in plan if entry["url"]), 1):
            url = item["url"]
            try:
                page = fetch(url)
                if page.status_code in (429, 503):
                    raise CommandError(f"上游返回 HTTP {page.status_code}，已保存先前成果，稍后可重跑。")
                if page.is_redirect:
                    redirect = urljoin(url, page.headers["Location"])
                    if article_path(redirect):
                        url = redirect
                        page = fetch(url)
                if page.status_code == 200:
                    raw = page.content
                    guide = parse_guide(raw, url, item["title"], hosted=True)
                    result = "已导入" if guide else "正文或题名待复核"
                    if guide:
                        digest = sha256(FORMAT_VERSION + raw).hexdigest()
                        save_guides([PaperNotesGuide(source_url=item["original"], origin_url=url,
                                                     source_digest=digest, **guide)])
                else:
                    result = f"HTTP {page.status_code}"
            except (requests.RequestException, ValueError) as exc:
                result = str(exc)
            outcomes[result] += 1
            if report:
                with report.with_suffix(".jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps({**item, "result": result}, ensure_ascii=False) + "\n")
            if number % 25 == 0:
                self.stdout.write(f"已请求 {number} 篇 · {dict(outcomes)}")
                self.stdout.flush()
        self.stdout.write(f"最终结果 {dict(outcomes)}")
