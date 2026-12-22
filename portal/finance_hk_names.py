"""Local, exact-code Chinese names from the official HKEX securities lists."""

import json
import os
import re
import stat
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django.conf import settings

from .finance_us_labels import HAN


LABEL_FILE = "finance_hk_labels.json"
MAX_BYTES = 4 * 1024 * 1024
CODE = re.compile(r"[0-9]{5}")
SHA256 = re.compile(r"[0-9a-f]{64}")
SOURCE_URLS = {
    "en": "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx",
    "zh": "https://www.hkex.com.hk/chi/services/trading/securities/securitieslists/ListOfSecurities_c.xlsx",
}
SOURCE_FILES = {
    "en": "market-reference/hkex/ListOfSecurities_en-2026-12-22.xlsx",
    "zh": "market-reference/hkex/ListOfSecurities_zh-HK_2026-12-22.xlsx",
}


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key in HKEX name snapshot")
        result[key] = value
    return result


@lru_cache(maxsize=4)
def _parse(content):
    if not content or len(content) > MAX_BYTES:
        return None
    try:
        payload = json.loads(content.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (UnicodeError, ValueError, RecursionError):
        return None
    expected = {"schema", "sources", "updatedAsOf", "workbookRowsRead", "join",
                "displayConversion", "entries", "unmatched"}
    if (not isinstance(payload, dict) or payload.keys() != expected or payload.get("schema") != 1
            or payload.get("updatedAsOf") != "2026-12-22"
            or payload.get("workbookRowsRead") != {"en": 17101, "zh": 17101}
            or payload.get("join") != "Exact five-digit HKEX code; English/Chinese ISINs cross-checked when both present; no fuzzy matching."
            or payload.get("displayConversion") != "Traditional to Simplified using OpenCC t2s; exact HKEX Traditional source name retained."):
        return None
    sources = payload.get("sources")
    if not isinstance(sources, dict) or sources.keys() != {"en", "zh"}:
        return None
    for language in ("en", "zh"):
        source = sources[language]
        if (not isinstance(source, dict) or source.keys() != {"url", "file", "sha256"}
                or source["url"] != SOURCE_URLS[language] or source["file"] != SOURCE_FILES[language]
                or not isinstance(source["sha256"], str) or not SHA256.fullmatch(source["sha256"])):
            return None
    entries = payload.get("entries")
    if not isinstance(entries, dict) or not 1 <= len(entries) <= 20000:
        return None
    for code, row in entries.items():
        fields = {"fullName", "chineseName", "sourceChineseName", "group", "isin"}
        if (not CODE.fullmatch(code) or not isinstance(row, dict) or row.keys() != fields
                or not all(isinstance(value, str) for value in row.values())
                or not row["fullName"] or len(row["fullName"]) > 255
                or len(row["chineseName"]) > 128 or len(row["sourceChineseName"]) > 128
                or row["group"] not in {"港股", "ETF"}
                or (row["chineseName"] and not HAN.search(row["chineseName"]))
                or not all(value.isprintable() for value in row.values())):
            return None
    unmatched = payload.get("unmatched")
    if (not isinstance(unmatched, list) or not all(
            isinstance(row, dict) and row.keys() == {"symbol", "exchangeCode", "group", "binanceName", "reason"}
            and isinstance(row["symbol"], str) and isinstance(row["exchangeCode"], str)
            and CODE.fullmatch(row["exchangeCode"]) and row["group"] in {"港股", "ETF"}
            and row["reason"] == "not_in_both_official_hkex_full_lists" for row in unmatched)):
        return None
    return payload


def _safe_read(path):
    try:
        if path.is_symlink() or path.is_junction():
            return None
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_BYTES:
            return None
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_size != before.st_size:
                return None
            content = stream.read(MAX_BYTES + 1)
            after = os.fstat(stream.fileno())
        if len(content) != before.st_size or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            return None
        return content
    except OSError:
        return None


@lru_cache(maxsize=8)
def _source_hash(path_text, size, modified, expected):
    path = Path(path_text)
    try:
        info = path.lstat()
        if path.is_symlink() or path.is_junction() or not stat.S_ISREG(info.st_mode):
            return False
        if (info.st_size, info.st_mtime_ns) != (size, modified) or size > 8 * 1024 * 1024:
            return False
        digest = sha256()
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or (opened.st_size, opened.st_mtime_ns) != (size, modified):
                return False
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
            after = os.fstat(stream.fileno())
        return (digest.hexdigest() == expected and (after.st_size, after.st_mtime_ns) == (size, modified))
    except OSError:
        return False


def load_labels():
    if settings.PROFILE not in {"local", "test"} or settings.HTTPS_HOST:
        return {}
    directory = settings.TRADFI_PROJECT_DATA
    try:
        if directory.is_symlink() or directory.is_junction():
            return {}
    except OSError:
        return {}
    payload = _parse(_safe_read(directory / LABEL_FILE) or b"")
    if payload is None:
        return {}
    project_root = directory.parent
    for source in payload["sources"].values():
        path = project_root / Path(source["file"])
        try:
            info = path.lstat()
        except OSError:
            return {}
        if not _source_hash(str(path), info.st_size, info.st_mtime_ns, source["sha256"]):
            return {}
    return payload["entries"]


def metadata(symbol, entry, *, roster, labels=None):
    if (entry.get("venue"), entry.get("currency"), entry.get("timezone")) != (
            "HKEX", "HKD", "Asia/Hong_Kong"):
        return {}
    source = (labels or {}).get(entry.get("exchangeCode"))
    result = {"fullName": entry.get("name", ""), "shortName": "", "chineseName": "", "displayName": ""}
    listed = roster.get(symbol) if isinstance(roster, dict) else None
    if (not source or not listed
            or any(listed.get(field) != entry.get(field) for field in ("venue", "group", "currency", "timezone", "exchangeCode"))
            or source["group"] != entry.get("group")):
        return result
    return result | {
        "fullName": source["fullName"],
        "shortName": entry.get("name", ""),
        "chineseName": source["chineseName"],
        "displayName": source["chineseName"],
        "sourceChineseName": source["sourceChineseName"],
        **({"chineseNameType": "中文名", "chineseNameSource": "香港交易所官方中英文证券名单（繁体名称转简体）",
            "chineseNameSourceUrl": SOURCE_URLS["zh"]} if source["chineseName"] else {}),
    }
