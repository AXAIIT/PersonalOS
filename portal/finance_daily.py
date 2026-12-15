"""Bounded daily coverage audit and read-only overlay for four instruments.

Nothing in this module writes the archive, guesses sessions, synthesizes bars,
or mixes vendor feeds. Publication due dates and observed bars are distinct.
"""
from datetime import UTC, datetime
from decimal import Decimal, DecimalException

from . import finance_tradfi as tradfi
from .finance_sessions import coverage_window


PILOT_FEEDS = {"AAPL": "sip", "QQQ": "sip", "005930": "krx-eod", "069500": "krx-eod"}
MIN_OVERLAP = 5
PRICE_TOLERANCE = Decimal(".001")
AUDIT_SOURCES = {"sip": "Alpaca SIP", "krx-eod": "韩国金融委员会 / KRX"}
SOURCE_BASIS = {"sip": "split", "krx-eod": "raw"}


def archive_basis(archive):
    if not archive:
        return None
    coverage = archive["coverage"]
    if coverage.get("adjustment") in {"split", "raw"}:
        return coverage["adjustment"]
    # Recognize explicit legacy labels produced by the original importer. A
    # similar-looking price must not promote an unverified basis to "split".
    label = coverage.get("basis", "")
    if label == "拆股调整 · 不含分红复权" or label.startswith("拆股调整 · 不含分红复权 · "):
        return "split"
    if label in {"原市场成交日线 · 未复权", "原市场成交日线 · 原始未复权"}:
        return "raw"
    return None



def utc_day(stamp):
    return datetime.fromtimestamp(stamp / 1000, UTC).date()


def matches(local, online):
    try:
        return all(Decimal(a) > 0 and Decimal(b) > 0
                   and abs(Decimal(b) / Decimal(a) - 1) <= PRICE_TOLERANCE
                   for a, b in zip(local[1:5], online[1:5], strict=True))
    except (DecimalException, TypeError, ValueError):
        return False


def verified_prices(archive, archive_days, online, relevant):
    overlap = set(online).intersection(archive_days, relevant)
    matched = not archive or (len(overlap) >= MIN_OVERLAP
                              and all(matches(archive_days[d], online[d]) for d in overlap))
    return matched, len(overlap)


def summarize_rows(rows, actual, feed, interval):
    through = rows[-1][0] if rows else None
    if not rows or interval == "1d":
        return rows, through
    # The Korean market-data permission is original daily display only.
    if feed == "krx-eod" or interval not in tradfi.DAILY_PERIODS:
        return [], None
    # An internal gap can affect a historical bucket too. Rebuild only those
    # particular weeks/months/quarters from archive and approved online days.
    buckets = {bar[0] for bar in tradfi.aggregate(rows, interval)}
    combined = [actual[d] for d in sorted(actual)]
    return [bar for bar in tradfi.aggregate(combined, interval) if bar[0] in buckets], through


def overlay(symbol, instrument, result, archive, interval, *, now=None):
    feed = PILOT_FEEDS[symbol]
    now = now or datetime.now(UTC)
    window = coverage_window(symbol, instrument, now, feed)
    source = AUDIT_SOURCES[feed]
    if feed == "krx-eod":
        source += " ETF 日线" if symbol == "069500" else " 股票日线"
    # A missing certified calendar prevents conclusions about missing days,
    # not display of past bars that the primary provider actually returned.
    # With an archive, still require five matching sessions before extending.
    local = tradfi.bars(symbol, "1d", limit=600) if archive else []
    floor = utc_day(archive["coverage"]["first"]) if archive else None
    archive_days = {utc_day(row[0]): row for row in local}
    basis = archive_basis(archive)
    consistent_basis = not archive or basis == SOURCE_BASIS[feed]
    primary = result.get("historyFeed") == feed
    online = {utc_day(row[0]): row for row in result.get("rows", ())} if primary else {}
    if window is None:
        matched, overlap = verified_prices(archive, archive_days, online, online)
        newest = max(archive_days, default=None)
        actual = dict(archive_days)
        extra = []
        if matched and consistent_basis:
            for day in sorted(online):
                if newest is None or day > newest:
                    actual[day] = online[day]
                    extra.append(online[day])
        audit = {"state": "calendarUnknown", "source": source, "overlap": overlap,
                 "backfilled": len(extra), "mismatch": bool(online and not matched),
                 "basisMismatch": bool(online and not consistent_basis)}
        rows, through = summarize_rows(extra, actual, feed, interval)
        return audit, rows, through
    expected = set(window.expected)
    pending = set(window.pending)
    iso = lambda day: day.isoformat() if day else None
    audit = {
        "source": source,
        "windowStart": iso(window.start),
        "windowEnd": iso(window.end),
        "marketThrough": iso(max(expected | pending, default=None)),
        "dueThrough": iso(max(expected, default=None)),
        "pending": [day.isoformat() for day in sorted(pending)],
        "nextDue": window.next_due.isoformat() if window.next_due else None,
        "overlap": 0,
    }
    matched, audit["overlap"] = verified_prices(archive, archive_days, online, expected)
    if not primary:
        audit["state"] = "archive"
        audit["sourceState"] = result.get("primaryState") or result.get("state")
    elif not online:
        audit["state"] = "archive"
        audit["sourceState"] = result.get("historyState") or "unavailable"
    elif not consistent_basis:
        audit["state"] = "basisUnknown" if basis is None else "basisMismatch"
    elif not matched:
        audit["state"] = "unmatched"
    else:
        audit["state"] = "verified" if archive else "providerOnly"
    # Only add missing dates in the certified lookback. An explicit missing
    # date is never represented by a previous bar or by zero volume.
    additions = {d: r for d, r in online.items() if matched and consistent_basis and d in expected and d not in archive_days
                 and (floor is None or d >= floor)}
    actual = archive_days | additions
    visible_expected = sorted(d for d in expected if floor is None or d >= floor)
    missing = [day for day in visible_expected if day not in actual]
    cut = missing[0] if missing else None
    continuous = [day for day in visible_expected if day in actual and (cut is None or day < cut)]
    audit.update({
        "windowStart": iso(max(window.start, floor)) if floor is not None and floor <= window.end else iso(window.start),
        "lastObserved": iso(max((d for d in actual if d in expected or d in pending), default=None)),
        "contiguousThrough": iso(continuous[-1] if continuous else None),
        "missing": [day.isoformat() for day in missing],
        "backfilled": len(additions),
        "tested": len(visible_expected),
    })
    if not archive:
        # The audit has a 90-day horizon; an independent provider chart is
        # allowed to render all returned *completed* bars, including earlier
        # history that has no verified calendar in the audit.
        older_completed = {d: r for d, r in online.items() if d < window.start}
        all_rows = older_completed | additions
        return (audit, *summarize_rows([all_rows[d] for d in sorted(all_rows)], all_rows, feed, interval))
    rows = [additions[day] for day in sorted(additions)]
    rows, through = summarize_rows(rows, actual, feed, interval)
    return audit, rows, through


def independent_daily(symbol, result, audit, archive, interval):
    """Offers a separate series when an archive cannot safely be joined."""
    if not archive or interval != "1d" or result.get("historyFeed") != PILOT_FEEDS[symbol]:
        return None
    if (audit["state"] not in {"unmatched", "basisUnknown", "basisMismatch"}
            and not (audit.get("basisMismatch") or audit.get("mismatch"))):
        return None
    rows = result.get("rows") or []
    if not rows:
        return None
    return {"source": audit["source"], "data": rows}
