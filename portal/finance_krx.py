"""KRX stock closes, published by Korea's FSC via data.go.kr (not intraday).

https://www.data.go.kr/data/15094808/openapi.do — one update after 13:00 KST
on the following business day. For local personal display only (KOGL type 4).
"""

import os
import re
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from xml.etree import ElementTree

from . import finance_tradfi as tradfi


HOST = "apis.data.go.kr"
PATH = "/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"
KST = timezone(timedelta(hours=9))
WINDOW = 365
MAX_BYTES = 1024 * 1024
_cache = {}
_locks = {symbol: Lock() for symbol, item in tradfi.INSTRUMENTS.items()
          if item["venue"] == "KRX" and item["group"] == "韩国股票"}
_retry_at = 0


def _parse(content, symbol, start, end):
    # The FSC's documented XML example preserves the leading zeros in srtnCd.
    if len(content) > MAX_BYTES or b"<!DOCTYPE" in content or b"\x00" in content:
        raise ValueError("Invalid FSC response")
    root = ElementTree.fromstring(content)
    # The data.go.kr gateway also reports authorization and quotas in XML
    # with HTTP 200. Never pass the error body or its URL through to callers.
    code = (root.findtext("cmmMsgHeader/returnReasonCode") if root.tag == "OpenAPI_ServiceResponse"
            else root.findtext("header/resultCode"))
    if code == "22":
        return {"state": "limited"}
    if code in {"20", "21", "30", "31", "32"}:
        return {"state": "restricted"}
    if root.tag != "response" or code != "00":
        raise ValueError("FSC request failed")
    items = root.findall("body/items/item")
    if (root.findtext("body/pageNo") != "1" or not items or len(items) > WINDOW
            or root.findtext("body/totalCount") != str(len(items))):
        raise ValueError("Incomplete FSC response")

    bars = {}
    for item in items:
        if item.findtext("srtnCd") != symbol or item.findtext("mrktCtg") != "KOSPI":
            raise ValueError("Wrong listing")
        date = item.findtext("basDt", "")
        if not re.fullmatch(r"[0-9]{8}", date):
            raise ValueError("Invalid date")
        day = datetime.strptime(date, "%Y%m%d").replace(tzinfo=UTC)
        stamp = int(day.timestamp() * 1000)
        if not start <= day.date() < end or day.weekday() >= 5 or stamp in bars:
            raise ValueError("Duplicate or unexpected session")
        values = [item.findtext(name, "") for name in ("mkp", "hipr", "lopr", "clpr", "trqu")]
        if not all(re.fullmatch(r"[0-9]{1,20}", value) for value in values):
            raise ValueError("Invalid KRW price or share volume")
        opening, high, low, close, volume = map(int, values)
        if not (0 < low <= min(opening, close) <= max(opening, close) <= high and volume > 0):
            raise ValueError("Invalid daily trade")
        change = item.findtext("fltRt")
        if change is not None and not re.fullmatch(r"[+-]?(?:[0-9]{1,6}(?:\.[0-9]{1,8})?|\.[0-9]{1,8})", change):
            raise ValueError("Invalid percentage change")
        bars[stamp] = ([stamp, *values], str(Decimal(change)) if change is not None else None)

    rows = [bars[stamp][0] for stamp in sorted(bars)]
    day, _, high, low, close, volume = rows[-1]
    return {"source": "KRX / 韩国金融委员会公共数据", "feed": "krx-eod",
            "state": "ok", "session": "eod", "quotedAt": None, "rows": rows,
            "ticker": {"price": close, "high": high, "low": low, "value": volume,
                       "time": day, "change": bars[day][1]}}


def _download(symbol, key):
    global _retry_at
    end = datetime.now(KST).date()
    start = end - timedelta(days=WINDOW)
    query = urlencode({"serviceKey": key, "likeSrtnCd": symbol, "mrktCls": "KOSPI", "resultType": "xml",
                       "beginBasDt": start.strftime("%Y%m%d"), "endBasDt": end.strftime("%Y%m%d"),
                       "pageNo": 1, "numOfRows": WINDOW})
    # The serviceKey is a mandatory query parameter. Never follow redirects,
    # log URLs, expose upstream errors, or forward the key to the browser.
    with closing(HTTPSConnection(HOST, timeout=5)) as connection:
        connection.request("GET", PATH + "?" + query)
        response = connection.getresponse()
        if response.status in (401, 403):
            return {"state": "restricted"}
        if response.status == 429:
            _retry_at = monotonic() + 600
            return {"state": "limited"}
        if response.status != 200:
            return {"state": "unavailable"}
        result = _parse(response.read(MAX_BYTES + 1), symbol, start, end)
    if result["state"] == "limited":
        _retry_at = monotonic() + 600
    return result


def snapshot(symbol, instrument):
    if (symbol not in _locks or instrument != tradfi.INSTRUMENTS[symbol]
            or instrument["currency"] != "KRW" or instrument["timezone"] != "Asia/Seoul"):
        return {"state": "unsupported"}
    key = os.environ.get("KOREA_DATA_SERVICE_KEY", "").strip()
    if not key:
        return {"state": "unconfigured"}
    fingerprint = sha256(key.encode()).digest()
    with _locks[symbol]:
        cached = _cache.get(symbol)
        if cached and cached[0] > monotonic() and cached[1] == fingerprint:
            return cached[2].copy()
        if monotonic() < _retry_at:
            return {"state": "limited"}
        try:
            result = _download(symbol, key)
        except (OSError, HTTPException, ValueError, ElementTree.ParseError, LookupError):
            result = {"state": "unavailable"}
        ttl = 900 if result["state"] == "ok" else 60
        _cache[symbol] = (monotonic() + ttl, fingerprint, result)
        return result.copy()
