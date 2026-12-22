"""Official KRX stock and KODEX 200 ETF daily market prices via Korea's FSC.

https://www.data.go.kr/data/15094808/openapi.do (stocks)
https://www.data.go.kr/data/15094806/openapi.do (ETFs)
Updates after 13:00 KST on the next business day, not intraday. Local
personal display only (KOGL type 4).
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
STOCKS = "/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"
ETFS = "/1160100/GetSecuritiesProductInfoService_V2/getETFPriceInfo_V2"
SOURCE_URLS = {STOCKS: "https://www.data.go.kr/data/15094808/openapi.do",
               ETFS: "https://www.data.go.kr/data/15094806/openapi.do"}
KEY_NAMES = {STOCKS: "KOREA_DATA_SERVICE_KEY", ETFS: "KOREA_ETF_DATA_SERVICE_KEY"}
# Market-listed share identity, not the underlying KOSPI 200 index or NAV.
ETF_ISINS = {"069500": "KR7069500007"}
KST = timezone(timedelta(hours=9))
WINDOW = 365
MAX_BYTES = 1024 * 1024
_cache = {}
_locks = {symbol: Lock() for symbol, item in tradfi.INSTRUMENTS.items()
          if item["venue"] == "KRX" and (item["group"] == "韩国股票"
                                         or symbol in ETF_ISINS and item["group"] == "ETF")}
_retry_at = {}
_retry_lock = Lock()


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
        if item.findtext("srtnCd") != symbol:
            raise ValueError("Wrong listing")
        if symbol in ETF_ISINS:
            # The ETF endpoint has no mrktCtg. Verify both published identifiers.
            if item.findtext("isinCd") != ETF_ISINS[symbol]:
                raise ValueError("Wrong ETF")
        elif item.findtext("mrktCtg") != "KOSPI":
            raise ValueError("Wrong exchange")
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
    day, opening, high, low, close, volume = rows[-1]
    path = ETFS if symbol in ETF_ISINS else STOCKS
    return {"source": "KRX / 韩国金融委员会公共数据", "sourceUrl": SOURCE_URLS[path], "feed": "krx-eod",
            "state": "ok", "session": "eod", "quotedAt": None, "rows": rows,
            "ticker": {"price": close, "high": high, "low": low, "value": volume,
                       "time": day, "change": bars[day][1], "sessionOpen": opening}}


def _throttle(path):
    with _retry_lock:
        _retry_at[path] = monotonic() + 600


def _download(symbol, key, path):
    end = datetime.now(KST).date()
    start = end - timedelta(days=WINDOW)
    filters = ({"isinCd": ETF_ISINS[symbol]} if path == ETFS else {"likeSrtnCd": symbol, "mrktCls": "KOSPI"})
    query = urlencode({"serviceKey": key, "resultType": "xml", **filters,
                       "beginBasDt": start.strftime("%Y%m%d"), "endBasDt": end.strftime("%Y%m%d"),
                       "pageNo": 1, "numOfRows": WINDOW})
    # The serviceKey is a mandatory query parameter. Never follow redirects,
    # log URLs, expose upstream errors, or forward the key to the browser.
    with closing(HTTPSConnection(HOST, timeout=5)) as connection:
        connection.request("GET", path + "?" + query)
        response = connection.getresponse()
        if response.status in (401, 403):
            return {"state": "restricted"}
        if response.status == 429:
            _throttle(path)
            return {"state": "limited"}
        if response.status != 200:
            return {"state": "unavailable"}
        result = _parse(response.read(MAX_BYTES + 1), symbol, start, end)
    if result["state"] == "limited":
        _throttle(path)
    return result


def supports(symbol, instrument):
    return (symbol in _locks and instrument == tradfi.INSTRUMENTS[symbol]
            and instrument["currency"] == "KRW" and instrument["timezone"] == "Asia/Seoul")


def snapshot(symbol, instrument):
    if not supports(symbol, instrument):
        return {"state": "unsupported"}
    path = ETFS if symbol in ETF_ISINS else STOCKS
    key = os.environ.get(KEY_NAMES[path], "").strip()
    if not key:
        return {"state": "unconfigured"}
    fingerprint = sha256(key.encode()).digest()
    with _locks[symbol]:
        cached = _cache.get(symbol)
        if cached and cached[0] > monotonic() and cached[1] == fingerprint:
            return cached[2].copy()
        with _retry_lock:
            if monotonic() < _retry_at.get(path, 0):
                return {"state": "limited"}
        try:
            result = _download(symbol, key, path)
        except (OSError, HTTPException, ValueError, ElementTree.ParseError, LookupError):
            result = {"state": "unavailable"}
        ttl = 900 if result["state"] == "ok" else 60
        _cache[symbol] = (monotonic() + ttl, fingerprint, result)
        return result.copy()
