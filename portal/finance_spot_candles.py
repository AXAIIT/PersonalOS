"""Complete closed spot candle partitions from Binance's official public archives."""

import csv
import hashlib
import io
import json
import shutil
import sqlite3
import zipfile
import zlib
from collections import defaultdict
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from threading import Lock
from time import monotonic, sleep

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from .finance_history import DAY, duration

ARCHIVE = "binance-spot-candles.sqlite3"
BASE = "https://data.binance.vision/data/spot"
PERIODS = ("1s", "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d")
DDL = """CREATE TABLE IF NOT EXISTS candle_days (
    symbol TEXT NOT NULL, period TEXT NOT NULL, day INTEGER NOT NULL,
    count INTEGER NOT NULL, first_open INTEGER NOT NULL, last_open INTEGER NOT NULL, gaps TEXT NOT NULL,
    body BLOB NOT NULL, digest TEXT NOT NULL, source TEXT NOT NULL, source_digest TEXT NOT NULL,
    checked TEXT NOT NULL, PRIMARY KEY (symbol, period, day)
) WITHOUT ROWID"""
QUALITY_DDL = """CREATE TABLE IF NOT EXISTS candle_quality (
    symbol TEXT NOT NULL, period TEXT NOT NULL, day INTEGER NOT NULL, timing_anomalies INTEGER NOT NULL,
    PRIMARY KEY(symbol, period, day)) WITHOUT ROWID"""
ABSENCE_DDL = """CREATE TABLE IF NOT EXISTS candle_absence (
    symbol TEXT NOT NULL, period TEXT NOT NULL, day INTEGER NOT NULL, checked TEXT NOT NULL,
    PRIMARY KEY(symbol, period, day)) WITHOUT ROWID"""


def stamp(day):
    return int(datetime.combine(day, datetime.min.time(), UTC).timestamp() * 1000)


def connection(*, readonly=False):
    path = settings.DATA_ROOT / ARCHIVE
    if readonly:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute(DDL)
    db.execute(QUALITY_DDL)
    db.execute(ABSENCE_DDL)
    return db


def full_row(row, day):
    """Validate all twelve source columns and normalize microsecond ZIP timestamps."""
    if len(row) != 12:
        raise ValueError("Expected 12 Binance Kline columns")
    opened, closed = int(row[0]), int(row[6])
    # Spot export files switched to microseconds in January 2025. REST defaults to ms.
    if opened >= 10**15:
        opened, closed = opened // 1000, closed // 1000
    # Early official records sometimes have shortened/unaligned candles during venue interruptions.
    # Preserve their actual opening and closing times and count those anomalies separately.
    if not day <= opened < day + DAY:
        raise ValueError("Unexpected Kline boundary")
    values = [str(value) for value in row[1:6]]
    opening, high, low, close, volume = map(Decimal, values)
    if (any(not value.is_finite() for value in (opening, high, low, close, volume))
            or low < 0 or volume < 0 or not (low <= opening <= high and low <= close <= high)):
        raise ValueError("Inconsistent Binance OHLCV")
    quote, trades, taker_base, taker_quote = str(row[7]), int(row[8]), str(row[9]), str(row[10])
    volumes = list(map(Decimal, (quote, taker_base, taker_quote)))
    if (trades < 0 or any(not value.is_finite() or value < 0 for value in volumes)
            or volumes[1] > volume or volumes[2] > volumes[0]):
        raise ValueError("Invalid Kline turnover or taker volume")
    return [opened, *values, closed, quote, trades, taker_base, taker_quote, str(row[11])]


def save_day(symbol, period, day, rows, source, checksum):
    if day % DAY or day + DAY > int(datetime.now(UTC).timestamp() * 1000):
        raise ValueError("Only closed UTC days may be archived")
    normalized = [full_row(row, day) for row in rows]
    if not normalized:
        raise ValueError("No source candles")
    opens = [row[0] for row in normalized]
    if opens != sorted(set(opens)):
        raise ValueError("Duplicate or unordered candles")
    body = json.dumps(normalized, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    width = duration(period)
    gaps = [[left + width, right] for left, right in zip([day - width, *opens], [*opens, day + DAY])
            if right > left + width]
    record = (symbol, period, day, len(normalized), opens[0], opens[-1], json.dumps(gaps), zlib.compress(body, level=3), digest,
              source, checksum, datetime.now(UTC).isoformat(timespec="seconds"))
    query = """INSERT INTO candle_days VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, period, day) DO UPDATE SET count=excluded.count,
            first_open=excluded.first_open, last_open=excluded.last_open, gaps=excluded.gaps, body=excluded.body,
            digest=excluded.digest, source=excluded.source, source_digest=excluded.source_digest,
            checked=excluded.checked"""
    with closing(connection()) as db, db:
        db.execute(query, record)
        timing = sum(row[0] % width != 0 or row[6] != row[0] + width - 1 for row in normalized)
        db.execute("INSERT OR REPLACE INTO candle_quality VALUES(?,?,?,?)", (symbol, period, day, timing))
        db.execute("DELETE FROM candle_absence WHERE symbol=? AND period=? AND day=?", (symbol, period, day))
    return len(normalized)


def decode_day(record):
    count, first, last, compressed, digest = record
    body = zlib.decompress(compressed)
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError("Candle archive digest mismatch")
    rows = json.loads(body)
    if len(rows) != count or rows[0][0] != first or rows[-1][0] != last:
        raise ValueError("Candle archive count or boundary mismatch")
    return rows


def existing_days(symbol, period, start, before):
    try:
        with closing(connection(readonly=True)) as db:
            found = db.execute("""SELECT day, count, first_open, last_open, body, digest FROM candle_days
                WHERE symbol=? AND period=? AND day>=? AND day<?""", (symbol, period, start, before))
            good = set()
            for day, *record in found:
                try:
                    if decode_day(record):
                        good.add(day)
                except (ValueError, TypeError, IndexError, zlib.error):
                    continue
            return good
    except (sqlite3.Error, ValueError, TypeError, zlib.error):
        return set()


def absent_days(symbol, period, start, before):
    try:
        with closing(connection(readonly=True)) as db:
            return {day for day, in db.execute("""SELECT day FROM candle_absence
                WHERE symbol=? AND period=? AND day>=? AND day<?""", (symbol, period, start, before))}
    except sqlite3.Error:
        return set()


def coverage_count(symbol, period, start, before):
    try:
        with closing(connection(readonly=True)) as db:
            return db.execute("""SELECT count(*) FROM (SELECT day FROM candle_days
                WHERE symbol=? AND period=? AND day>=? AND day<? UNION SELECT day FROM candle_absence
                WHERE symbol=? AND period=? AND day>=? AND day<?)""", (symbol, period, start, before) * 2).fetchone()[0]
    except sqlite3.Error:
        return 0


def window(symbol, period, start, before, *, full=False):
    """Serve a verified fully covered history window without requiring Binance online."""
    if period not in PERIODS or before <= start:
        return None
    first_day = start // DAY * DAY
    expected = list(range(first_day, before, DAY))
    try:
        with closing(connection(readonly=True)) as db:
            records = db.execute("""SELECT day, count, first_open, last_open, body, digest, checked
                FROM candle_days WHERE symbol=? AND period=? AND day>=? AND day<? ORDER BY day""",
                                 (symbol, period, first_day, before)).fetchall()
        missing = absent_days(symbol, period, first_day, before)
        if sorted({record[0] for record in records} | missing) != expected:
            return None
        rows = [row if full else row[:6] for _, *record, checked in records for row in decode_day(record)
                if start <= row[0] < before]
        return {"source": "Binance", "state": "ok", "data": rows, "cache": "archive",
                "time": min((record[-1] for record in records), default=datetime.now(UTC).isoformat())}
    except (sqlite3.Error, ValueError, TypeError, IndexError, zlib.error):
        return None


def full_window(symbol, period, start, before):
    """Return the verified twelve-column Binance Kline rows for a native period."""
    return window(symbol, period, start, before, full=True)


def aggregate_full_rows(rows, period):
    """Aggregate complete daily Klines into calendar month or year rows, retaining all fields."""
    if period not in {"1M", "1y"}:
        raise ValueError("Only calendar months and years can be derived from daily Klines")
    groups = defaultdict(list)
    for row in rows:
        opened = datetime.fromtimestamp(row[0] / 1000, UTC)
        key = (opened.year, opened.month) if period == "1M" else opened.year
        groups[key].append(row)

    result = []
    for key, group in sorted(groups.items()):
        first, last = group[0], group[-1]
        opening = stamp(date(key[0], key[1], 1)) if period == "1M" else stamp(date(key, 1, 1))
        result.append([
            opening, first[1],
            format(max(Decimal(row[2]) for row in group), "f"),
            format(min(Decimal(row[3]) for row in group), "f"),
            last[4],
            format(sum((Decimal(row[5]) for row in group), Decimal(0)), "f"),
            last[6],
            format(sum((Decimal(row[7]) for row in group), Decimal(0)), "f"),
            sum(row[8] for row in group),
            format(sum((Decimal(row[9]) for row in group), Decimal(0)), "f"),
            format(sum((Decimal(row[10]) for row in group), Decimal(0)), "f"),
            last[11],
        ])
    return result


def derived_window(symbol, period, start, before):
    """Return full-field month/year rows derived only from the complete daily archive."""
    if period not in {"1M", "1y"} or before <= start:
        return None
    daily = full_window(symbol, "1d", start, before)
    if daily is None:
        return None
    return {**daily, "data": aggregate_full_rows(daily["data"], period),
            "period": period, "derivedFrom": "1d"}


def prune_before(period, cutoff):
    """Delete only the selected candle period and its matching quality/absence metadata."""
    if period not in PERIODS or not isinstance(cutoff, date):
        raise ValueError("Invalid candle period or UTC cutoff date")
    boundary = stamp(cutoff)
    removed = {"period": period, "cutoff": cutoff.isoformat()}
    with closing(connection()) as db, db:
        for table in ("candle_days", "candle_absence", "candle_quality"):
            cursor = db.execute(f"DELETE FROM {table} WHERE period=? AND day<?", (period, boundary))
            removed[table] = cursor.rowcount
    return removed


def bounds(symbol, period):
    try:
        with closing(connection(readonly=True)) as db:
            first, last = db.execute("SELECT min(first_open), max(last_open) FROM candle_days WHERE symbol=? AND period=?",
                                     (symbol, period)).fetchone()
            return (first, last) if first is not None else None
    except sqlite3.Error:
        return None


def download_zip(session, url):
    """Verify the official SHA-256 before parsing any data. Missing files are reported separately."""
    check = session.get(url + ".CHECKSUM", timeout=(8, 30))
    if check.status_code == 404:
        return None
    check.raise_for_status()
    expected = check.text.split()[0].lower()
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise ValueError("Invalid checksum file")
    response = session.get(url, timeout=(8, 180))
    response.raise_for_status()
    if hashlib.sha256(response.content).hexdigest() != expected:
        raise ValueError("Binance ZIP checksum mismatch")
    return response.content, expected


def import_zip(session, symbol, period, label, *, monthly, wanted, rejects=None):
    """Store one verified day at a time; interrupted imports can resume at the next day."""
    filename = f"{symbol}-{period}-{label}.zip"
    mode = "monthly" if monthly else "daily"
    url = f"{BASE}/{mode}/klines/{symbol}/{period}/{filename}"
    result = download_zip(session, url)
    if result is None:
        return set()
    content, checksum = result
    rows, saved, current = [], set(), None

    def store():
        if not rows:
            return
        try:
            save_day(symbol, period, current, rows, url, checksum)
            saved.add(current)
        except (ValueError, ArithmeticError) as exc:
            if rejects is None:
                raise
            rejects[current] = f"{url}: {exc}"

    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        member = filename.removesuffix(".zip") + ".csv"
        if archive.namelist() != [member]:
            raise ValueError("Unexpected candle archive member")
        with archive.open(member) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
            for row in csv.reader(stream):
                if not row or row[0].lower() in {"open_time", "opentime"}:
                    continue
                opened = int(row[0])
                if opened >= 10**15:
                    opened //= 1000
                day = opened // DAY * DAY
                if not datetime.fromtimestamp(day / 1000, UTC).strftime("%Y-%m-%d").startswith(label):
                    raise ValueError("Kline outside archive date")
                if current != day:
                    store()
                    if current is not None and day <= current:
                        raise ValueError("Unordered archive days")
                    current, rows = day, []
                if day in wanted:
                    rows.append(row)
            store()
    return saved


_rest_lock = Lock()
_rest_next = 0.0


def rest_page(symbol, period, start, before, limit=1000):
    from . import finance

    global _rest_next
    url = finance.upstream_url("klines", {"symbol": symbol, "interval": period, "startTime": start,
                                         "endTime": before - 1, "limit": limit}, "spot")
    for attempt in range(4):
        with _rest_lock:
            sleep(max(0, _rest_next - monotonic()))
            _rest_next = monotonic() + 0.25
        try:
            response = finance.upstream_get(url, timeout=(5, 15), allow_redirects=False)
            if response.status_code in (418, 429):
                with _rest_lock:
                    _rest_next = max(_rest_next, monotonic() + finance.delay_from(response))
                continue
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            if attempt == 3:
                raise
            sleep(2 ** attempt)
    raise RuntimeError("Binance REST rate-limited")


def import_rest_day(symbol, period, day, *, allow_absence=True):
    rows, cursor = [], day
    while cursor < day + DAY:
        page = rest_page(symbol, period, cursor, day + DAY)
        if not page:
            break
        normalized = [full_row(row, day) for row in page]
        if normalized[0][0] < cursor or len(page) > 1000:
            raise ValueError("Unexpected REST Kline pagination")
        rows.extend(normalized)
        cursor = normalized[-1][0] + 1
        if len(page) < 1000:
            break
    if not rows:
        if not allow_absence:
            raise ValueError("REST returned no rows after a source archive error")
        with closing(connection()) as db, db:
            if db.execute("SELECT 1 FROM candle_days WHERE symbol=? AND period=? AND day=?", (symbol, period, day)).fetchone():
                raise ValueError("Source returned no rows for a previously archived day")
            db.execute("INSERT OR REPLACE INTO candle_absence VALUES(?,?,?,?)",
                       (symbol, period, day, datetime.now(UTC).isoformat(timespec="seconds")))
        return False
    digest = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
    save_day(symbol, period, day, rows, "https://data-api.binance.vision/api/v3/klines", digest)
    return True


def dates(start, end):
    for offset in range((end - start).days):
        yield start + timedelta(days=offset)


def archive_range(symbol, period, start, end, *, refresh=False):
    """Prefer official monthly archives for completed months, then daily archives for gaps."""
    wanted = {stamp(day) for day in dates(start, end)}
    absent = set() if refresh else absent_days(symbol, period, stamp(start), stamp(end))
    if not refresh:
        wanted -= existing_days(symbol, period, stamp(start), stamp(end))
        wanted -= absent
    saved, rejects, errors = set(), {}, {}
    current_month = datetime.now(UTC).date().replace(day=1)
    month_labels = sorted({day.strftime("%Y-%m") for day in dates(start, end)
                           if day < current_month and stamp(day) in wanted})
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods={"GET"}, respect_retry_after_header=True)))
        for label in month_labels:
            if shutil.disk_usage(settings.DATA_ROOT).free < 20 * 1024**3:
                raise RuntimeError("Free disk space below 20 GiB; resume after freeing space")
            selected = {day for day in wanted - saved if datetime.fromtimestamp(day / 1000, UTC).strftime("%Y-%m") == label}
            if selected:
                try:
                    saved |= import_zip(session, symbol, period, label, monthly=True, wanted=selected, rejects=rejects)
                except (ValueError, ArithmeticError, requests.RequestException, zipfile.BadZipFile) as exc:
                    if not refresh:
                        saved |= existing_days(symbol, period, min(selected), max(selected) + DAY) & selected
                    rejects.update((day, f"{label} monthly archive: {exc}") for day in selected - saved)
        for day in sorted(wanted - saved):
            if shutil.disk_usage(settings.DATA_ROOT).free < 20 * 1024**3:
                raise RuntimeError("Free disk space below 20 GiB; resume after freeing space")
            label = datetime.fromtimestamp(day / 1000, UTC).strftime("%Y-%m-%d")
            try:
                saved |= import_zip(session, symbol, period, label, monthly=False, wanted={day}, rejects=rejects)
            except (ValueError, ArithmeticError, requests.RequestException, zipfile.BadZipFile) as exc:
                rejects[day] = f"{label} daily archive: {exc}"
            if day not in saved:
                try:
                    if import_rest_day(symbol, period, day, allow_absence=day not in rejects):
                        saved.add(day)
                except (ValueError, ArithmeticError, requests.RequestException, RuntimeError) as exc:
                    errors[label] = f"{rejects.get(day, 'REST fallback')}; REST: {exc}"
    missing = ((wanted - saved) & absent_days(symbol, period, stamp(start), stamp(end))) | absent
    for day in wanted - saved - missing:
        label = datetime.fromtimestamp(day / 1000, UTC).date().isoformat()
        errors.setdefault(label, "No verified archive coverage")
    return {"symbol": symbol, "period": period, "saved": len(saved), "reused": (end - start).days - len(wanted) - len(absent),
            "missing": [datetime.fromtimestamp(day / 1000, UTC).date().isoformat() for day in sorted(missing)], "errors": errors}
