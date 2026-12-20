"""Latest *trades* for a direct local viewer's current viewport; never a candle or a closing price."""

import os
import re
from collections import OrderedDict, deque
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

from . import finance_alpaca as alpaca, finance_hk_quotes, finance_tradfi as tradfi

MAX_SYMBOLS = 30
URLS = {"iex": alpaca.BASE + "trades/latest", "xhkg": "https://data.alpaca.markets/v3/stocks/xhkg/latest/trades"}
_lock = Lock()
_cache = OrderedDict()
_requests = deque()
_retry = {}


def _identity(code, row):
    if (row != tradfi.INSTRUMENTS.get(code) or row.get("catalogOnly")
            or tradfi.asset_type(row) not in {"stock", "etf"}):
        return None
    if alpaca.supports(code, row) and row["group"] in {"美股", "ETF"}:
        if code in tradfi.IDENTITY_TRANSITIONS and not tradfi.transition_floor(code, row):
            return None
        return "iex", code
    if (row["venue"] == "HKEX" and row["currency"] == "HKD" and row["timezone"] == "Asia/Hong_Kong"
            and row["group"] in {"港股", "ETF"} and re.fullmatch(r"[0-9]{4}|[1-9][0-9]{4}", code)
            and int(code) and row.get("exchangeCode", code.zfill(5)) == code.zfill(5)):
        return "xhkg", f"{int(code)}:XHKG"
    return None


def _trade(code, row, feed, trade, now):
    # XHKG v3 has native-currency strings, MIC m and venue-qualified keys.
    # v2 always requests USD and only an IEX print (exchange V) is accepted.
    venue = ((trade.get("m") == "XHKG") if feed == "xhkg" else
             (isinstance(trade.get("x"), str) and bool(trade["x"])) if feed == "delayed_sip" else
             (trade.get("x") == "V"))
    if not venue or trade.get("currency", row["currency"]) != row["currency"]:
        raise ValueError("Unexpected venue or currency")
    stamp = alpaca._timestamp(trade["t"])
    day = stamp.astimezone(ZoneInfo(row["timezone"])).date()
    floor = tradfi.transition_floor(code, row) or {}
    price = alpaca._number(trade["p"])
    if (stamp > now or (feed == "delayed_sip" and (now - stamp).total_seconds() < 900)
            or day.isoformat() < max(row.get("listed", ""), floor.get("since", ""))
            or price <= 0 or price.adjusted() < -20 or alpaca._number(trade["s"]) <= 0):
        raise ValueError("Invalid trade")
    return {"price": str(price), "time": alpaca._day_stamp(day), "quotedAt": int(stamp.timestamp() * 1000),
            "source": alpaca.SOURCE, "feed": feed}


def _fetch(feed, symbols, visible, credentials):
    clock = monotonic()
    retry, state = _retry.get(feed, (0, None))
    if clock < retry:
        return state, {}
    while _requests and _requests[0] <= clock - 60:
        _requests.popleft()
    if len(_requests) >= 60:
        return "limited", {}
    _requests.append(clock)
    params = {"symbols": ",".join(symbols.values())}
    if feed == "iex":
        params.update(feed="iex", currency="USD")
    try:
        state, result = alpaca._request(URLS[feed], credentials, params)
        if state == "ok":
            trades = result["trades"]
            if not isinstance(trades, dict) or not trades.keys() <= set(symbols.values()):
                raise ValueError("Unexpected symbols")
            data = {}
            now = alpaca._now()
            for code, key in symbols.items():
                try:
                    data[code] = _trade(code, visible[code], feed, trades[key], now)
                except alpaca._failures:
                    continue  # One absent or malformed instrument cannot poison its peers.
            return "ok", data
    except alpaca._failures:
        state = "unavailable"
    if state in {"restricted", "limited"}:
        _retry[feed] = (monotonic() + 60, state)
    return state, {}


def _delayed_us(symbols, visible, credentials):
    try:
        state, result = alpaca._request(
            URLS["iex"], credentials, {"symbols": ",".join(symbols), "feed": "delayed_sip", "currency": "USD"})
        if state != "ok":
            return {}
        trades = result["trades"]
        if not isinstance(trades, dict) or not trades.keys() <= set(symbols):
            return {}
        now = alpaca._now()
        data = {}
        for code in symbols:
            try:
                data[code] = _trade(code, visible[code], "delayed_sip", trades[code], now)
            except alpaca._failures:
                continue
        return data
    except alpaca._failures:
        return {}


def latest(codes, *, iex_only=False):
    """Only authorized local callers; the browser cannot specify a host, feed or credentials."""
    unavailable = {"state": "unsupported", "data": {}}
    if not 1 <= len(codes) <= MAX_SYMBOLS or len(set(codes)) != len(codes):
        return unavailable
    visible = tradfi.visible_catalog()
    if not all(code in visible for code in codes):
        return unavailable
    eligible = {code: pair for code in codes if (pair := _identity(code, visible[code]))}
    feeds = {feed for feed, _ in eligible.values()}
    if len(feeds) != 1:
        return unavailable
    feed = feeds.pop()
    if feed == "xhkg" and (iex_only or os.getenv("ALPACA_HK_LIVE") != "1"):
        return finance_hk_quotes.latest(eligible, visible)
    credentials = alpaca._credentials()
    if not all(credentials) and feed == "xhkg":
        return finance_hk_quotes.latest(eligible, visible)
    if not all(credentials):
        return {"state": "unconfigured", "feed": feed, "data": {}}

    # Coalesce simultaneous requests and hits across overlapping viewports. Never
    # persist entitlements, credentials, quotes or synthetic bars to the archive.
    with _lock:
        retry, failure = _retry.get(feed, (0, None))
        if monotonic() < retry and failure == "restricted" and feed == "xhkg":
            return finance_hk_quotes.latest(eligible, visible)
        if monotonic() < retry and failure == "restricted":
            return {"state": "restricted", "feed": feed, "data": {}}
        pending = {code: key for code, (_, key) in eligible.items()
                   if _cache.get((feed, code), (0,))[0] <= monotonic()}
        state = "ok"
        if pending:
            state, data = _fetch(feed, pending, visible, credentials)
            if state == "ok":
                if feed == "iex":
                    now = alpaca._now().timestamp() * 1000
                    stale = [code for code in pending if code not in data or now - data[code]["quotedAt"] >= 900000]
                    if stale:
                        for code, trade in _delayed_us(stale, visible, credentials).items():
                            if code not in data or data[code]["quotedAt"] < trade["quotedAt"]:
                                data[code] = trade
                for code in pending:
                    _cache[feed, code] = (monotonic() + 12, data.get(code))
                    _cache.move_to_end((feed, code))
                while len(_cache) > 512:
                    _cache.popitem(last=False)
        now = alpaca._now()
        result = {}
        for code in eligible:
            expires, trade = _cache.get((feed, code), (0, None))
            if trade and expires > monotonic() and state != "restricted":
                # This is trade age, not an inference that a market is open.
                age = now.timestamp() * 1000 - trade["quotedAt"]
                if age >= 0:
                    result[code] = {**trade, "session": (
                        "recent" if trade["feed"] != "delayed_sip" and age < 60000 else "delayed")}
        if not result and state == "ok":
            state = "unavailable"
        if feed == "xhkg" and state in {"restricted", "unconfigured"}:
            return finance_hk_quotes.latest(eligible, visible)
        return {"state": state, "feed": feed, "data": result}
