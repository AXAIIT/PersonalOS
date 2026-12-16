"""One selected US listing: native, unadjusted IEX bars, never mixed with daily or local data."""

from collections import OrderedDict, deque
from datetime import datetime, time, timedelta
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

from . import finance_alpaca as alpaca, finance_live, finance_tradfi as tradfi


# API timeframe, duration in minutes, lookback in calendar days.
_PERIODS = {"1m": ("1Min", 1, 10), "5m": ("5Min", 5, 15), "15m": ("15Min", 15, 30),
            "30m": ("30Min", 30, 60), "1h": ("1Hour", 60, 90)}
_LIMIT = 300
_lock = Lock()
_cache = OrderedDict()
_requests = deque()


def eligible(symbol):
    """Use the same confirmed identity, listing and currency as the last-trade API."""
    row = tradfi.visible_catalog().get(symbol)
    return bool(row and finance_live._identity(symbol, row) == ("iex", symbol))


def _bar(raw, start, now, minutes):
    # Alpaca's timestamp is the opening instant, not the last print. 1Hour is
    # the clock hour, not a 60-minute window beginning at the 09:30 auction.
    stamp = alpaca._timestamp(raw["t"])
    if (not start <= stamp <= now or stamp.second or stamp.microsecond
            or stamp.minute % minutes or raw.get("currency", "USD") != "USD"):
        raise ValueError("Invalid IEX bar time or currency")
    o, h, low, c, volume = (alpaca._number(raw[k]) for k in ("o", "h", "l", "c", "v"))
    if (not 0 < low <= min(o, c) <= max(o, c) <= h or low.adjusted() < -20
            or volume <= 0 or volume.adjusted() < -20):
        raise ValueError("Invalid IEX OHLCV")
    return [int(stamp.timestamp() * 1000), str(o), str(h), str(low), str(c), str(volume)]


def _download(symbol, interval, credentials):
    row = tradfi.INSTRUMENTS[symbol]
    frame, minutes, days = _PERIODS[interval]
    ny = ZoneInfo(row["timezone"])
    now = alpaca._now()
    today = now.astimezone(ny).date()
    identity = tradfi.transition_floor(symbol, row) or {}
    since = max(row.get("listed", ""), identity.get("since", ""), (today - timedelta(days=days)).isoformat())
    start = datetime.combine(datetime.fromisoformat(since).date(), time.min, ny)
    if start > now:
        return {"state": "unavailable"}
    params = {"feed": "iex", "currency": "USD", "timeframe": frame, "adjustment": "raw", "asof": today.isoformat(),
              "start": start.isoformat(), "end": now.isoformat(), "limit": _LIMIT, "sort": "desc"}
    rows = []
    seen = set()
    # A bounded recent window, not an exhaustive import. A provider can return
    # fewer than limit even on a non-final page. Tokens never leave the server.
    for _ in range(3):
        clock = monotonic()
        while _requests and _requests[0] <= clock - 60:
            _requests.popleft()
        if len(_requests) >= 30:
            return {"state": "limited"}
        _requests.append(clock)
        state, response = alpaca._get(symbol, "bars", credentials, params.copy())
        if state != "ok":
            return {"state": state}
        bars = response["bars"]
        if bars is None:
            bars = []
        if (not isinstance(bars, list) or len(bars) > _LIMIT or response.get("currency", "USD") != "USD"
                or response.get("feed", "iex") != "iex" or response.get("timeframe", frame) != frame):
            raise ValueError("Invalid IEX response")
        for raw in bars:
            bar = _bar(raw, start, now, minutes)
            if rows and bar[0] >= rows[-1][0]:
                raise ValueError("Non-descending IEX bars")
            rows.append(bar)
            if len(rows) == _LIMIT:
                break
        token = response.get("next_page_token")
        if not token or len(rows) == _LIMIT:
            break
        if not isinstance(token, str) or len(token) > 512 or token in seen:
            raise ValueError("Invalid IEX page token")
        seen.add(token)
        params["page_token"] = token
    if not rows:
        return {"state": "unavailable"}
    opened = rows[0][0]
    return {"state": "ok", "chartThrough": opened, "data": rows[::-1],
            "partial": opened + minutes * 60000 > now.timestamp() * 1000}


def latest(symbol, interval):
    """For loopback-authorized calls only. Do not request or return SIP, quotes or archive rows."""
    context = {"intraday": True, "source": alpaca.SOURCE, "feed": "iex", "symbol": symbol,
               "interval": interval, "adjustment": "raw", "data": [], "chartThrough": None, "partial": False}
    if interval not in _PERIODS or not eligible(symbol):
        return {**context, "state": "unsupported"}
    credentials = alpaca._credentials()
    if not all(credentials):
        return {**context, "state": "unconfigured"}
    # Process-local cache: isolate credentials without retaining the ID/secret in cache keys.
    key = (symbol, interval, hash(tuple(credentials)))
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] > monotonic():
            _cache.move_to_end(key)
            return {**context, **cached[1]}
        try:
            result = _download(symbol, interval, credentials)
        except alpaca._failures:
            result = {"state": "unavailable"}
        ttl = 12 if result["state"] == "ok" else 60
        _cache[key] = (monotonic() + ttl, result)
        _cache.move_to_end(key)
        while len(_cache) > 96:
            _cache.popitem(last=False)
        return {**context, **result}
