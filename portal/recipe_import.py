"""Fetch a single public recipe page, then parse structured data locally."""

import ipaddress
import json
import re
import socket
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import urllib3
from bs4 import BeautifulSoup

from .recipe_data import integer


MAX_BYTES = 2 * 1024 * 1024
RESOLVER = ThreadPoolExecutor(max_workers=4, thread_name_prefix="recipe-dns")
DNS_SLOTS = BoundedSemaphore(4)
TRACKING = {"fbclid", "gclid", "msclkid"}


def location(url, *, https_only=False):
    if not isinstance(url, str) or len(url) > 2000 or re.search(r"[\x00-\x20\\]", url):
        raise ValueError("请输入有效的网页网址。")
    try:
        parts = urlsplit(url)
        host = parts.hostname.encode("idna").decode("ascii").lower().rstrip(".") if parts.hostname else ""
        port = parts.port
    except (UnicodeError, ValueError) as exc:
        raise ValueError("网页网址的主机或端口无效。") from exc
    protocols = {"https"} if https_only else {"https", "http"}
    if parts.scheme not in protocols or not host or parts.username is not None or (
            https_only and (port not in (None, 443) or "." not in host or ":" in host)):
        raise ValueError("请输入公开的 HTTPS 菜谱网页链接。")
    return parts, host


def canonical_url(url):
    parts, host = location(url)
    default = 443 if parts.scheme == "https" else 80
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.casefold().startswith("utm_") and k.casefold() not in TRACKING]
    authority = f"[{host}]" if ":" in host else host
    if parts.port and parts.port != default:
        authority += f":{parts.port}"
    return urlunsplit((parts.scheme, authority, parts.path or "/", urlencode(query), ""))


def public_addresses(host, deadline):
    if not DNS_SLOTS.acquire(blocking=False):
        raise ValueError("导入服务忙，请稍后重试。")
    pending = RESOLVER.submit(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    pending.add_done_callback(lambda future: DNS_SLOTS.release())
    records = pending.result(timeout=max(0, deadline - monotonic()))
    addresses = list(dict.fromkeys(record[4][0] for record in records))
    if not addresses or any(not ipaddress.ip_address(address).is_global or
                            ipaddress.ip_address(address).is_multicast for address in addresses):
        raise ValueError("自动导入只访问公开的 HTTPS 网页。")
    return addresses


def fetch(url):
    deadline = monotonic() + 12
    for hop in range(4):
        parts, host = location(url, https_only=True)
        addresses = public_addresses(host, deadline)
        address = next((ip for ip in addresses if ":" not in ip), addresses[0])
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        pool = urllib3.HTTPSConnectionPool(address, port=443, server_hostname=host, assert_hostname=host,
                                           cert_reqs="CERT_REQUIRED", maxsize=1)
        response = None
        try:
            response = pool.request("GET", urlunsplit(("", "", parts.path or "/", parts.query, "")),
                                    headers={"Host": host, "Accept": "text/html", "Accept-Encoding": "identity",
                                             "User-Agent": "PersonalOS Recipe Import"},
                                    retries=False, redirect=False, preload_content=False, decode_content=False,
                                    timeout=urllib3.Timeout(total=remaining, connect=3, read=3))
            location_header = response.headers.get("Location")
            if response.status in {301, 302, 303, 307, 308} and location_header and hop < 3:
                url = urljoin(url, location_header)
                continue
            mime = response.headers.get("Content-Type", "").lower()
            if response.status != 200 or not mime.startswith(("text/html", "application/xhtml+xml")):
                raise ValueError("来源没有返回可读取的菜谱网页。")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("来源返回了不受支持的网页编码。")
            length = response.headers.get("Content-Length", "")
            if length.isdecimal() and (len(length) > 8 or int(length) > MAX_BYTES):
                raise ValueError("网页超过自动导入的大小限制。")
            content = bytearray()
            while True:
                if monotonic() > deadline:
                    raise TimeoutError
                chunk = response.read1(32768)
                if not chunk:
                    return bytes(content), url
                content.extend(chunk)
                if len(content) > MAX_BYTES:
                    raise ValueError("网页超过自动导入的大小限制。")
        finally:
            if response is not None:
                response.close()
            pool.close()
    raise ValueError("网页跳转次数超过限制。")


def plain(value, limit):
    if isinstance(value, dict):
        value = value.get("text") or value.get("name")
    if not isinstance(value, str):
        return ""
    return BeautifulSoup(value, "html.parser").get_text(" ", strip=True)[:limit] if "<" in value else value.strip()[:limit]


def values(value):
    return value if isinstance(value, list) else [value] if value else []


def is_type(node, name):
    return any(isinstance(item, str) and item.rstrip("/").rsplit("/", 1)[-1] == name
               for item in values(node.get("@type")))


def instructions(value):
    for item in values(value):
        if isinstance(item, dict) and item.get("itemListElement"):
            yield from instructions(item["itemListElement"])
        elif isinstance(item, dict) and item.get("item"):
            yield from instructions(item["item"])
        elif isinstance(item, str):
            yield from (text for line in item.splitlines() if (text := plain(line, 4000)))
        else:
            text = plain(item, 4000)
            if text:
                yield text


def minutes(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"P(?:(\d{1,3})D)?(?:T(?:(\d{1,4})H)?(?:(\d{1,4})M)?(?:(\d{1,4})S)?)?", value)
    if not match:
        return None
    days, hours, mins, seconds = (int(part or 0) for part in match.groups())
    return integer(days * 1440 + hours * 60 + mins + (seconds + 59) // 60, 9999)


def normalize_candidate(node):
    title = plain(node.get("name"), 240)
    if not title:
        return None
    serving_text = next((text for item in values(node.get("recipeYield")) if (text := plain(item, 100))), "")
    serving_match = re.fullmatch(r"(\d{1,2})(?:\s*(份|人|个|servings?))?", serving_text, re.I)
    serving_unit = serving_match[2] if serving_match and serving_match[2] in {"人", "个"} else "份"
    authors = [plain(author, 160) for author in values(node.get("author"))[:6]]
    return {
        "title": title, "summary": plain(node.get("description"), 1000),
        "category": plain(next(iter(values(node.get("recipeCategory"))), ""), 100),
        "serving_text": serving_text, "servings": integer(serving_match[1]) if serving_match else None,
        "serving_unit": serving_unit if serving_match else "",
        "prep": minutes(node.get("prepTime")), "cook": minutes(node.get("cookTime")),
        "total": minutes(node.get("totalTime")), "source_name": "、".join(filter(None, authors))[:160],
        "ingredients": [{"raw": text} for item in values(node.get("recipeIngredient") or node.get("ingredients"))[:100]
                        if (text := plain(item, 500))],
        "steps": [{"text": text} for text in list(instructions(node.get("recipeInstructions")))[:100]],
    }


def json_nodes(document):
    pending = [document]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(reversed(value))
        elif isinstance(value, dict):
            if is_type(value, "Recipe"):
                yield value
            else:
                pending.extend(reversed(list(value.values())))


def microdata(soup):
    for scope in soup.select("[itemscope][itemtype]"):
        if not any(value.rstrip("/").rsplit("/", 1)[-1] == "Recipe" for value in scope["itemtype"].split()):
            continue
        node = {}
        for element in scope.select("[itemprop]"):
            if element.find_parent(attrs={"itemscope": True}) is not scope:
                continue
            for field in element["itemprop"].split():
                value = (element.get("content") or element.get("datetime") or element.get("value")
                         or element.get_text(" ", strip=True))
                if field in {"recipeIngredient", "ingredients", "recipeInstructions", "author"}:
                    nested = element.select('[itemprop~="text"], [itemprop~="name"]')
                    if field == "recipeInstructions" and nested:
                        value = nested[0].get_text(" ", strip=True)
                    node.setdefault(field, []).append(value)
                else:
                    node.setdefault(field, value)
        yield node


def parse_page(html):
    soup = BeautifulSoup(html, "html.parser")
    results = []
    for script in soup.find_all("script", type=re.compile(r"^application/ld\+json", re.I)):
        try:
            parsed = json.loads(script.string or "")
            results.extend(candidate for node in json_nodes(parsed) if (candidate := normalize_candidate(node)))
        except (ValueError, RecursionError):
            continue
        if len(results) >= 12:
            break
    if not results:
        results = [candidate for node in microdata(soup) if (candidate := normalize_candidate(node))]
    return results[:12]


def import_url(url):
    try:
        html, final_url = fetch(url)
    except (TimeoutError, urllib3.exceptions.HTTPError, OSError) as exc:
        raise ValueError("无法读取来源网页，可保留链接后手工录入。") from exc
    try:
        candidates = parse_page(html)
    except RecursionError as exc:
        raise ValueError("来源菜谱的结构过深，可保留链接后手工录入。") from exc
    return candidates, canonical_url(final_url)
