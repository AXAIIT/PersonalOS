"""Original-market instruments and read-only access to their local archives."""

import json
import os
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.http import Http404

from .finance_admission import admitted_instruments, load_evidence
from . import finance_hk_roster, finance_us_roster
from .finance_history import DAY, bucket_start


BASE_INSTRUMENTS = json.loads(Path(__file__).with_name("finance_tradfi_instruments.json").read_text(encoding="utf-8"))
def local_rosters(*, profile, https_host, data_root, authorized, project_data=None):
    """Do not bundle, publish, or sync separately authorized source data."""
    if profile not in {"local", "test"} or https_host:
        return {}, None

    def load_local(filename, loader, fallback):
        # Both loopback profiles can read the shared input without moving it.
        # Per-profile database, assets and credentials are never read here.
        shared_roots = ([project_data] if project_data is not None else [])
        if data_root.name == profile:
            shared_roots.append(data_root.parent)
        for root in dict.fromkeys(shared_roots):
            shared_snapshot = root / filename
            if shared_snapshot.is_file():
                return loader(shared_snapshot)
        return loader(data_root / filename) if authorized else fallback

    return (load_local("finance_binance_hk_roster.json", finance_hk_roster.load_roster, {}),
            load_local("finance_binance_us_roster.json", finance_us_roster.load_roster, None))


_HK_INPUT, _US_INPUT = local_rosters(profile=settings.PROFILE, https_host=settings.HTTPS_HOST,
                                   data_root=settings.DATA_ROOT, project_data=settings.TRADFI_PROJECT_DATA,
                                   authorized=os.getenv("PERSONALOS_TRADFI_AUTHORIZED_SNAPSHOTS") == "1")
_INSTRUMENTS_WITH_HK, HK_ROSTER = finance_hk_roster.overlay_registry(BASE_INSTRUMENTS, _HK_INPUT)
INSTRUMENTS, US_ROSTER_CODES = finance_us_roster.apply_roster(_INSTRUMENTS_WITH_HK, _US_INPUT)
DIRECT_EVIDENCE = load_evidence()
ALIASES = {alias: code for code, row in INSTRUMENTS.items() for alias in row.get("legacy", [])}
for code, entry in HK_ROSTER.items():
    raw_code = entry["exchangeCode"]
    if raw_code not in INSTRUMENTS:
        ALIASES.setdefault(raw_code, code)
STOCK_GROUPS = {"美股", "中国内地股票", "港股", "韩国股票", "台湾股票"}
SECURITY_SOURCES = {
    "finance.yahoo.com", "www.nasdaq.com", "quote.eastmoney.com", "kind.krx.co.kr",
    "finmind.github.io", "www.twse.com.tw", "trading-commodity.com", "eodhd.com",
    "www.dolthub.com", "aikstockdata.com",
}
YAHOO_MARKET_SUFFIX = {
    "America/New_York": "", "Asia/Hong_Kong": ".HK", "Asia/Seoul": ".KS",
    "Asia/Shanghai": ".SS", "Asia/Taipei": ".TW",
}
ARCHIVE = "tradfi-original.sqlite3"
DAILY_PERIODS = {"1d", "1w", "1M", "3M"}
INTRADAY_PERIODS = {"1m", "5m", "15m", "30m", "1h"}
PERIODS = DAILY_PERIODS | INTRADAY_PERIODS
TABLES = (
    """CREATE TABLE series (
        symbol TEXT NOT NULL, period TEXT NOT NULL, metadata TEXT NOT NULL,
        PRIMARY KEY (symbol, period)
    ) WITHOUT ROWID""",
    """CREATE TABLE bars (
        symbol TEXT NOT NULL, period TEXT NOT NULL, opened INTEGER NOT NULL,
        open TEXT, high TEXT, low TEXT, close TEXT NOT NULL, volume TEXT,
        PRIMARY KEY (symbol, period, opened),
        FOREIGN KEY (symbol, period) REFERENCES series(symbol, period)
    ) WITHOUT ROWID""",
)


def resolve(symbol, *, redirect_legacy=False):
    code = symbol.upper()
    if redirect_legacy:
        code = ALIASES.get(code, code)
    if code not in INSTRUMENTS:
        raise Http404
    return code


def asset_type(instrument):
    if instrument["group"] == "ETF":
        return "etf"
    if instrument["group"] in STOCK_GROUPS:
        return "stock"
    return finance_hk_roster.HK_ASSET_TYPES.get(instrument["group"])


def accepts_series(symbol, coverage):
    if symbol in finance_us_roster.QUALIFIED_COLLISIONS:
        # The reviewed identity enables discovery, not a verified price series.
        # In particular never display an old oil archive under an equity ID.
        return False
    instrument = INSTRUMENTS[symbol]
    category = asset_type(instrument)
    if not category:
        return True
    url = urlsplit(coverage.get("url", ""))
    if (coverage.get("kind") != "ohlcv" or coverage.get("unit") != instrument["currency"]
            or coverage.get("priceType", "exchange_trade") != "exchange_trade"
            or url.scheme != "https" or url.hostname not in SECURITY_SOURCES):
        return False
    if url.hostname == "finance.yahoo.com":
        ticker = symbol.replace(".", "-") + YAHOO_MARKET_SUFFIX[instrument["timezone"]]
        return url.path.upper().startswith(f"/QUOTE/{ticker}/")
    if url.hostname == "www.nasdaq.com":
        section = "etf" if category == "etf" else "stocks"
        expected = f"/market-activity/{section}/{symbol.lower()}"
        return url.path.lower().rstrip("/") == expected or url.path.lower().startswith(expected + "/")
    return True


def archive_path():
    return settings.DATA_ROOT / ARCHIVE


def read_connection(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def series_rows(symbol=None):
    if symbol in finance_us_roster.QUALIFIED_COLLISIONS:
        return {}
    path = archive_path()
    if not path.is_file():
        return {}
    clause, values = (" WHERE symbol=?", (symbol,)) if symbol else ("", ())
    with closing(read_connection(path)) as db:
        rows = {}
        for code, period, metadata in db.execute("SELECT symbol, period, metadata FROM series" + clause, values):
            if code not in INSTRUMENTS or code in finance_us_roster.QUALIFIED_COLLISIONS:
                continue
            data = json.loads(metadata)
            if accepts_series(code, data.get("coverage", {})):
                rows[code, period] = data
        return rows


def instrument(symbol, available, *, stored_periods=None):
    entry = INSTRUMENTS[symbol]
    daily = available.get((symbol, "1d"), {})
    periods = (list(stored_periods) if stored_periods is not None else
               [period for code, period in available if code == symbol])
    if daily:
        periods += ["1w", "1M", "3M"]
    return {key: value for key, value in entry.items() if key != "legacy"} | {
        "symbol": symbol, "base": entry.get("displaySymbol", symbol), "periods": periods,
        "coverage": daily.get("coverage"),
        "assetType": asset_type(entry),
    }


def visible_catalog():
    # Filter only discovery; the historical registry and all original aliases
    # remain available for direct bookmarks and read-only archive access.
    # The official HK parameter snapshot supersedes old one-off research rows.
    direct = admitted_instruments(BASE_INSTRUMENTS, DIRECT_EVIDENCE)
    if US_ROSTER_CODES is not None:
        direct = {code: row for code, row in direct.items() if row["timezone"] != "America/New_York"}
        direct.update((code, row) for code, row in INSTRUMENTS.items() if code in US_ROSTER_CODES)
    if HK_ROSTER:
        direct = {code: row for code, row in direct.items() if row["venue"] != "HKEX"} | HK_ROSTER
    return direct


def preview_series(symbol=None, *, local_preview=False, visible=None, include_bars=False):
    available = series_rows(symbol)
    if local_preview and (not symbol or (symbol, "1d") not in available):
        from . import finance_tradfi_supplement as supplement
        for key, row in supplement.series_rows(symbol, visible=visible, include_bars=include_bars).items():
            available.setdefault(key, row)
    return available


def market_data(catalog_only=False, *, local_preview=False):
    visible = visible_catalog()
    available = preview_series(local_preview=local_preview, visible=visible)
    # Index once: a large roster must not scan all historical series per row.
    periods = defaultdict(list)
    for code, period in available:
        periods[code].append(period)
    pairs = {symbol: instrument(symbol, available, stored_periods=periods.get(symbol, ()))
             for symbol in visible}
    prices = {code: row["ticker"] for (code, period), row in available.items() if period == "1d" and code in pairs}
    if HK_ROSTER:
        coverage = "reviewed_us_and_hk_parameters" if US_ROSTER_CODES is not None else "hk_parameters"
    else:
        coverage = "limited_documented_evidence"
    return {"catalog": {"state": "ok", "data": pairs, "coverage": coverage,
                        "currentTradabilityVerified": False}, "ticker": (
        None if catalog_only else {"state": "ok", "data": prices}), "favorites": []}


def actual_period(interval):
    return "1d" if interval in DAILY_PERIODS else interval


def aggregate(rows, interval):
    groups = defaultdict(list)
    for row in rows:
        if interval == "1w":
            weekday = datetime.fromtimestamp(row[0] / 1000, UTC).weekday()
            start = row[0] - weekday * DAY
        else:
            start = bucket_start(row[0], interval)
        groups[start].append(row)
    result = []
    for opened, bars in groups.items():
        first, last = bars[0], bars[-1]
        if first[1] is None:
            result.append([opened, None, None, None, last[4], None])
            continue
        volume = None
        if all(bar[5] is not None for bar in bars):
            volume = str(sum(Decimal(bar[5]) for bar in bars))
        result.append([opened, first[1], max((bar[2] for bar in bars), key=Decimal),
                       min((bar[3] for bar in bars), key=Decimal), last[4], volume])
    return result


def bars(symbol, interval, *, before=None, limit=301):
    if symbol in finance_us_roster.QUALIFIED_COLLISIONS:
        return []
    period = actual_period(interval)
    bounds = " AND opened < ?" if before is not None else ""
    filters = (symbol, period, before) if before is not None else (symbol, period)
    with closing(read_connection(archive_path())) as db:
        sql = ("SELECT opened, open, high, low, close, volume FROM bars "
               "WHERE symbol=? AND period=?" + bounds)
        if period == interval:
            rows = db.execute(sql + " ORDER BY opened DESC LIMIT ?", (*filters, limit)).fetchall()
            return list(reversed(rows))
        rows = db.execute(sql + " ORDER BY opened", filters).fetchall()
    return aggregate(rows, interval)[-limit:]


def chart_rows(symbol, interval, current, *, before=None, limit=301):
    if "_bars" not in current:
        return bars(symbol, interval, before=before, limit=limit)
    rows = [row for row in current["_bars"] if before is None or row[0] < before]
    return (rows if interval == "1d" else aggregate(rows, interval))[-limit:]


def chart_data(symbol, interval, *, local_preview=False):
    available = preview_series(symbol, local_preview=local_preview, include_bars=True)
    pair = instrument(symbol, available)
    daily = available.get((symbol, "1d"), {})
    current = available.get((symbol, actual_period(interval)))
    result = {"pair": pair, "interval": interval, "ticker": {"state": "ok", "data": daily.get("ticker")}}
    if not current:
        result["candles"] = {"state": "unavailable", "data": None}
    else:
        rows = chart_rows(symbol, interval, current)
        result["candles"] = {**current["coverage"], "state": "ok", "cache": "local",
                             "data": rows[-300:], "more": len(rows) > 300}
    return result


def history_data(symbol, interval, before, *, local_preview=False):
    available = preview_series(symbol, local_preview=local_preview, include_bars=True)
    current = available.get((symbol, actual_period(interval)))
    if not current:
        return None
    rows = chart_rows(symbol, interval, current, before=before, limit=901)
    more = len(rows) > 900
    rows = rows[-900:]
    return {"state": "ok", "cache": "local", "earliest": current["coverage"]["first"],
            "data": rows, "nextBefore": rows[0][0] if more else None}
