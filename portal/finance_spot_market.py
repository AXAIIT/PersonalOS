"""Persistent raw spot trades, order book snapshots and incremental updates."""

import csv
import hashlib
import io
import json
import sqlite3
import tempfile
import zipfile
import zlib
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal
from time import time_ns

import requests
from django.conf import settings

ARCHIVE = "binance-spot-market.sqlite3"
DAY_US = 86_400_000_000
TRADE_SOURCE = "https://data.binance.vision/data/spot/daily/trades"
TABLES = (
    """CREATE TABLE IF NOT EXISTS trades (
        symbol TEXT NOT NULL, trade_id INTEGER NOT NULL, traded_us INTEGER NOT NULL,
        price TEXT NOT NULL, quantity TEXT NOT NULL, buyer_maker INTEGER NOT NULL,
        quote_quantity TEXT, best_match INTEGER, source TEXT NOT NULL,
        PRIMARY KEY (symbol, trade_id)) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS trade_time ON trades(symbol, traded_us, trade_id)",
    """CREATE TABLE IF NOT EXISTS trade_days (
        symbol TEXT NOT NULL, day INTEGER NOT NULL, count INTEGER NOT NULL,
        first_id INTEGER NOT NULL, last_id INTEGER NOT NULL, gaps TEXT NOT NULL,
        source TEXT NOT NULL, source_digest TEXT NOT NULL, checked_us INTEGER NOT NULL,
        PRIMARY KEY (symbol, day)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS trade_gaps (
        symbol TEXT NOT NULL, first_id INTEGER NOT NULL, last_id INTEGER NOT NULL,
        detected_us INTEGER NOT NULL, resolved_us INTEGER,
        PRIMARY KEY (symbol, first_id, last_id)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS trade_maintenance (
        symbol TEXT PRIMARY KEY, next_day TEXT NOT NULL) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS book_segments (
        id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, started_us INTEGER NOT NULL,
        snapshot_us INTEGER NOT NULL, initial_id INTEGER NOT NULL, snapshot BLOB NOT NULL,
        depth_limit INTEGER NOT NULL, last_id INTEGER NOT NULL, last_event_us INTEGER,
        ended_us INTEGER, end_reason TEXT)""",
    "CREATE INDEX IF NOT EXISTS book_symbol ON book_segments(symbol, started_us)",
    """CREATE TABLE IF NOT EXISTS book_updates (
        segment_id INTEGER NOT NULL REFERENCES book_segments(id), final_id INTEGER NOT NULL,
        first_id INTEGER NOT NULL, event_us INTEGER NOT NULL, received_us INTEGER NOT NULL,
        body BLOB NOT NULL, PRIMARY KEY (segment_id, final_id)) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS book_time ON book_updates(segment_id, event_us)",
)
TRADE_INSERT = "INSERT OR IGNORE INTO trades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
TRADE_IMPORT = """INSERT INTO trades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(symbol, trade_id) DO UPDATE SET traded_us=excluded.traded_us,
    price=excluded.price, quantity=excluded.quantity, buyer_maker=excluded.buyer_maker,
    quote_quantity=excluded.quote_quantity, best_match=excluded.best_match, source=excluded.source
    WHERE trades.source!='archive' OR excluded.source='archive'"""


def now_us():
    return time_ns() // 1000


def timestamp_us(value):
    value = int(value)
    if value < 10**15:
        value *= 1000
    if not 0 < value < 10**17:
        raise ValueError("Invalid Binance timestamp")
    return value


def flag(value):
    if value is True or str(value).lower() == "true":
        return 1
    if value is False or str(value).lower() == "false":
        return 0
    raise ValueError("Invalid Binance boolean")


def decimal_text(value, *, zero=False):
    value = str(value)
    number = Decimal(value)
    if not number.is_finite() or number < 0 or (not zero and number == 0):
        raise ValueError("Invalid Binance numeric value")
    return value


def trade_row(symbol, trade_id, traded, price, quantity, buyer_maker, quote=None, best=None, source="websocket"):
    trade_id = int(trade_id)
    if trade_id < 0:
        raise ValueError("Negative trade ID")
    return (symbol, trade_id, timestamp_us(traded), decimal_text(price), decimal_text(quantity), flag(buyer_maker),
            decimal_text(quote, zero=True) if quote is not None else None, flag(best) if best is not None else None, source)


def websocket_trade(symbol, event):
    if event["e"] != "trade" or event["s"] != symbol:
        raise ValueError("Wrong trade stream")
    return trade_row(symbol, event["t"], event["T"], event["p"], event["q"], event["m"])


def rest_trade(symbol, event):
    return trade_row(symbol, event["id"], event["time"], event["price"], event["qty"], event["isBuyerMaker"],
                     event["quoteQty"], event["isBestMatch"], "rest")


def pack(value):
    return zlib.compress(json.dumps(value, separators=(",", ":")).encode(), level=3)


def unpack(value):
    return json.loads(zlib.decompress(value))


def depth_levels(rows):
    if not isinstance(rows, list):
        raise ValueError("Invalid depth side")
    return [[decimal_text(price), decimal_text(quantity, zero=True)] for price, quantity in rows]


def book_snapshot(response):
    sequence = int(response["lastUpdateId"])
    if sequence < 0:
        raise ValueError("Invalid book sequence")
    return sequence, {"bids": depth_levels(response["bids"]), "asks": depth_levels(response["asks"])}


def book_update(symbol, event):
    if event["e"] != "depthUpdate" or event["s"] != symbol:
        raise ValueError("Wrong depth stream")
    first, last = int(event["U"]), int(event["u"])
    if first < 0 or last < first:
        raise ValueError("Invalid update sequence")
    return first, last, timestamp_us(event["E"]), {"bids": depth_levels(event["b"]), "asks": depth_levels(event["a"])}


def connection(*, readonly=False):
    path = settings.DATA_ROOT / ARCHIVE
    if readonly:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    for statement in TABLES:
        db.execute(statement)
    return db


def last_trade(db, symbol):
    return db.execute("SELECT max(trade_id) FROM trades WHERE symbol=?", (symbol,)).fetchone()[0]


def resolve_trade_gaps(db, symbol, first, last):
    gaps = db.execute("""SELECT first_id, last_id FROM trade_gaps WHERE symbol=? AND resolved_us IS NULL
        AND first_id<=? AND last_id>=?""", (symbol, last, first)).fetchall()
    for lo, hi in gaps:
        count, = db.execute("SELECT count(*) FROM trades WHERE symbol=? AND trade_id BETWEEN ? AND ?",
                            (symbol, lo, hi)).fetchone()
        if count == hi - lo + 1:
            db.execute("UPDATE trade_gaps SET resolved_us=? WHERE symbol=? AND first_id=? AND last_id=?",
                       (now_us(), symbol, lo, hi))


def next_trade_day(symbol, initial):
    with closing(connection()) as db, db:
        db.execute("INSERT OR IGNORE INTO trade_maintenance VALUES(?,?)", (symbol, initial.isoformat()))
        return datetime.fromisoformat(db.execute("SELECT next_day FROM trade_maintenance WHERE symbol=?", (symbol,)).fetchone()[0]).date()


def advance_trade_day(symbol, day):
    with closing(connection()) as db, db:
        db.execute("UPDATE trade_maintenance SET next_day=? WHERE symbol=? AND next_day<?",
                   (day.isoformat(), symbol, day.isoformat()))


def utc_day_us(day):
    return int(datetime.combine(day, datetime.min.time(), UTC).timestamp()) * 1_000_000


def prune_before(cutoff: date):
    """Keep market records on or after a UTC date, preserving active book segments."""
    cutoff_us = utc_day_us(cutoff)
    result = {"cutoff": cutoff.isoformat(), "trades": 0, "trade_days": 0,
              "trade_gaps": 0, "book_updates": 0, "book_segments": 0}
    with closing(connection()) as db:
        symbols = [row[0] for row in db.execute("""SELECT symbol FROM trade_maintenance
            UNION SELECT symbol FROM trade_days UNION SELECT symbol FROM book_segments""")]
        for symbol in symbols:
            with db:
                before = db.total_changes
                db.execute("DELETE FROM trades WHERE symbol=? AND traded_us<?", (symbol, cutoff_us))
                result["trades"] += db.total_changes - before
                before = db.total_changes
                db.execute("DELETE FROM trade_days WHERE symbol=? AND day<?", (symbol, cutoff_us))
                result["trade_days"] += db.total_changes - before
                before = db.total_changes
                db.execute("DELETE FROM trade_gaps WHERE symbol=? AND detected_us<?", (symbol, cutoff_us))
                result["trade_gaps"] += db.total_changes - before

        expired = [row[0] for row in db.execute("""SELECT id FROM book_segments
            WHERE ended_us IS NOT NULL AND ended_us<? ORDER BY id""", (cutoff_us,))]
        for segment in expired:
            with db:
                before = db.total_changes
                db.execute("DELETE FROM book_updates WHERE segment_id=?", (segment,))
                result["book_updates"] += db.total_changes - before
                before = db.total_changes
                db.execute("DELETE FROM book_segments WHERE id=?", (segment,))
                result["book_segments"] += db.total_changes - before
        result["deferred_active_segments"] = db.execute("""SELECT count(*) FROM book_segments
            WHERE ended_us IS NULL AND started_us<?""", (cutoff_us,)).fetchone()[0]
    return result


def start_book(db, symbol, snapshot, depth_limit, started, captured):
    sequence, book = book_snapshot(snapshot)
    with db:
        db.execute("""UPDATE book_segments SET ended_us=coalesce(last_event_us,snapshot_us), end_reason='interrupted'
            WHERE symbol=? AND ended_us IS NULL""", (symbol,))
        cursor = db.execute("""INSERT INTO book_segments(symbol,started_us,snapshot_us,initial_id,snapshot,depth_limit,last_id)
            VALUES(?,?,?,?,?,?,?)""", (symbol, started, captured, sequence, pack(book), depth_limit, sequence))
    return cursor.lastrowid, sequence


def finish_book(db, segment, reason):
    with db:
        db.execute("""UPDATE book_segments SET ended_us=coalesce(last_event_us,snapshot_us),end_reason=?
            WHERE id=? AND ended_us IS NULL""", (reason, segment))


def replay_book(segment, before_us):
    """Rebuild one continuous segment at or before the requested Binance event time."""
    with closing(connection(readonly=True)) as db:
        record = db.execute("SELECT snapshot,initial_id,snapshot_us,last_event_us FROM book_segments WHERE id=?", (segment,)).fetchone()
        if not record or not record[2] <= before_us <= max(record[2], record[3] or 0):
            return None
        raw, sequence, _, _ = record
        book = {side: dict(levels) for side, levels in unpack(raw).items()}
        for first, final, body in db.execute("""SELECT first_id, final_id, body FROM book_updates
            WHERE segment_id=? AND event_us<=? ORDER BY final_id""", (segment, before_us)):
            if first > sequence + 1 or final <= sequence:
                raise ValueError("Discontinuous archive segment")
            for side, levels in unpack(body).items():
                for price, quantity in levels:
                    if Decimal(quantity) == 0:
                        book[side].pop(price, None)
                    else:
                        book[side][price] = quantity
            sequence = final
        return {"sequence": sequence, "bids": sorted(book["bids"].items(), key=lambda item: Decimal(item[0]), reverse=True),
                "asks": sorted(book["asks"].items(), key=lambda item: Decimal(item[0]))}


def archive_trade_day(symbol, day):
    """Stream a checked Binance raw-trade ZIP to disk and import in bounded batches."""
    label = day.isoformat()
    day_us = int(datetime.combine(day, datetime.min.time(), UTC).timestamp()) * 1_000_000
    if day_us + DAY_US > now_us():
        raise ValueError("Cannot import an unfinished UTC day")
    filename = f"{symbol}-trades-{label}.zip"
    url = f"{TRADE_SOURCE}/{symbol}/{filename}"
    with closing(connection()) as db:
        saved = db.execute("SELECT count,first_id,last_id FROM trade_days WHERE symbol=? AND day=?", (symbol, day_us)).fetchone()
        actual = db.execute("""SELECT count(*),min(trade_id),max(trade_id) FROM trades
            WHERE symbol=? AND traded_us>=? AND traded_us<? AND source='archive'""",
                            (symbol, day_us, day_us + DAY_US)).fetchone() if saved else None
        if saved and saved == actual:
            return {"state": "reused", "count": saved[0]}
        with requests.Session() as session:
            check = session.get(url + ".CHECKSUM", timeout=(8, 30))
            if check.status_code == 404:
                return {"state": "missing", "count": 0}
            check.raise_for_status()
            expected = check.text.split()[0].lower()
            if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
                raise ValueError("Invalid trade archive checksum")
            with tempfile.TemporaryFile(dir=settings.DATA_ROOT) as target:
                digest = hashlib.sha256()
                with session.get(url, stream=True, timeout=(8, 120)) as response:
                    response.raise_for_status()
                    for block in response.iter_content(1024 * 1024):
                        target.write(block)
                        digest.update(block)
                if digest.hexdigest() != expected:
                    raise ValueError("Trade ZIP checksum mismatch")
                target.seek(0)
                return import_trade_zip(db, symbol, day_us, target, filename, url, expected)


def import_trade_zip(db, symbol, day_us, source_file, filename, url, checksum):
    first = previous = None
    count, gaps, batch = 0, [], []
    with zipfile.ZipFile(source_file) as archive:
        member = filename.removesuffix(".zip") + ".csv"
        if archive.namelist() != [member]:
            raise ValueError("Unexpected trade archive member")
        with archive.open(member) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
            for row in csv.reader(stream):
                if not row or row[0].lower() in {"id", "trade_id", "tradeid"}:
                    continue
                trade_id, price, quantity, quote, traded, maker, best = row
                trade = trade_row(symbol, trade_id, traded, price, quantity, maker, quote, best, "archive")
                if not day_us <= trade[2] < day_us + DAY_US or (previous is not None and trade[1] <= previous):
                    raise ValueError("Trade outside source day or out of sequence")
                if first is None:
                    first = trade[1]
                elif trade[1] > previous + 1:
                    gaps.append([previous + 1, trade[1] - 1])
                previous = trade[1]
                batch.append(trade)
                count += 1
                if len(batch) >= 10_000:
                    with db:
                        db.executemany(TRADE_IMPORT, batch)
                    batch = []
    if count == 0:
        return {"state": "empty", "count": 0}
    with db:
        db.executemany(TRADE_IMPORT, batch)
        db.execute("INSERT OR REPLACE INTO trade_days VALUES(?,?,?,?,?,?,?,?,?)",
                   (symbol, day_us, count, first, previous, json.dumps(gaps), url, checksum, now_us()))
        resolve_trade_gaps(db, symbol, first, previous)
    return {"state": "saved", "count": count, "gaps": gaps}
