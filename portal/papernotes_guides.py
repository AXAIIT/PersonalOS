from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
from itertools import chain
import re
from urllib.parse import unquote, urljoin, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup, SoupStrainer, Tag
from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin

from .content import safe_url
from .diagrams import mermaid_block
from .models import PaperNotesGuide, Record
from .paper_data import folded
from .papernotes import ORIGIN, clean_title


LIBRARY_SOURCE = "PaperNotes · 书目索引"
SITE_LICENSE = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
FORMAT_VERSION = b"papernotes-guide-1"
MAX_NOTE_BYTES = 2_000_000
RELATED_LABELS = {"相关论文", "同主题论文"}
DOC_PATH = re.compile(r"([A-Za-z]+\d{4})/([\w.-]+)/([\w.-]+)/\Z")
FRONT_MATTER = re.compile(r"\A---\s*\n.*?\n---[ \t]*\n", re.DOTALL)
HTML_TAGS = set("p br ul ol li b strong em i u s del sub sup blockquote pre code h1 h2 h3 h4 h5 h6 a span div table thead tbody tfoot tr th td caption hr details summary dl dt dd".split())


def guide_reference(item):
    url = item.get("reference_url") or ""
    if item.get("metadata_source") == LIBRARY_SOURCE and url.startswith(ORIGIN):
        if DOC_PATH.fullmatch(unquote(url.removeprefix(ORIGIN))):
            return url
    return ""


def guide_targets(year):
    targets = {}
    papers = Record.objects.filter(kind="papers", deleted=False, live__isnull=False)
    for data in papers.values_list("live", flat=True).iterator():
        url = guide_reference(data)
        if url and data.get("year") == year:
            targets[url] = data["title"]
    return targets


def without_nested_recommendations(html):
    if not any(label in html for label in RELATED_LABELS):
        return html
    fragment = BeautifulSoup(html, "html.parser")
    for heading in fragment.find_all(["h2", "h3"]):
        if heading.get_text(strip=True) not in RELATED_LABELS:
            continue
        wrapper = heading.parent
        for sibling in heading.find_next_siblings():
            if sibling.name not in {"ul", "ol"}:
                break
            sibling.decompose()
        heading.decompose()
        if wrapper.name == "div" and not wrapper.find(True) and not wrapper.get_text(strip=True):
            wrapper.decompose()
    return str(fragment)


def guide_reading_parts(guide):
    intro = without_nested_recommendations(guide.intro)
    sections = []
    for section in guide.sections:
        if section["label"] in RELATED_LABELS:
            # Archived Markdown may have examples after the generated recommendation list.
            fragment = BeautifulSoup(section["html"], "html.parser")
            trailing_code = "".join(str(block) for block in fragment.find_all("pre"))
            if sections:
                sections[-1]["html"] += trailing_code
            else:
                intro += trailing_code
        else:
            html = without_nested_recommendations(section["html"])
            if html.strip():
                sections.append(dict(section, html=html))
    return intro, sections


def valid_guide_sections(sections):
    return isinstance(sections, list) and bool(sections) and all(
        isinstance(section, dict)
        and all(isinstance(section.get(key), str) and section[key].strip() for key in ("anchor", "label", "html"))
        for section in sections
    ) and len({section["anchor"] for section in sections}) == len(sections)


def katex_delimiters(value, options):
    opening, closing = (r"\[", r"\]") if options["display_mode"] else (r"\(", r"\)")
    return opening + escape(value) + closing


MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table").use(
    dollarmath_plugin, renderer=katex_delimiters,
)


def source_link(source_url, value):
    if value:
        try:
            url = urljoin(source_url, value)
        except ValueError:
            return ""
        if safe_url(url):
            return url
    return ""


def clean_markup(document, root, source_url):
    for tag in root.select("script, style, iframe, object, embed, svg, math, button, form, nav, aside, .headerlink"):
        if tag.name:
            tag.decompose()
    for tag in list(root.find_all(True)):
        if tag.name == "img":
            # Keep a reference to source media without copying or hotlinking it.
            href = source_link(source_url, tag.get("src"))
            label = tag.get("alt") or "查看来源图片"
            if href:
                link = document.new_tag("a", href=href, rel="noopener noreferrer")
                link.string = label
                tag.replace_with(link)
            else:
                tag.replace_with(label)
            continue
        if tag.name not in HTML_TAGS:
            tag.unwrap()
            continue
        attrs = dict(tag.attrs)
        is_diagram = tag.name == "pre" and mermaid_block(tag)
        tag.attrs.clear()
        if is_diagram:
            tag["data-paper-mermaid"] = ""
        if tag.name == "a":
            href = source_link(source_url, attrs.get("href"))
            if href:
                tag["href"] = href
                tag["rel"] = "noopener noreferrer"
        if tag.name == "table":
            wrapper = document.new_tag("div", attrs={"class": "paper-table-scroll", "tabindex": "0",
                                                      "role": "region", "aria-label": "PaperNotes 表格"})
            tag.wrap(wrapper)


def parse_guide(raw, url, title, *, hosted=False):
    if len(raw) > MAX_NOTE_BYTES:
        return None
    if hosted:
        soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8", parse_only=SoupStrainer(["article", "link"]))
        canonical = soup.select_one('link[rel="canonical"]')
        article = soup.select_one("article")
        if not canonical or unquote(canonical.get("href", "")) != unquote(url) or article is None:
            return None
    else:
        markdown = raw.decode("utf-8-sig")
        rendered = MARKDOWN.render(FRONT_MATTER.sub("", markdown, count=1))
        soup = BeautifulSoup(rendered, "html.parser")
        article = soup

    clean_markup(soup, article, url)
    heading = article.find("h1", recursive=False)
    if heading is None:
        return None
    titles = {folded(clean_title(heading.get_text(separator))) for separator in ("", " ")}
    clean_target = re.split(r"\s*<p>\s*会议\s*[:：]", title, maxsplit=1)[0].strip()
    if folded(clean_target) not in titles:
        return None

    intro, sections = [], []
    for block in heading.next_siblings:
        if not isinstance(block, Tag):
            continue
        if block.name == "h2":
            label = block.get_text(" ", strip=True).strip("¶ ")
            if label:
                sections.append({"anchor": f"paper-pn-{len(sections) + 1}", "label": label, "parts": []})
        else:
            (sections[-1]["parts"] if sections else intro).append(str(block))
    sections = [{"anchor": section["anchor"], "label": section["label"], "html": "".join(section["parts"])}
                for section in sections if section["parts"]]
    return {"intro": "".join(intro), "sections": sections} if sections else None


def snapshot_index(archive):
    root = next(iter(archive.namelist()), "").split("/", 1)[0]
    match = re.fullmatch(r"Paper-Notes-([0-9a-f]{40})", root)
    if not match:
        raise ValueError("请使用来自 PaperNotes GitHub 固定提交的源码 ZIP。")
    license_text = archive.read(root + "/LICENSE").decode("utf-8")
    if "Attribution-NonCommercial-ShareAlike 4.0" not in license_text or "zhaoyang97" not in license_text:
        raise ValueError("PaperNotes 快照的署名或许可证与导入约定不符。")
    by_slug = defaultdict(list)
    for member in archive.infolist():
        parts = member.filename.split("/")
        if (len(parts) == 5 and parts[:2] == [root, "docs"] and parts[-1].endswith(".md")
                and member.file_size <= MAX_NOTE_BYTES):
            by_slug[parts[2], parts[-1][:-3]].append(member)
    return match[1], by_slug


def import_guides(snapshot, html_cache, year, *, apply=False, progress=None):
    targets = guide_targets(year)
    existing = dict(PaperNotesGuide.objects.values_list("source_url", "source_digest"))
    totals = defaultdict(Counter)
    pending = []
    with ZipFile(snapshot) as archive:
        revision, sources = snapshot_index(archive)
        for number, (url, title) in enumerate(targets.items(), 1):
            edition, topic, slug = DOC_PATH.fullmatch(unquote(url.removeprefix(ORIGIN))).groups()
            candidates = sources.get((edition, slug), ())
            ordered = sorted(candidates, key=lambda member: member.filename.split("/")[3] != topic)
            file = html_cache / (sha256(url.encode("utf-8")).hexdigest() + ".html") if html_cache else None
            cached = [(file.read_bytes(), "")] if file and file.is_file() and file.stat().st_size <= MAX_NOTE_BYTES else []
            for raw, version in chain(cached, ((archive.read(member), revision) for member in ordered)):
                digest = sha256(FORMAT_VERSION + version.encode("ascii") + raw).hexdigest()
                if existing.get(url) == digest:
                    totals[edition]["unchanged"] += 1
                    break
                guide = parse_guide(raw, url, title, hosted=not version)
                if guide:
                    totals[edition]["archive" if version else "hosted"] += 1
                    if apply:
                        pending.append(PaperNotesGuide(source_url=url, revision=version, source_digest=digest, **guide))
                    break
            else:
                totals[edition]["unmatched"] += 1
            if len(pending) >= 300:
                save_guides(pending)
                pending.clear()
            if progress and number % 1000 == 0:
                progress(number, len(targets))
    if pending:
        save_guides(pending)
    return revision, totals


def save_guides(items):
    PaperNotesGuide.objects.bulk_create(items, update_conflicts=True, unique_fields=["source_url"],
                                       update_fields=["revision", "source_digest", "intro", "sections", "origin_url"])
