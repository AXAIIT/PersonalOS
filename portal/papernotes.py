"""Read bibliographic fields from a locally captured PaperNotes catalogue."""
from collections import Counter
from html import unescape
import json
import re
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from django.db import transaction
from django.utils import timezone

from .models import Change, Operation, Record, Revision
from .paper_data import folded, validate_paper


ORIGIN = "https://papernotes.org/"


def clean_title(value):
    return " ".join(unescape(value).removeprefix("[论文解读]").split())


def topic_names(snapshot, editions):
    labels = {}
    for edition in sorted(editions):
        with (snapshot / (edition + ".html")).open("rb") as source:
            page = BeautifulSoup(source, "html.parser", from_encoding="utf-8")
        for heading in page.select("article h2[id]"):
            name = re.sub(r"\s*\(\d[\d,]*\)\s*¶?$", "", heading.get_text(" ", strip=True)).rstrip("¶ ")
            first = next((index for index, character in enumerate(name) if character.isalnum()), 0)
            if name:
                labels.setdefault(heading["id"], name[first:])
    return labels


def load_catalogue(snapshot, year):
    pattern = re.compile(rf"([A-Za-z]+{year})/([a-zA-Z0-9_.-]+)/([^/?#]+)/")
    with (snapshot / "search_index.json").open(encoding="utf-8") as source:
        documents = json.load(source)["docs"]
    indexed = {row["location"]: clean_title(row["title"]) for row in documents
               if pattern.fullmatch(row["location"])}
    sitemap = set()
    for element in ElementTree.parse(snapshot / "sitemap.xml").findall(".//{*}loc"):
        location = urlsplit(element.text or "")
        key = location.path.lstrip("/")
        if location.hostname == "papernotes.org" and pattern.fullmatch(key):
            sitemap.add(key)
    if not sitemap:
        raise ValueError(f"站点地图中没有 {year} 年的论文。")
    for path in sorted(snapshot.glob("missing-*.html")):
        with path.open("rb") as source:
            page = BeautifulSoup(source, "html.parser", from_encoding="utf-8")
        canonical = page.select_one("link[rel=canonical]")
        heading = page.select_one("article h1")
        if canonical and heading:
            key = urlsplit(canonical["href"]).path.lstrip("/")
            if key in sitemap and canonical["href"].startswith(ORIGIN):
                header_link = heading.select_one(".headerlink")
                if header_link:
                    header_link.decompose()
                indexed.setdefault(key, clean_title(heading.get_text(" ", strip=True)))
    missing = sorted(location for location in sitemap if not indexed.get(location))
    if missing:
        raise ValueError("未能核对标题的站点地图条目：" + "、".join(missing[:10]) + f"（共 {len(missing)} 条）")

    editions = {location.split("/", 1)[0] for location in sitemap}
    labels = topic_names(snapshot, editions)
    merged = {}
    for location in sorted(sitemap):
        edition, topic, _ = pattern.fullmatch(location).groups()
        venue = edition[:-4]
        title = indexed[location]
        key = (folded(venue), folded(title))
        group = merged.setdefault(key, {
            "title": title, "venue": venue, "year": year,
            "reference_url": ORIGIN + location, "metadata_source": "PaperNotes · 书目索引",
            "topics": [], "body": "", "files": [],
        })
        label = labels.get(topic, topic.replace("_", " "))
        if label not in group["topics"]:
            group["topics"].append(label)
    for item in merged.values():
        if not (0 < len(item["title"]) <= 240):
            raise ValueError("书目标题为空或超出 240 字符：" + item["reference_url"])
        validate_paper(item, published=True)
    return list(merged.values()), Counter(location.split("/")[0][:-4] for location in sitemap)


def record_key(data):
    return folded(data.get("venue", "")), data.get("year"), folded(data.get("title", ""))


@transaction.atomic
def import_catalogue(items, *, apply=False, drafts=False):
    identities = set()
    references = set()
    ids = set()
    for entry in Record.objects.filter(kind="papers").values("id", "draft", "live").iterator():
        ids.add(entry["id"])
        for item in (entry["draft"], entry["live"]):
            if item:
                identities.add(record_key(item))
                references.add(item.get("reference_url"))
    stamp = timezone.now()
    records = []
    counts = Counter()
    for item in items:
        key = uuid5(NAMESPACE_URL, "personalos:papernotes:" + item["reference_url"])
        if key in ids or item["reference_url"] in references or record_key(item) in identities:
            continue
        records.append(Record(id=key, kind="papers", title=item["title"], draft=item,
                              live=None if drafts else item, version=1, live_updated=None if drafts else stamp))
        counts[item["venue"]] += 1
    if apply and records:
        Record.objects.bulk_create(records, batch_size=300)
        Revision.objects.bulk_create(
            [Revision(record=record, number=1, title=record.title, data=record.snapshot()) for record in records],
            batch_size=300,
        )
        Change.objects.bulk_create(
            [Change(record=record, version=1, data=record.snapshot()) for record in records], batch_size=300,
        )
        if drafts:
            Operation.objects.bulk_create(
                [Operation(record=record, seq=1, action="draft", data=record.snapshot()) for record in records],
                batch_size=300,
            )
    return counts
