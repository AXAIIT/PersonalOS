"""Original-market instruments and read-only access to their local archives."""

import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.http import Http404

from .finance_history import DAY, bucket_start


INSTRUMENTS = json.loads(Path(__file__).with_name("finance_tradfi_instruments.json").read_text(encoding="utf-8"))
ALIASES = {alias: code for code, row in INSTRUMENTS.items() for alias in row.get("legacy", [])}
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


def resolve(symbol):
    code = symbol.upper()
    code = ALIASES.get(code, code)
    if code not in INSTRUMENTS:
        raise Http404
    return code


def archive_path():
    return settings.DATA_ROOT / ARCHIVE


def read_connection(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def series_rows(symbol=None):
    path = archive_path()
    if not path.is_file():
        return {}
    clause, values = (" WHERE symbol=?", (symbol,)) if symbol else ("", ())
    with closing(read_connection(path)) as db:
        return {(code, period): json.loads(metadata) for code, period, metadata in
                db.execute("SELECT symbol, period, metadata FROM series" + clause, values)}


def instrument(symbol, available):
    entry = INSTRUMENTS[symbol]
    daily = available.get((symbol, "1d"), {})
    periods = [period for code, period in available if code == symbol]
    if daily:
        periods += ["1w", "1M", "3M"]
    return {key: value for key, value in entry.items() if key != "legacy"} | {
        "symbol": symbol, "base": symbol, "periods": periods, "coverage": daily.get("coverage"),
    }


def market_data(catalog_only=False):
    available = series_rows()
    pairs = {symbol: instrument(symbol, available) for symbol in INSTRUMENTS}
    prices = {code: row["ticker"] for (code, period), row in available.items() if period == "1d"}
    return {"catalog": {"state": "ok", "data": pairs}, "ticker": (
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


def chart_data(symbol, interval):
    available = series_rows(symbol)
    pair = instrument(symbol, available)
    daily = available.get((symbol, "1d"), {})
    current = available.get((symbol, actual_period(interval)))
    result = {"pair": pair, "interval": interval, "ticker": {"state": "ok", "data": daily.get("ticker")}}
    if not current:
        result["candles"] = {"state": "unavailable", "data": None}
    else:
        rows = bars(symbol, interval)
        result["candles"] = {**current["coverage"], "state": "ok", "cache": "local",
                             "data": rows[-300:], "more": len(rows) > 300}
    return result


def history_data(symbol, interval, before):
    current = series_rows(symbol).get((symbol, actual_period(interval)))
    if not current:
        return None
    rows = bars(symbol, interval, before=before, limit=901)
    more = len(rows) > 900
    rows = rows[-900:]
    return {"state": "ok", "cache": "local", "earliest": current["coverage"]["first"],
            "data": rows, "nextBefore": rows[0][0] if more else None}
