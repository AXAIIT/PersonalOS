"""Read-only Alpaca market data; no trading API calls."""

import os
import re
from collections import deque
from datetime import UTC, datetime, time as wall_time, timedelta
from decimal import Decimal, DecimalException
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import requests

from . import finance_tradfi as tradfi


SOURCE = "Alpaca"
BASE = "https://data.alpaca.markets/v2/stocks/"
VENUES = {"NASDAQ", "NYSE", "NYSE American", "NYSE Arca", "Cboe BZX", "Texas Stock Exchange"}
SAFE_SYMBOL = re.compile(r"[A-Z][A-Z0-9]*(?:\.[A-Z0-9]+)?", re.ASCII)
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)$", re.ASCII)
_failures = (requests.RequestException, ValueError, KeyError, TypeError, AttributeError,
             OverflowError, DecimalException, OSError)
_cache = {}
_locks = [Lock() for _ in range(32)]
_retry_lock = Lock()
_retry_at = 0.0
_request_times = deque()
REQUESTS_PER_MINUTE = 90  # Shared by bars, paginated days and trades per process.
_console_credentials = None


def set_console_credentials(pair):
    # runlocal only: never put these credentials in os.environ (browser/child process inheritance).
    global _console_credentials
    _console_credentials = pair


def _credentials():
    if _console_credentials is not None:
        return _console_credentials
    return os.getenv("APCA_API_KEY_ID", "").strip(), os.getenv("APCA_API_SECRET_KEY", "").strip()


def configured():
    return all(_credentials())


def supports(symbol, instrument):
    # PCG is the parent PG&E Corporation, not its similarly named utility
    # subsidiary. An older local directory identifies it as the subsidiary.
    # https://www.sec.gov/Archives/edgar/data/1004980/000100498026000048/pcg-20260630.htm
    if symbol == "PCG" and (not isinstance(instrument, dict) or not re.match(
            r"^PG&E Corporation\b", instrument.get("name", ""), re.I)):
        return False
    return (isinstance(instrument, dict) and tradfi.INSTRUMENTS.get(symbol) == instrument and bool(SAFE_SYMBOL.fullmatch(symbol))
            and not instrument.get("catalogOnly")
            and bool(tradfi.asset_type(instrument)) and instrument["venue"] in VENUES
            and instrument["currency"] == "USD" and instrument["timezone"] == "America/New_York")


def _now():
    return datetime.now(UTC)


def _request(url, credentials, params):
    global _retry_at
    with _retry_lock:
        now = monotonic()
        while _request_times and _request_times[0] <= now - 60:
            _request_times.popleft()
        if now < _retry_at or len(_request_times) >= REQUESTS_PER_MINUTE:
            return "limited", None
        _request_times.append(now)
    key, secret = credentials
    response = requests.get(url, params=params,
                            headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
                            timeout=(2, 3), allow_redirects=False)
    if response.status_code == 429:
        header = (response.headers.get("Retry-After", "") or "")[:10]
        seconds = max(60, min(3600, int(header))) if header.isascii() and header.isdecimal() else 60
        with _retry_lock:
            _retry_at = max(_retry_at, monotonic() + seconds)
        return "limited", None
    if response.status_code in {401, 403}:
        return "restricted", None
    if response.status_code != 200:
        return "unavailable", None
    # Parse JSON decimals directly; do not round a market price through binary floats.
    return "ok", response.json(parse_float=Decimal)


def _get(symbol, path, credentials, params):
    state, result = _request(BASE + symbol + "/" + path, credentials, {"currency": "USD", **params})
    if state != "ok":
        return state, None
    if result["symbol"] != symbol:
        raise ValueError("Alpaca returned another symbol")
    return "ok", result


def _timestamp(raw):
    if not isinstance(raw, str) or not STAMP.fullmatch(raw):
        raise ValueError("Invalid Alpaca timestamp")
    return datetime.fromisoformat(raw)


def _number(raw):
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
        raise ValueError("Invalid Alpaca number")
    value = Decimal(str(raw))
    if not value.is_finite() or abs(value) > 10 ** 20:
        raise ValueError("Invalid Alpaca number")
    return value


def _day_stamp(day):
    return int(datetime.combine(day, wall_time.min, UTC).timestamp() * 1000)


def _latest_trade(symbol, instrument, credentials, now, ny):
    state, response = _get(symbol, "trades/latest", credentials, {"feed": "iex"})
    if state != "ok":
        return {"state": state}
    trade = response.get("trade")
    if not trade:
        return {"state": "unavailable"}
    stamp = _timestamp(trade["t"])
    day = stamp.astimezone(ny).date()
    price = _number(trade["p"])
    if (trade["x"] != "V" or price <= 0 or _number(trade["s"]) <= 0 or stamp > now
            or day.isoformat() < instrument.get("listed", "")):
        raise ValueError("Invalid IEX trade")
    return {
        "state": "ok", "source": SOURCE, "feed": "iex",
        "quotedAt": int(stamp.timestamp() * 1000), "sourceTimestamp": trade["t"],
        # Fresh IEX print, not a claim about consolidated or market-open status.
        "session": "recent" if now - stamp < timedelta(minutes=1) else "delayed",
        "ticker": {"price": str(price), "time": _day_stamp(day), "high": None,
                   "low": None, "value": None, "change": None},
    }


def _daily_history(symbol, instrument, credentials, now, ny, *, limit=300, floor=None):
    today = now.astimezone(ny).date()
    last_close_boundary = datetime.combine(today, wall_time.min, ny) - timedelta(seconds=1)
    # A previous NY day only, and strictly outside the SIP subscription window.
    end = min(last_close_boundary.astimezone(UTC), now - timedelta(minutes=20))
    if end < last_close_boundary:
        last_close_boundary -= timedelta(days=1)
        end = last_close_boundary.astimezone(UTC)
    start = datetime.combine(today - timedelta(days=455 if limit <= 300 else 2 * limit), wall_time.min, ny)
    if floor is not None:
        start = max(start, datetime.combine(floor, wall_time.min, ny))
    if start > end:
        return {"state": "ok", "rows": []}
    # Durable imports request the entity matching the current NY date and
    # also refuse earlier bars where ticker history may refer to another issue.
    params = {"feed": "sip", "timeframe": "1Day", "adjustment": "split", "asof": today.isoformat() if floor else "-",
              "start": start.isoformat(), "end": end.isoformat(), "limit": 1000, "sort": "asc"}
    rows = []
    previous = -1
    # A bounded query normally fits one page. An incomplete history set must
    # never be appended to the local archive as if there were no missing bars.
    page_tokens = set()
    for _ in range(3):
        state, response = _get(symbol, "bars", credentials, params)
        if state != "ok":
            return {"state": state}
        bars = response.get("bars")
        if bars is None:
            bars = []
        if not isinstance(bars, list) or len(bars) > 1000:
            raise ValueError("Invalid daily response")
        for raw in bars:
            stamp = _timestamp(raw["t"])
            day = stamp.astimezone(ny).date()
            # Bars are stamped at exchange-local midnight by the API.
            if not start <= stamp <= end or stamp.astimezone(ny).time() != wall_time.min:
                raise ValueError("Invalid daily bar timestamp")
            if day.isoformat() < instrument.get("listed", ""):
                continue
            opened = _day_stamp(day)
            o, h, l, c, v = (_number(raw[key]) for key in ("o", "h", "l", "c", "v"))
            if opened <= previous or not 0 < l <= min(o, c) <= max(o, c) <= h or v < 0:
                raise ValueError("Invalid daily OHLCV")
            rows.append([opened, str(o), str(h), str(l), str(c), str(v)])
            previous = opened
        token = response.get("next_page_token")
        if not token:
            return {"state": "ok", "rows": rows[-limit:]}
        if not isinstance(token, str) or len(token) > 512 or token in page_tokens:
            raise ValueError("Invalid daily page token")
        page_tokens.add(token)
        params["page_token"] = token
    return {"state": "unavailable"}


def _load(fn, symbol, instrument, credentials, now, ny, ttl):
    key = (fn.__name__, symbol)
    cached = _cache.get(key)
    if cached and cached[0] > monotonic():
        return cached[1]
    try:
        result = fn(symbol, instrument, credentials, now, ny)
    except _failures:
        result = {"state": "unavailable"}
    _cache[key] = (monotonic() + (ttl if result["state"] == "ok" else 60), result)
    return result


def historical_daily(symbol, instrument, *, limit=300, floor=None):
    """Download completed SIP days only; the selected-history caller caches results."""
    if not supports(symbol, instrument) or type(limit) is not int or not 1 <= limit <= 1000:
        return {"state": "unsupported"}
    credentials = _credentials()
    if not all(credentials):
        return {"state": "unconfigured"}
    try:
        return _daily_history(symbol, instrument, credentials, _now(), ZoneInfo("America/New_York"), limit=limit, floor=floor)
    except _failures:
        return {"state": "unavailable"}


def snapshot(symbol, instrument, *, include_history=True):
    if not supports(symbol, instrument):
        return {"state": "unsupported"}
    credentials = _credentials()
    if not all(credentials):
        return {"state": "unconfigured"}
    with _locks[hash(symbol) % len(_locks)]:
        now = _now()
        ny = ZoneInfo("America/New_York")
        trade = _load(_latest_trade, symbol, instrument, credentials, now, ny, 45)
        history = (_load(_daily_history, symbol, instrument, credentials, now, ny, 900)
                   if include_history else {})
        rows = history.get("rows", [])
        quoted_at = trade.get("quotedAt")
        if quoted_at is not None and (now.timestamp() * 1000 - quoted_at) >= 60000:
            trade = {**trade, "session": "delayed"}
        if trade["state"] == "ok" and (not rows or trade["session"] == "recent" or trade["ticker"]["time"] > rows[-1][0]):
            quote = trade
        elif rows:
            day, opening, high, low, close, volume = rows[-1]
            change = str((Decimal(close) / Decimal(rows[-2][4]) - 1) * 100) if len(rows) > 1 else None
            quote = {"state": "ok", "source": SOURCE, "feed": "sip", "session": "eod", "quotedAt": None,
                     "ticker": {"price": close, "high": high, "low": low, "time": day,
                                "value": volume, "change": change, "sessionOpen": opening}}
        else:
            state = trade["state"]
            if state == "unavailable" and history.get("state") in {"limited", "restricted"}:
                state = history["state"]
            return {"state": state}
        return {**quote, "rows": rows, "historySource": SOURCE, "historyFeed": "sip",
                "historyState": history.get("state")}
