"""Binance Stocks admission is separate from market identity and quote coverage.

The reviewed evidence file is an offline allowlist, not an API response. Neither
a local candle archive, a ticker in an exchange master nor a matching derivative
can admit a stock. The full registry is retained for explicit historical links.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit


DIRECT_EVENTS = frozenset({
    "new_stock_trading", "recurring_buy_enabled", "identified_accessible_in_research", "adr_notice",
})
IDENTITY = ("group", "venue", "currency", "timezone")
REFERENCE_GROUPS = {"商品", "外汇"}
US_VENUES = {"NASDAQ", "NYSE", "NYSE Arca", "NYSE American", "Cboe BZX", "IEX"}
# Only explicitly researched share-class aliases. Never normalize by stripping punctuation.
DIRECT_ALIASES = {"BRK.B": "BRK-B"}


def load_evidence():
    path = Path(__file__).with_name("finance_binance_direct_evidence.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # Missing or malformed evidence must never turn the master into the roster.
        return {}


def _direct(symbol, instrument, row, sources, now):
    if not isinstance(row, dict) or row.get("product") != "stocks":
        return False
    event = row.get("event")
    if not isinstance(event, str) or event not in DIRECT_EVENTS:
        return False
    if row.get("tradability", "BUY_SELL") not in ("BUY", "BUY_SELL"):
        return False
    if not row.get("binanceSymbol") or row["binanceSymbol"] not in (symbol, DIRECT_ALIASES.get(symbol)):
        return False
    if any(row.get(key) != instrument.get(key) for key in IDENTITY):
        return False
    group, venue, currency, zone = (row.get(key) for key in IDENTITY)
    if not ((group in ("美股", "ETF") and venue in US_VENUES and currency == "USD" and zone == "America/New_York")
            or (group in ("港股", "ETF") and venue == "HKEX" and currency == "HKD" and zone == "Asia/Hong_Kong")):
        return False
    source = row.get("source")
    url = sources.get(source) if isinstance(source, str) else None
    if not isinstance(url, str):
        return False
    try:
        link = urlsplit(url)
        effective = datetime.fromisoformat(row["effectiveAt"])
        if link.scheme != "https" or link.netloc != "www.binance.com":
            return False
        if not any(part in link.path for part in ("/support/announcement/detail/", "/square/post/",
                                                  "/research/projects/", "/support/faq/detail/")):
            return False
        return effective.tzinfo is not None and effective <= now
    except (ValueError, TypeError, KeyError):
        return False


def admitted_instruments(instruments, evidence, *, now=None):
    """Preserve registry order; only reviewed direct-listing evidence admits securities."""
    now = now or datetime.now(UTC)
    sources = evidence.get("sources") if isinstance(evidence, dict) else None
    listings = evidence.get("listings") if isinstance(evidence, dict) else None
    if not isinstance(sources, dict) or not isinstance(listings, dict):
        sources, listings = {}, {}
    return {symbol: instrument for symbol, instrument in instruments.items()
            if instrument.get("group") in REFERENCE_GROUPS
            or _direct(symbol, instrument, listings.get(symbol), sources, now)}
