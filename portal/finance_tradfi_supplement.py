"""Entitlement-dependent daily history, separate from original and sync data."""

import json
import re
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal, DecimalException
from time import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.conf import settings

from . import finance_alpaca, finance_hk_roster, finance_tradfi as tradfi


FILENAME = "tradfi-daily-supplement.sqlite3"
APPLICATION_ID = 0x50534431
MAX_ROWS = 1000
MAX_RETAIN_DAYS = 30
DAY_MS = 86_400_000
SOURCES = {
    "sip": ("Alpaca · SIP", "https://docs.alpaca.markets/us/reference/stockbarsingle-1"),
    "twelve-data-eod": ("Twelve Data · HKEX", "https://twelvedata.com/docs/market-data/time-series"),
}
BASIS = "交易所日线 · 拆股调整 · 非实时"
IDENTITY = ("name", "venue", "group", "currency", "timezone", "exchangeCode", "listed")
FAILURE = (ValueError, KeyError, TypeError, AttributeError, DecimalException, OverflowError, OSError, sqlite3.Error)


def local_profile():
    return settings.PROFILE in {"local", "test"} and not settings.HTTPS_HOST


def path():
    return settings.DATA_ROOT / FILENAME


def region(entry):
    return {"America/New_York": "us", "Asia/Hong_Kong": "hk"}.get(entry["timezone"])


def feed_for(symbol, entry):
    # Caller chooses only reviewed visible directory entries; neither display
    # names nor a market-data type by itself makes an unclassified HK row safe.
    if (tradfi.asset_type(entry) not in {"stock", "etf"} or entry.get("catalogOnly")
            or symbol in tradfi.finance_us_roster.QUALIFIED_COLLISIONS):
        return None
    if finance_alpaca.supports(symbol, entry):
        return "sip"
    if ((entry["venue"], entry["currency"], region(entry)) == ("HKEX", "HKD", "hk")
            and re.fullmatch(r"[0-9]{4,5}", symbol, re.ASCII)):
        if symbol in tradfi.HK_ROSTER:
            if (tradfi.HK_ROSTER[symbol] == entry
                    and finance_hk_roster.canonical_code(entry.get("exchangeCode")) == symbol):
                return "twelve-data-eod"
        elif tradfi.BASE_INSTRUMENTS.get(symbol) == entry:
            return "twelve-data-eod"
    return None


def identity(symbol, entry):
    return {"symbol": symbol, **{key: entry.get(key) for key in IDENTITY}}


def verified_floor(symbol, entry, reviewed=None):
    known = {
        "AVRX": ("NASDAQ", "stock", r"\bavere therapeutics\b", "2026-12-14", "https://www.nasdaqtrader.com/TraderNews.aspx?id=eca2026-933"),
        "DXR": ("NASDAQ", "stock", r"\bdaxor\b", "2026-12-01", "https://www.sec.gov/files/rules/icdereg/2026/ic-36416.pdf"),
        "TBIT": ("Cboe BZX", "etf", r"21shares", "2026-12-15", "https://www.sec.gov/Archives/edgar/data/1869699/000121390026129288/ea0315308-8k_21shares.htm"),
    }
    spec = known.get(symbol)
    official = None
    if spec and ((entry["venue"], tradfi.asset_type(entry), entry["currency"], region(entry))
                 == (*spec[:2], "USD", "us") and re.search(spec[2], entry["name"], re.I)):
        official = {"since": spec[3], "url": spec[4]}
    elif entry.get("listed"):
        official = {"since": entry["listed"], "url": "registry"}
    if reviewed:
        if reviewed.get("name") != entry["name"] or reviewed.get("venue") != entry["venue"]:
            return official
        since, url = reviewed["since"], reviewed["url"]
        parsed = urlsplit(url)
        if (date.fromisoformat(since).isoformat() != since or len(url) > 600 or parsed.scheme != "https"
                or not parsed.hostname or parsed.username is not None or parsed.password is not None):
            raise ValueError("Invalid listing evidence")
        confirmed = {"since": since, "url": url}
        if official is None or confirmed["since"] >= official["since"]:
            return confirmed
    return official


def source_metadata(feed, entry):
    name, url = SOURCES[feed]
    return {"source": name, "url": url, "basis": BASIS, "unit": entry["currency"],
            "kind": "ohlcv", "priceType": "exchange_trade", "supplement": True, "feed": feed}


def num(value):
    if type(value) not in {str, int, Decimal} or len(str(value)) > 64:
        raise ValueError("Invalid decimal")
    value = Decimal(value)
    if not value.is_finite() or (value and not -18 <= value.adjusted() <= 20) or abs(value) > 10 ** 20:
        raise ValueError("Invalid market value")
    return value


def validated_rows(raw, entry, *, now, floor):
    if not isinstance(raw, (list, tuple)) or not 1 <= len(raw) <= MAX_ROWS:
        raise ValueError("Invalid history size")
    today = datetime.fromtimestamp(now, ZoneInfo(entry["timezone"])).date()
    ceiling = int(datetime.combine(today, datetime.min.time(), UTC).timestamp() * 1000)
    previous = -1
    rows = []
    for stamp, opening, high, low, close, volume in raw:
        if type(stamp) is not int or stamp <= previous or stamp % DAY_MS or stamp >= ceiling:
            raise ValueError("Invalid completed day")
        day = datetime.fromtimestamp(stamp / 1000, UTC).date().isoformat()
        if day < floor["since"] or day < entry.get("listed", ""):
            raise ValueError("Before listing")
        o, h, l, c = (num(v) for v in (opening, high, low, close))
        v = num(volume) if volume is not None else None
        if not 0 < l <= min(o, c) <= max(o, c) <= h or v is not None and v < 0:
            raise ValueError("Invalid OHLCV")
        rows.append((stamp, str(o), str(h), str(l), str(c), None if v is None else str(v)))
        previous = stamp
    return rows


def metadata(symbol, entry, feed, rows, now, retain_days, floor):
    day, _, h, l, c, v = rows[-1]
    change = str((Decimal(c) / Decimal(rows[-2][4]) - 1) * 100) if len(rows) > 1 else None
    return {"schema": 1, "identity": identity(symbol, entry), "identityStart": floor, "storedAt": now,
            "expiresAt": now + retain_days * 86400,
            "coverage": {**source_metadata(feed, entry), "rows": len(rows), "first": rows[0][0],
                         "last": day, "missingVolume": sum(row[5] is None for row in rows)},
            "ticker": {"price": c, "high": h, "low": l, "value": v, "time": day,
                       "change": change, "source": SOURCES[feed][0]}}


def series_rows(symbol=None, *, visible=None, include_bars=False):
    """Call only after the request's owner/loopback check."""
    archive = path()
    if not local_profile() or archive.is_symlink() or not archive.is_file():
        return {}
    visible = tradfi.visible_catalog() if visible is None else visible
    now = int(time())
    clause, params = (" AND symbol=?", (symbol,)) if symbol else ("", ())
    found = {}
    try:
        with closing(tradfi.read_connection(archive)) as db:
            if db.execute("PRAGMA application_id").fetchone() != (APPLICATION_ID,):
                return {}
            rows = db.execute("SELECT symbol, metadata FROM series WHERE period='1d'" + clause, params)
            for code, serialized in rows:
                entry = visible.get(code)
                if not entry or not (feed := feed_for(code, entry)) or len(serialized) > 8192:
                    continue
                try:
                    info = json.loads(serialized)
                    start, end = info["storedAt"], info["expiresAt"]
                    if (info["schema"] != 1 or info["identity"] != identity(code, entry)
                            or type(start) is not int or type(end) is not int
                            or not start <= now < end <= start + MAX_RETAIN_DAYS * 86400):
                        continue
                    floor = info["identityStart"]
                    if (floor != verified_floor(code, entry) and floor != verified_floor(
                            code, entry, {**floor, "name": entry["name"], "venue": entry["venue"]})):
                        continue
                    # Catalog requests should not decode the full OHLCV table.
                    # Even in that view, derive ticker and bounds from verified
                    # edge bars; validate every bar before chart/pager display.
                    sql = ("SELECT opened, open, high, low, close, volume FROM bars "
                           "WHERE symbol=? AND period='1d' ORDER BY opened")
                    if include_bars:
                        raw = db.execute(sql + " LIMIT ?", (code, MAX_ROWS + 1)).fetchall()
                    else:
                        first = db.execute(sql + " LIMIT 1", (code,)).fetchone()
                        last = db.execute(sql + " DESC LIMIT 2", (code,)).fetchall()
                        raw = sorted(set([first, *last]) - {None})
                    bars = validated_rows(raw, entry, now=now, floor=floor)
                    clean = metadata(code, entry, feed, bars, start, (end - start) // 86400, floor)
                    if not include_bars:
                        count, missing = info["coverage"]["rows"], info["coverage"]["missingVolume"]
                        if (type(count) is not int or type(missing) is not int
                                or not len(bars) <= count <= MAX_ROWS or not 0 <= missing <= count):
                            continue
                        clean["coverage"].update(rows=count, missingVolume=missing)
                    if info != clean:
                        continue
                    found[code, "1d"] = {**clean, **({"_bars": bars} if include_bars else {})}
                except FAILURE:
                    continue
    except FAILURE:
        return {}
    return found
