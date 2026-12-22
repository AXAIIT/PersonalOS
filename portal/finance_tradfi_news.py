"""Public official notices for the traditional-finance news feed."""

from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from threading import Lock
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup
from django.core.cache import cache


FEEDS = (
    ("us", "美联储", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("us", "纳斯达克交易所", "https://www.nasdaqtrader.com/rss.aspx?categorylist=0&feed=currentheadlines"),
    ("hk", "香港交易所", "https://www.hkex.com.hk/Services/RSS-Feeds/News-Releases?sc_lang=zh-HK"),
    ("hk", "香港交易所监管公告", "https://www.hkex.com.hk/Services/RSS-Feeds/regulatory-announcements?sc_lang=zh-HK"),
)
MAX_BYTES = 1024 * 1024
PAGE_SIZE = 12
_refresh_lock = Lock()


def _feed(region, source, url):
    try:
        with requests.get(url, stream=True, timeout=(3, 5), allow_redirects=False) as response:
            if response.status_code != 200:
                return []
            body = bytearray()
            for chunk in response.iter_content(8192):
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    return []
        xml = body.decode("utf-8-sig")
        if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
            return []
        root = ElementTree.fromstring(xml)
    except (requests.RequestException, ElementTree.ParseError, UnicodeDecodeError):
        return []
    posts = []
    origin = urlsplit(url).netloc
    for item in root.findall("./channel/item")[:60]:
        href = item.findtext("link", "").strip()
        try:
            link = urlsplit(urljoin(url, href)) if href else None
        except ValueError:
            continue
        if link is None or link.scheme not in {"http", "https"} or link.netloc != origin:
            continue
        link = link._replace(scheme="https").geturl()
        title = item.findtext("title", "").strip()
        try:
            published = parsedate_to_datetime(item.findtext("pubDate", ""))
            if published.tzinfo is None:
                continue
        except (ValueError, OverflowError, TypeError):
            continue
        if not title:
            continue
        summary = BeautifulSoup(item.findtext("description", ""), "html.parser").get_text(" ", strip=True)
        posts.append({"id": link, "url": link, "author": source, "date": int(published.timestamp()),
                      "title": title, "text": summary[:240], "region": region})
    return posts


def market_news(category, page):
    key = "finance:tradfi-news:v1"
    with _refresh_lock:
        result = cache.get(key)
        if result is None:
            with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
                feeds = list(pool.map(lambda feed: _feed(*feed), FEEDS))
            stale = cache.get(key + ":backup", {})
            healthy = {feed[2]: posts for feed, posts in zip(FEEDS, feeds) if posts}
            saved = {**stale, **healthy}
            if healthy:
                cache.set(key + ":backup", saved, 86400)
            result = {"feeds": saved, "stale": len(healthy) < len(FEEDS)}
            cache.set(key, result, 60 if result["stale"] else 300)
    posts = {post["id"]: post for feed in result["feeds"].values() for post in feed
             if category == "latest" or post["region"] == category}
    ordered = sorted(posts.values(), key=lambda post: (-post["date"], post["id"]))
    start = page * PAGE_SIZE
    return {"state": "ok" if ordered else "unavailable", "posts": ordered[start:start + PAGE_SIZE],
            "stale": result["stale"], "nextPage": page + 1 if start + PAGE_SIZE < len(ordered) else None}
