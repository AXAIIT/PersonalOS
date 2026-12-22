"""Optional exchange-matched quotes and daily extensions; never mutate local archives."""

import os
import re
from collections import OrderedDict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, DecimalException
from threading import Lock
from time import monotonic, time
from zoneinfo import ZoneInfo

import requests

from . import finance_alpaca, finance_daily, finance_hk_roster, finance_krx, finance_tradfi as tradfi


MICS = {"NASDAQ": "XNAS", "NYSE": "XNYS", "NYSE American": "XASE", "NYSE Arca": "ARCX",
        "Cboe BZX": "BATS", "HKEX": "XHKG", "TWSE": "XTAI", "上交所": "XSHG", "KRX": "XKRX"}
STOCK_TYPES = {"Common Stock", "Preferred Stock", "American Depositary Receipt",
               "Depositary Receipt", "Global Depositary Receipt", "REIT"}
_cache = {}
_locks = [Lock() for _ in range(32)]
_retry_at = 0
_history_cache = OrderedDict()
_history_cache_lock = Lock()
_history_locks = [Lock() for _ in range(32)]
_history_cache_size = 96
HK_COUNTER = re.compile(r"[0-9]{4,5}")


def fetch(endpoint, symbol, instrument, key, *, expected_types=None, **options):
    global _retry_at
    if monotonic() < _retry_at:
        return "limited", None
    mic = MICS[instrument["venue"]]
    response = requests.get(
        "https://api.twelvedata.com/" + endpoint,
        params={"symbol": symbol, "mic_code": mic, "interval": "1day", **options},
        headers={"Authorization": "apikey " + key}, timeout=(2, 4), allow_redirects=False)
    data = response.json() if response.status_code == 200 else {}
    code = data.get("code", response.status_code)
    if code == 429:
        retry = response.headers.get("Retry-After", "")
        _retry_at = monotonic() + (min(86400, max(60, int(retry))) if retry.isdigit() else 60)
        return "limited", None
    if code in (401, 403):
        return "restricted", None
    if code != 200 or data.get("status") == "error":
        return "unavailable", None
    meta = data["meta"] if endpoint == "time_series" else data
    if (meta["symbol"], meta["mic_code"], meta["currency"]) != (symbol, mic, instrument["currency"]):
        raise ValueError("Instrument mismatch")
    if endpoint == "time_series":
        types = expected_types if expected_types is not None else (
            {"ETF"} if tradfi.asset_type(instrument) == "etf" else STOCK_TYPES)
        if meta["type"] not in types or meta["interval"] != "1day":
            raise ValueError("Incompatible series")
    return "ok", data


def number(value):
    result = Decimal(str(value))
    if not result.is_finite() or abs(result) > 10 ** 20:
        raise ValueError("Invalid price or volume")
    return result


def bar(row, today):
    # Daily bars use the exchange's calendar date, encoded as UTC midnight like the archive.
    day = datetime.strptime(row["datetime"], "%Y-%m-%d").replace(tzinfo=UTC)
    o, h, low, c = [number(row[field]) for field in ("open", "high", "low", "close")]
    volume = number(row["volume"]) if row.get("volume") is not None else None
    if (day.date() > today or not 0 < low <= min(o, c) <= max(o, c) <= h
            or (volume is not None and volume < 0)):
        raise ValueError("Invalid daily bar")
    return [int(day.timestamp() * 1000), str(o), str(h), str(low), str(c),
            str(volume) if volume is not None else None]


def snapshot(symbol, instrument, key):
    # Only the selected security is fetched. Concurrent readers share a bounded
    # per-symbol result (symbols are restricted to the static catalog).
    with _locks[hash(symbol) % len(_locks)]:
        cached = _cache.get(symbol)
        if cached and cached[0] > monotonic():
            return cached[1]
        try:
            result = download(symbol, instrument, key)
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError,
                AttributeError, OverflowError, DecimalException, OSError):
            result = {"state": "unavailable"}
        ttl = 300 if result.get("session") in {"closed", "eod"} else 60
        _cache[symbol] = (monotonic() + ttl, result)
        return result


def download(symbol, instrument, key):
    state, series = fetch("time_series", symbol, instrument, key, outputsize=300, adjust="splits")
    if not series:
        return {"state": state}
    zone = ZoneInfo(instrument["timezone"])
    today = datetime.now(zone).date()
    rows = [bar(row, today) for row in reversed(series["values"])
            if row["datetime"] >= instrument.get("listed", "")]
    if not rows or any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
        raise ValueError("Invalid dates")
    session, quoted_at, change = "eod", None, None
    if instrument["timezone"] == "America/New_York":
        state, quote = fetch("quote", symbol, instrument, key)
        if not quote:
            return {"state": state}
        current = bar(quote, today)
        if current[0] < rows[-1][0]:
            raise ValueError("Outdated quote")
        if current[0] == rows[-1][0]:
            rows.pop()
        rows.append(current)
        if quote.get("percent_change") is not None:
            change = str(number(quote["percent_change"]))
        # timestamp marks the bar open, not the last price. Only the provider's
        # last minute timestamp can establish recency during a trading session.
        stamp = quote.get("last_quote_at")
        if stamp and 0 < stamp <= time() and datetime.fromtimestamp(stamp, zone).date().isoformat() == quote["datetime"]:
            quoted_at = stamp * 1000
        if quote.get("is_market_open") is False:
            session = "closed"
        else:
            session = "recent" if (quote.get("is_market_open") is True and quoted_at
                                   and time() - stamp < 180) else "delayed"
    if change is None and len(rows) > 1:
        change = str((Decimal(rows[-1][4]) / Decimal(rows[-2][4]) - 1) * 100)
    day, opening, high, low, close, volume = rows[-1]
    return {"state": "ok", "session": session, "quotedAt": quoted_at, "rows": rows,
            "ticker": {"price": close, "high": high, "low": low, "value": volume, "time": day, "change": change, "sessionOpen": opening}}


KRX_SOURCE = "韩国金融委员会（KRX 日线）"


def provider_snapshot(symbol, instrument, local_preview):
    """Enable the pilot sources only on trusted local instances."""
    if instrument.get("catalogOnly"):
        return {"state": "unsupported"}
    source = None
    if finance_alpaca.supports(symbol, instrument):
        source = "Alpaca"
        result = finance_alpaca.snapshot(symbol, instrument) if local_preview else None
    elif finance_krx.supports(symbol, instrument):
        source = KRX_SOURCE
        result = finance_krx.snapshot(symbol, instrument) if local_preview else None
        if result and result["state"] == "ok":
            result = {**result, "source": result.get("source") or source, "feed": "krx-eod",
                      "historySource": result.get("source") or source, "historyFeed": "krx-eod"}
    else:
        result = None

    if result and result["state"] == "ok":
        return result
    key = os.environ.get("TWELVE_DATA_API_KEY", "").strip() if local_preview else ""
    if key:
        backup = snapshot(symbol, instrument, key)
        if backup["state"] == "ok" or not result or result["state"] == "unconfigured":
            return {**backup, "source": "Twelve Data", "primaryState": (result or {}).get("state")}
    return {**(result or {"state": "unconfigured"}), "source": source or "Twelve Data"}


def _imported_feed(symbol, instrument):
    """Only reviewed registry entries, never an unclassified directory row."""
    kind = tradfi.asset_type(instrument)
    if kind not in {"stock", "etf"}:
        return None
    if (tradfi.US_ROSTER_CODES and symbol in tradfi.US_ROSTER_CODES
            and finance_alpaca.supports(symbol, instrument)):
        return "sip"
    if (tradfi.HK_ROSTER.get(symbol) == instrument and instrument["venue"] == "HKEX"
            and instrument["currency"] == "HKD" and instrument["timezone"] == "Asia/Hong_Kong"
            and HK_COUNTER.fullmatch(symbol)
            and finance_hk_roster.canonical_code(instrument.get("exchangeCode")) == symbol):
        return "twelve-data-eod"
    return None


def _hong_kong_date():
    return datetime.now(ZoneInfo("Asia/Hong_Kong")).date()


def _hk_history(symbol, instrument, *, limit=300, floor=None):
    if type(limit) is not int or not 1 <= limit <= 1000:
        return {"state": "unsupported"}
    key = os.environ.get("TWELVE_DATA_API_KEY", "").strip()
    if not key:
        return {"state": "unconfigured"}
    # Date-only end bound prevents current-session candles from being treated
    # as historical or complete, regardless of this account's data latency.
    end = _hong_kong_date() - timedelta(days=1)
    if floor is not None and floor > end:
        return {"state": "ok", "rows": []}
    options = {"start_date": floor.isoformat()} if floor is not None else {}
    kind = {"ETF"} if tradfi.asset_type(instrument) == "etf" else {"Common Stock", "Preferred Stock"}
    state, series = fetch("time_series", symbol, instrument, key, expected_types=kind,
                          outputsize=limit, order="desc", adjust="splits", end_date=end.isoformat(), **options)
    if state != "ok" or not series:
        return {"state": state}
    records = series["values"]
    if not isinstance(records, list) or len(records) > limit:
        raise ValueError("Unexpected daily history size")
    rows = [bar(row, end) for row in reversed(records) if row["datetime"] >= instrument.get("listed", "")]
    if (any(a[0] >= b[0] for a, b in zip(rows, rows[1:]))
            or floor is not None and rows and datetime.fromtimestamp(rows[0][0] / 1000, UTC).date() < floor):
        raise ValueError("Unexpected daily history order")
    return {"state": "ok", "rows": rows}


def _selected_history(symbol, instrument, feed):
    key = (feed, symbol)
    with _history_locks[hash(key) % len(_history_locks)]:
        with _history_cache_lock:
            cached = _history_cache.get(key)
            if cached and cached[0] > monotonic():
                _history_cache.move_to_end(key)
                return cached[1]
        try:
            if feed == "sip":
                from . import finance_tradfi_supplement as supplement
                floor = supplement.verified_floor(symbol, instrument)
                if symbol in tradfi.IDENTITY_TRANSITIONS and not floor:
                    return {"state": "unsupported"}
                result = finance_alpaca.historical_daily(
                    symbol, instrument, **({"floor": date.fromisoformat(floor["since"])} if floor else {}))
            else:
                result = _hk_history(symbol, instrument)
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError,
                AttributeError, OverflowError, DecimalException, OSError):
            result = {"state": "unavailable"}
        if result["state"] == "ok" and not result.get("rows"):
            result = {"state": "unavailable"}
        ttl = 900 if result["state"] == "ok" else 60
        with _history_cache_lock:
            _history_cache[key] = (monotonic() + ttl, result)
            _history_cache.move_to_end(key)
            while len(_history_cache) > _history_cache_size:
                _history_cache.popitem(last=False)
        return result


def _imported_daily(symbol, instrument, interval, local_preview):
    context = {"historyOnly": True}
    feed = _imported_feed(symbol, instrument) if local_preview else None
    if not feed:
        return {"state": "unsupported"}
    archive = tradfi.series_rows(symbol)
    if (symbol, "1d") in archive or (symbol, tradfi.actual_period(interval)) in archive:
        # Never join the external history to an imported archive of unknown
        # price basis. Leave the archived chart, ticker and pagination alone.
        return {**context, "state": "archive"}
    if interval not in tradfi.DAILY_PERIODS:
        return {**context, "state": "unsupported"}
    source = finance_alpaca.SOURCE if feed == "sip" else "Twelve Data"
    result = _selected_history(symbol, instrument, feed)
    if result["state"] != "ok":
        return {**context, "state": result["state"], "source": source}
    rows = result["rows"]
    day, opening, high, low, close, volume = rows[-1]
    change = str((Decimal(close) / Decimal(rows[-2][4]) - 1) * 100) if len(rows) > 1 else None
    ticker = {"price": close, "high": high, "low": low, "value": volume, "time": day, "change": change, "sessionOpen": opening}
    return {**context, "state": "ok", "source": source, "feed": feed, "historyFeed": feed,
            "session": "eod", "quotedAt": None, "ticker": ticker, "chart": "extended",
            "data": rows if interval == "1d" else tradfi.aggregate(rows, interval), "chartThrough": day}


def latest_data(symbol, interval, *, local_preview=False, alpaca_only=False):
    instrument = tradfi.INSTRUMENTS[symbol]
    if alpaca_only:
        # A direct local reader may request US Alpaca data, not owner-only
        # archives, other providers or symbols outside the current directory.
        from . import finance_live
        if (interval not in tradfi.DAILY_PERIODS or symbol not in tradfi.visible_catalog()
                or finance_live._identity(symbol, instrument) != ("iex", symbol)):
            return {"state": "unsupported"}
        local_preview = False
    if instrument.get("catalogOnly"):
        return {"state": "unsupported"}
    if local_preview:
        from . import finance_tradfi_supplement as supplement
        period = tradfi.actual_period(interval)
        original = tradfi.original_preview_series(symbol, local_preview=True, periods={"1d", period})
        if any(original.get((symbol, key), {}).get("_archive") for key in {"1d", period}):
            if (symbol not in tradfi.BASE_INSTRUMENTS or tradfi.asset_type(instrument) not in {"stock", "etf"}
                    or instrument["venue"] not in MICS):
                return {"historyOnly": True, "state": "archive"}
            # Quotes keep their own source and timestamp. Shared history is
            # one entire prior archive, never a base for online extensions.
            result = dict(provider_snapshot(symbol, instrument, local_preview))
            result.pop("rows", None)
            archived_day = original.get((symbol, "1d"))
            if (archived_day and result.get("ticker")
                    and result["ticker"]["time"] < archived_day["coverage"]["last"]):
                return {"state": "outdated", "source": result["source"]}
            return {**result, "chart": "archive"}
        if supplement.path().is_file() and (symbol, "1d") not in original and supplement.series_rows(symbol):
            return {"historyOnly": True, "state": "archive"}
    if symbol not in tradfi.BASE_INSTRUMENTS:
        return _imported_daily(symbol, instrument, interval, local_preview or alpaca_only)
    if tradfi.asset_type(instrument) not in {"stock", "etf"} or instrument["venue"] not in MICS:
        return {"state": "unsupported"}
    if alpaca_only:
        result = {"source": finance_alpaca.SOURCE, **finance_alpaca.snapshot(symbol, instrument)}
    else:
        result = provider_snapshot(symbol, instrument, local_preview).copy()
    if (local_preview or alpaca_only) and symbol in finance_daily.PILOT_FEEDS and interval in tradfi.DAILY_PERIODS:
        archive = tradfi.series_rows(symbol).get((symbol, "1d"))
        audit, extra, through = finance_daily.overlay(symbol, instrument, result, archive, interval)
        separate = finance_daily.independent_daily(symbol, result, audit, archive, interval)
        result = {k: v for k, v in result.items() if k != "rows"}
        if result["state"] != "ok":
            return {**result, "dailyAudit": audit}
        if archive and result["ticker"]["time"] < archive["coverage"]["last"]:
            # A stale quote must not replace a more recent archive price;
            # valid historical gap repairs are independent of that quote.
            result["ticker"] = None
        chart = "extended" if extra else "unmatched" if separate else "archive"
        return {**result, "dailyAudit": audit, "chart": chart, "data": extra,
                "chartThrough": through, "separateDaily": separate}
    if result["state"] != "ok":
        return result
    rows = result.pop("rows")
    archive = tradfi.series_rows(symbol).get((symbol, "1d"))
    if archive and result["ticker"]["time"] < archive["coverage"]["last"]:
        return {"state": "outdated", "source": result["source"]}
    # Intraday charts never receive daily bars. FSC allows original daily
    # display only; do not build derived weekly/monthly/quarterly bars.
    if (not rows or interval not in tradfi.DAILY_PERIODS
            or (result.get("historyFeed") == "krx-eod" and interval != "1d")):
        return {**result, "chart": "archive"}
    if archive:
        # Refuse to join across an unverified split, a stale series or different
        # price basis. The quote remains independently usable in the summary.
        local = tradfi.bars(symbol, "1d", limit=100)
        last = local[-1]
        overlap = next((row for row in rows if row[0] == last[0]), None)
        if not overlap or abs(Decimal(overlap[4]) / Decimal(last[4]) - 1) > Decimal(".001"):
            return {**result, "chart": "unmatched"}
        rows = [row for row in rows if row[0] > last[0]]
        if interval != "1d" and rows:
            # Include the archive's portion of the first extended week/month/quarter.
            start = tradfi.aggregate(rows[:1], interval)[0][0]
            rows = [row for row in local if row[0] >= start] + rows
    chart_through = rows[-1][0] if rows else None
    if interval != "1d":
        rows = tradfi.aggregate(rows, interval)
    return {**result, "chart": "extended" if rows else "archive",
            "chartThrough": chart_through, "data": rows}
