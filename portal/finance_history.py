"""Validated Binance candles and reusable local UTC history windows."""

import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.conf import settings


DAY = 86_400_000
PERIODS = (
    ("line", "分时"), ("1s", "1秒"), ("5s", "5秒"), ("15s", "15秒"), ("30s", "30秒"),
    ("1m", "1分"), ("2m", "2分"), ("3m", "3分"), ("5m", "5分"), ("15m", "15分"),
    ("30m", "30分"), ("1h", "1时"), ("2h", "2时"), ("4h", "4时"), ("6h", "6时"),
    ("12h", "12时"), ("1d", "1日"), ("2d", "2日"), ("3d", "3日"), ("5d", "5日"),
    ("1w", "1周"), ("1M", "1月"), ("3M", "3月"),
)
INTERVALS = dict(PERIODS)
DERIVED = {
    "line": "1m", "5s": "1s", "15s": "1s", "30s": "1s", "2m": "1m",
    "2d": "1d", "5d": "1d", "1M": "1d", "3M": "1d",
}
UNITS = {"s": 1000, "m": 60_000, "h": 3_600_000, "d": DAY, "w": 7 * DAY}
WINDOW_BARS = 900
RECHECK_AFTER = timedelta(days=30)
WINDOWS_DDL = """CREATE TABLE IF NOT EXISTS windows (
    market TEXT NOT NULL, symbol TEXT NOT NULL, period TEXT NOT NULL, started INTEGER NOT NULL,
    ends INTEGER NOT NULL, body TEXT NOT NULL, digest TEXT NOT NULL, checked TEXT NOT NULL,
    PRIMARY KEY (market, symbol, period, started)
)"""
WINDOW_UPSERT = """INSERT INTO windows VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (market, symbol, period, started) DO UPDATE SET
    ends=excluded.ends, body=excluded.body, digest=excluded.digest, checked=excluded.checked
    WHERE excluded.ends >= windows.ends OR windows.digest=?"""
WINDOW_USAGE_DDL = """CREATE TABLE IF NOT EXISTS window_usage (
    market TEXT NOT NULL, symbol TEXT NOT NULL, period TEXT NOT NULL, started INTEGER NOT NULL,
    last_access TEXT NOT NULL, PRIMARY KEY (market, symbol, period, started)
)"""
SECONDS_CACHE_WINDOWS = 256
DAILY_DDL = """CREATE TABLE IF NOT EXISTS daily_archive (
    market TEXT NOT NULL, symbol TEXT NOT NULL, first_open INTEGER NOT NULL, last_open INTEGER NOT NULL,
    ends INTEGER NOT NULL, count INTEGER NOT NULL, gaps TEXT NOT NULL, checked TEXT NOT NULL,
    PRIMARY KEY (market, symbol)
)"""


def supported(market, interval):
    return interval in INTERVALS and (market != "tradfi" or not interval.endswith("s"))


def duration(interval):
    return int(interval[:-1]) * UNITS[interval[-1]]


def month_start(year, month=1):
    return int(datetime(year, month, 1, tzinfo=UTC).timestamp() * 1000)


def bucket_start(opened, interval):
    if interval.endswith("M"):
        date = datetime.fromtimestamp(opened / 1000, UTC)
        size = int(interval[:-1])
        return month_start(date.year, (date.month - 1) // size * size + 1)
    width = duration(interval)
    return opened // width * width


def candle_rows(rows, start=0, before=None):
    result = []
    previous = start - 1
    for row in rows:
        opened = row[0]
        if type(opened) is not int or opened <= previous or (before is not None and opened >= before):
            raise ValueError("Unexpected Binance candle timestamp")
        values = row[1:6]
        if len(values) != 5 or any(not isinstance(value, str) for value in values):
            raise ValueError("Unexpected Binance candle values")
        opening, high, low, close, volume = map(Decimal, values)
        if (not all(value.is_finite() for value in (opening, high, low, close, volume))
                or low < 0 or volume < 0 or not (low <= opening <= high and low <= close <= high)):
            raise ValueError("Inconsistent Binance OHLCV")
        result.append([opened, *values])
        previous = opened
    return result


def display_rows(rows, interval, *, trim_first=False):
    source = DERIVED.get(interval, interval)
    if interval in (source, "line"):
        return rows
    groups = defaultdict(list)
    for row in rows:
        groups[bucket_start(row[0], interval)].append(row)
    if trim_first and rows and rows[0][0] not in groups:
        groups.pop(next(iter(groups)))
    return [[opened, group[0][1], max((row[2] for row in group), key=Decimal),
             min((row[3] for row in group), key=Decimal), group[-1][4],
             format(sum(Decimal(row[5]) for row in group), "f")]
            for opened, group in groups.items()]


def window_start(before, interval):
    if interval == "1M":
        year = datetime.fromtimestamp((before - 1) / 1000, UTC).year
        return month_start(year // 10 * 10)
    width = duration(interval) * WINDOW_BARS
    return (before - 1) // width * width


def cache_connection():
    return sqlite3.connect(settings.DATA_ROOT / "binance-candles.sqlite3", timeout=3)


def touch_seconds_window(key):
    """Keep only a bounded LRU of on-demand one-second windows."""
    if key[2] != "1s":
        return
    now = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        with closing(cache_connection()) as db, db:
            db.execute(WINDOW_USAGE_DDL)
            db.execute("INSERT OR REPLACE INTO window_usage VALUES (?,?,?,?,?)", (*key, now))
            expired = db.execute("""SELECT w.market,w.symbol,w.period,w.started FROM windows w
                LEFT JOIN window_usage u ON u.market=w.market AND u.symbol=w.symbol
                    AND u.period=w.period AND u.started=w.started
                WHERE w.period='1s' ORDER BY coalesce(u.last_access,w.checked) DESC
                LIMIT -1 OFFSET ?""", (SECONDS_CACHE_WINDOWS,)).fetchall()
            db.executemany("DELETE FROM windows WHERE market=? AND symbol=? AND period=? AND started=?", expired)
            db.executemany("DELETE FROM window_usage WHERE market=? AND symbol=? AND period=? AND started=?", expired)
    except sqlite3.Error:
        return


def window_values(key, end, rows, checked, replace_digest=""):
    body = json.dumps(rows, separators=(",", ":"))
    return (*key, end, body, hashlib.sha256(body.encode("utf-8")).hexdigest(), checked, replace_digest)


def daily_boundary(market, symbol):
    try:
        with closing(cache_connection()) as db:
            return db.execute("""SELECT first_open, last_open, ends, count, gaps, checked
                                 FROM daily_archive WHERE market=? AND symbol=?""", (market, symbol)).fetchone()
    except sqlite3.Error:
        return None


def save_daily_catalog(market, catalog):
    body = json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
    with closing(cache_connection()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS daily_catalog (market TEXT PRIMARY KEY, body TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO daily_catalog VALUES (?, ?)", (market, body))


def load_daily_catalog(market):
    path = settings.DATA_ROOT / "binance-candles.sqlite3"
    if not path.is_file():
        return None
    try:
        with closing(cache_connection()) as db:
            row = db.execute("SELECT body FROM daily_catalog WHERE market=?", (market,)).fetchone()
            return json.loads(row[0]) if row else None
    except (sqlite3.Error, ValueError):
        return None


def archived_daily(market, symbol, limit=None):
    try:
        with closing(cache_connection()) as db:
            db.execute("BEGIN")
            info = db.execute("""SELECT first_open, last_open, ends, count, gaps, checked
                                 FROM daily_archive WHERE market=? AND symbol=?""", (market, symbol)).fetchone()
            if not info:
                return None
            first, last, end, count, _, checked = info
            parts, size, cursor = [], 0, end
            for start, covered, body, digest in db.execute("""SELECT started, ends, body, digest FROM windows
                    WHERE market=? AND symbol=? AND period='1d' AND started>=? AND started<?
                    ORDER BY started DESC""", (market, symbol, first, end)):
                if (start != max(first, window_start(cursor, "1d")) or covered < cursor
                        or hashlib.sha256(body.encode("utf-8")).hexdigest() != digest):
                    return None
                rows = candle_rows(json.loads(body), start, covered)
                rows = [row for row in rows if row[0] < cursor]
                parts.append(rows)
                size += len(rows)
                cursor = start
                if (limit and size >= limit) or cursor == first:
                    break
            if cursor != first and (not limit or size < limit):
                return None
            rows = [row for part in reversed(parts) for row in part]
            if not rows or rows[-1][0] != last or (cursor == first and len(rows) != count):
                return None
            return {"source": "Binance", "state": "ok", "time": checked, "cache": "local",
                    "data": rows[-limit:] if limit else rows, "end": end}
    except (sqlite3.Error, ValueError, TypeError, IndexError, ArithmeticError):
        return None


def save_daily_archive(market, symbol, before, rows, checked):
    rows = candle_rows(rows, 0, before)
    if not rows or any(row[0] % DAY for row in rows) or before % DAY:
        raise ValueError("Missing or unaligned daily candles")
    first, last = rows[0][0], rows[-1][0]
    gaps = []
    previous = first - DAY
    groups = defaultdict(list)
    for row in rows:
        opened = row[0]
        if opened > previous + DAY:
            gaps.append([previous + DAY, opened])
        block = window_start(opened + 1, "1d")
        groups[block].append(row)
        previous = opened
    if last + DAY < before:
        gaps.append([last + DAY, before])
    width = DAY * WINDOW_BARS
    with closing(cache_connection()) as db, db:
        db.execute(WINDOWS_DDL)
        db.execute(DAILY_DDL)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT ends FROM daily_archive WHERE market=? AND symbol=?", (market, symbol)).fetchone()
        if prior and prior[0] > before:
            raise ValueError("Existing archive covers a newer cutoff")
        db.executemany(WINDOW_UPSERT, (
            window_values((market, symbol, "1d", max(first, block)), min(before, block + width), groups[block], checked)
            for block in range(window_start(first + 1, "1d"), before, width)
        ))
        db.execute("INSERT OR REPLACE INTO daily_archive VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (market, symbol, first, last, before, len(rows), json.dumps(gaps), checked))
    return first, last, len(rows), gaps


def history_window(market, symbol, interval, start, before, fetch, *, prefer_local=False):
    """Use verified closed bars through the saved boundary, fetching only the missing suffix."""
    key = (market, symbol, interval, start)
    query = "SELECT ends, body, digest, checked FROM windows WHERE market=? AND symbol=? AND period=? AND started=?"
    try:
        with closing(cache_connection()) as db, db:
            db.execute(WINDOWS_DDL)
            saved = db.execute(query, key).fetchone()
    except sqlite3.Error:
        saved = None
    rows, covered = [], start
    due = False
    if saved:
        end, body, digest, checked = saved
        if hashlib.sha256(body.encode("utf-8")).hexdigest() == digest:
            try:
                rows = candle_rows(json.loads(body), start, end)
                due = datetime.now(UTC) - datetime.fromisoformat(checked) >= RECHECK_AFTER
                covered = end
                touch_seconds_window(key)
            except (ValueError, TypeError, IndexError, ArithmeticError):
                rows = []
    if covered >= before and (prefer_local or not due):
        return {"source": "Binance", "time": checked, "state": "ok",
                "data": [row for row in rows if row[0] < before], "cache": "local"}
    ending = max(covered, before)
    result = fetch(start if due else covered, ending)
    if result["state"] != "ok":
        if covered >= before:
            return {"source": "Binance", "time": checked, "state": "ok",
                    "data": [row for row in rows if row[0] < before], "cache": "pending_review"}
        return result
    if due:
        rows = result["data"]
    else:
        rows.extend(result["data"])
    try:
        with closing(cache_connection()) as db, db:
            db.execute(WINDOWS_DDL)
            db.execute(WINDOW_UPSERT, window_values(key, ending, rows, result["time"],
                                                    saved[2] if saved and covered == start else ""))
        touch_seconds_window(key)
        return {**result, "data": [row for row in rows if row[0] < before], "cache": "saved"}
    except sqlite3.Error:
        return {**result, "data": [row for row in rows if row[0] < before], "cache": "unavailable"}
