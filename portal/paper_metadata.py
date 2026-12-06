"""On-demand bibliographic lookups. Only the fixed provider APIs are contacted."""
import json
import threading
import time
from urllib.parse import quote
from xml.etree import ElementTree

import requests
from django.core.cache import cache
from django.utils.html import strip_tags

from .paper_data import identifier


ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
ARXIV_LOCK = threading.Lock()
last_arxiv_request = 0.0


class MetadataError(Exception):
    pass


def content(url, *, params=None):
    with requests.get(url, params=params, headers={"User-Agent": "PersonalOS paper metadata"},
                      allow_redirects=False, timeout=(3, 6), stream=True) as response:
        if response.status_code == 404:
            raise MetadataError("来源未找到该论文，可以继续手工填写。")
        if response.status_code == 429:
            raise MetadataError("来源请求过于频繁，请稍后重试或手工填写。")
        if response.status_code != 200:
            raise MetadataError("暂时无法读取来源，可以继续手工填写。")
        data = bytearray()
        for part in response.iter_content(16384):
            data.extend(part)
            if len(data) > 524288:
                raise MetadataError("来源响应过大，可以继续手工填写。")
        return bytes(data)


def clean_text(value, limit):
    return " ".join(strip_tags(str(value or "")).split())[:limit]


def crossref(key):
    url = "https://api.crossref.org/works/" + quote(key, safe="/")
    work = json.loads(content(url))["message"]
    if work.get("DOI", "").lower() != key:
        raise MetadataError("来源返回的 DOI 不匹配。")
    authors = [" ".join(filter(None, (a.get("given"), a.get("family")))) or a.get("name", "")
               for a in work.get("author", [])]
    date = (work.get("published") or work.get("issued") or {}).get("date-parts", [[]])[0]
    status = "preprint" if work.get("type") == "posted-content" else "published"
    return {
        "title": clean_text((work.get("title") or [""])[0], 240),
        "authors": "\n".join(clean_text(author, 200) for author in authors if author)[:4000],
        "venue": clean_text((work.get("container-title") or [""])[0], 140),
        "preprint_year" if status == "preprint" else "year": date[0] if date else None,
        "publication": status, "doi": key, "source_url": "https://doi.org/" + quote(key, safe="/"),
        "metadata_source": "Crossref · " + key[:165],
    }


def arxiv(key, version):
    global last_arxiv_request
    with ARXIV_LOCK:
        interval = 3 - (time.monotonic() - last_arxiv_request)
        if interval > 0:
            time.sleep(interval)
        last_arxiv_request = time.monotonic()
        data = content("https://export.arxiv.org/api/query", params={"id_list": key + version})
    if b"<!DOCTYPE" in data.upper():
        raise MetadataError("来源响应格式无效。")
    entry = ElementTree.fromstring(data).find("a:entry", ATOM)
    if entry is None:
        raise MetadataError("来源未找到该论文，可以继续手工填写。")
    try:
        kind, actual, actual_version = identifier(entry.findtext("a:id", namespaces=ATOM) or "")
    except ValueError as exc:
        raise MetadataError("来源未找到该论文，可以继续手工填写。") from exc
    if kind != "arxiv" or actual != key or (version and actual_version != version):
        raise MetadataError("来源返回的 arXiv 版本不匹配。")
    date = entry.findtext("a:published", namespaces=ATOM) or ""
    original = key + actual_version
    result = {
        "title": clean_text(entry.findtext("a:title", namespaces=ATOM), 240),
        "authors": "\n".join(clean_text(a.text, 200) for a in entry.findall("a:author/a:name", ATOM))[:4000],
        "preprint_year": int(date[:4]) if date[:4].isdigit() else None,
        "publication": "preprint", "arxiv_id": key, "arxiv_version": actual_version,
        "source_url": "https://arxiv.org/abs/" + original, "pdf_url": "https://arxiv.org/pdf/" + original,
        "metadata_source": "arXiv · " + original,
    }
    doi = entry.findtext("arxiv:doi", namespaces=ATOM) or ""
    if doi:
        try:
            doi_kind, doi_key, _ = identifier(doi)
            if doi_kind == "doi":
                result["doi"] = doi_key
        except ValueError:
            pass
    return result


def lookup(value):
    if not value or len(value) > 800:
        raise ValueError("请输入有效的 DOI 或 arXiv 编号。")
    kind, key, version = identifier(value)
    from hashlib import sha256
    cache_key = "paper-metadata:" + sha256(f"{kind}:{key}:{version}".encode()).hexdigest()
    stored = cache.get(cache_key)
    if stored is not None:
        return stored
    try:
        result = arxiv(key, version) if kind == "arxiv" else crossref(key)
        if not result.get("title"):
            raise MetadataError("来源缺少论文标题，可以继续手工填写。")
    except (requests.RequestException, ElementTree.ParseError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise MetadataError("暂时无法补全书目，可以继续手工填写或稍后重试。") from exc
    cache.set(cache_key, result, 900)
    return result
