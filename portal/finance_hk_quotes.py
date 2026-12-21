"""Local, non-persistent Hong Kong delayed price snapshots."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as wall_time, timezone
from decimal import Decimal, InvalidOperation
import re
from threading import Lock
from time import monotonic, time
from zoneinfo import ZoneInfo

import requests

from . import finance_tradfi as tradfi

_cache = OrderedDict()
_lock = Lock()
_workers = ThreadPoolExecutor(max_workers=10, thread_name_prefix="hk-prices")
_url = "https://query1.finance.yahoo.com/v8/finance/chart/"
_reference_url = "https://qt.gtimg.cn/q="
_reference_line = re.compile(r'^v_hk([0-9]{5})="([^"\r\n]*)";$')


def _read(code, instrument):
    ticker = f"{int(code):04d}.HK"
    response = requests.get(
        _url + ticker, params={"interval": "1m", "range": "1d"},
        headers={"User-Agent": "Mozilla/5.0"}, timeout=(2, 5), allow_redirects=False,
    )
    response.raise_for_status()
    meta = response.json(parse_float=Decimal)["chart"]["result"][0]["meta"]
    expected = "ETF" if tradfi.asset_type(instrument) == "etf" else "EQUITY"
    reported_type = meta["instrumentType"]
    if expected == "ETF" and reported_type == "EQUITY":
        # Some HKEX funds are classified as EQUITY by Yahoo. Match the
        # current directory's fund name to the provider before accepting it.
        directory_name = re.sub(r"[^a-z0-9]+", " ", instrument["name"].lower()).strip()
        provider_name = re.sub(r"[^a-z0-9]+", " ", (meta.get("longName") or "").lower()).strip()
        if len(directory_name) >= 8 and directory_name in provider_name:
            reported_type = "ETF"
    if (meta["symbol"] != ticker or meta["currency"] != "HKD" or meta["exchangeName"] != "HKG"
            or meta["exchangeTimezoneName"] != "Asia/Hong_Kong" or reported_type != expected):
        raise ValueError("Hong Kong instrument mismatch")
    price = Decimal(str(meta["regularMarketPrice"]))
    stamp = meta["regularMarketTime"]
    if (not price.is_finite() or not 0 < price < 10 ** 20 or type(stamp) is not int
            or not 0 < stamp <= time()):
        raise ValueError("Invalid Hong Kong price")
    day = datetime.fromtimestamp(stamp, ZoneInfo("Asia/Hong_Kong")).date()
    if day.isoformat() < instrument.get("listed", ""):
        raise ValueError("Price predates listing")
    market_day = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    return {"price": str(price), "time": int(market_day.timestamp() * 1000),
            "quotedAt": stamp * 1000, "source": "Yahoo Finance", "feed": "yahoo_hk",
            "session": "delayed"}


def _read_reference(codes, visible):
    """A newer HKD indicative quote, never an assertion of a transaction."""
    if not codes:
        return {}
    expected = {f"{int(code):05d}": code for code in codes}
    response = requests.get(
        _reference_url + ",".join("hk" + code for code in expected),
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"},
        timeout=(2, 5), allow_redirects=False,
    )
    response.raise_for_status()
    if len(response.content) > 128000:
        raise ValueError("Hong Kong reference response too large")
    rows = {}
    seen = set()
    for line in response.content.decode("gb18030").splitlines():
        match = _reference_line.fullmatch(line.strip())
        if not match or match.group(1) not in expected:
            continue
        key = match.group(1)
        if key in seen:
            rows.pop(expected[key], None)
            continue
        seen.add(key)
        code, fields = expected[key], match.group(2).split("~")
        try:
            row = visible[code]
            name = re.sub(r"[^a-z0-9]+", "", row["name"].lower())
            actual = re.sub(r"[^a-z0-9]+", "", fields[46].lower())
            kind = "GP-FUND" if tradfi.asset_type(row) == "etf" else "GP"
            if (fields[0] != "100" or fields[2] != key or fields[63] != kind
                    or fields[75] != "HKD" or not name or name != actual):
                continue
            price = Decimal(fields[3])
            stamp = datetime.strptime(fields[30], "%Y/%m/%d %H:%M:%S").replace(
                tzinfo=ZoneInfo("Asia/Hong_Kong"))
            if (not price.is_finite() or not 0 < price < 10 ** 20
                    or not 0 < stamp.timestamp() <= time()
                    or stamp.date().isoformat() < row.get("listed", "")):
                continue
            day = datetime(stamp.year, stamp.month, stamp.day, tzinfo=timezone.utc)
            rows[code] = {"price": str(price), "time": int(day.timestamp() * 1000),
                          "quotedAt": int(stamp.timestamp() * 1000), "source": "腾讯证券",
                          "feed": "tencent_hk", "session": "reference"}
        except (IndexError, KeyError, TypeError, AttributeError, ValueError, OverflowError, InvalidOperation):
            continue
    return rows


def _reference_stale_after(now):
    local = datetime.fromtimestamp(now, ZoneInfo("Asia/Hong_Kong"))
    # Include the lunch break; no exchange holiday calendar is assumed here.
    if local.weekday() < 5 and wall_time(9, 30) <= local.time() < wall_time(16):
        return 45 * 60
    return 24 * 60 * 60


def latest(eligible, visible):
    # A short per-symbol cache coalesces overlapping viewport requests.
    with _lock:
        pending = {code: visible[code] for code in eligible
                   if _cache.get(code, (0,))[0] <= monotonic()}
        futures = {code: _workers.submit(_read, code, row) for code, row in pending.items()}
        for code, future in futures.items():
            try:
                trade = future.result()
            except (requests.RequestException, ValueError, KeyError, TypeError, IndexError,
                    AttributeError, OverflowError, InvalidOperation):
                trade = None
            _cache[code] = (monotonic() + (60 if trade else 30), trade)
            _cache.move_to_end(code)
        now = time()
        stale_after = _reference_stale_after(now)
        stale = [code for code in pending if not _cache[code][1]
                 or now * 1000 - _cache[code][1]["quotedAt"] >= stale_after * 1000]
        if stale:
            try:
                references = _read_reference(stale, visible)
            except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError, UnicodeError, OSError):
                references = {}
            for code, reference in references.items():
                previous = _cache[code][1]
                if not previous or reference["quotedAt"] > previous["quotedAt"]:
                    _cache[code] = (monotonic() + 60, reference)
        while len(_cache) > 512:
            _cache.popitem(last=False)
        data = {code: _cache[code][1] for code in eligible if _cache.get(code, (0, None))[1]}
    return {"state": "ok" if data else "unavailable", "feed": "yahoo_hk", "data": data}
