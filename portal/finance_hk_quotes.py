"""Local, non-persistent Hong Kong delayed price snapshots."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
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
        while len(_cache) > 512:
            _cache.popitem(last=False)
        data = {code: _cache[code][1] for code in eligible if _cache.get(code, (0, None))[1]}
    return {"state": "ok" if data else "unavailable", "feed": "yahoo_hk", "data": data}
