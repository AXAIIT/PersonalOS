"""Conservative admission from a reviewed Binance US Stocks parameters snapshot."""
from datetime import UTC, datetime
import json
import re
from types import MappingProxyType

from .finance_catalog_audit import EXCHANGES, NASDAQ_URL, OTHER_URL, SYMBOL


SOURCE = "https://www.binance.com/en/trade-parameters?biz=stocks"
VENUES = {"NASDAQ", *EXCHANGES.values()}
SHA256 = re.compile(r"[0-9a-f]{64}")
# Official issuer identities, not a general policy to resolve ticker clashes.
COLLISIONS = MappingProxyType({
    "BZ": ("XNAS.BZ", "NASDAQ", r"^kanzhun limited\b.*\b(?:deposit[ao]ry shares?|ADSs?)\b"),
    "CL": ("XNYS.CL", "NYSE", r"^colgate-palmolive\b.*\bcommon (?:stock|shares?)\b"),
})
QUALIFIED_COLLISIONS = frozenset(info[0] for info in COLLISIONS.values())


def qualified_collision(symbol, old, current):
    """Keep both sides of only the two audited stock/commodity collisions."""
    spec = COLLISIONS.get(symbol)
    if not spec or not old:
        return None
    qualified, venue, issuer = spec
    if ((old.get("group"), old.get("venue"), old.get("currency"), old.get("timezone"))
            != ("商品", "现货参考市场", "", "UTC")
            or (current.get("group"), current.get("venue"), current.get("currency"), current.get("timezone"))
            != ("美股", venue, "USD", "America/New_York")
            or not re.search(issuer, current.get("name", ""), re.I)):
        return None
    return qualified


def load_roster(path):
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        captured = datetime.fromisoformat(value["capturedAt"])
        if (value.get("schema") != 1 or value.get("source") != SOURCE
                or value.get("completeCapture") is not True or value.get("currentTradabilityVerified") is not False
                or not captured.tzinfo or captured > datetime.now(UTC)
                or not SHA256.fullmatch(value["capturedCodeFileSha256"])):
            return None
        if value.get("columns") != ["canonical", "binanceSymbol", "securityName", "venue", "isETF"]:
            return None
        references = value["reference"]
        for label, source in (("nasdaq", NASDAQ_URL), ("other", OTHER_URL)):
            ref = references[label]
            if ref.get("source") != source or not SHA256.fullmatch(ref["sha256"]):
                return None
            datetime.strptime(ref["fileCreated"], "%m%d%Y%H:%M")
        size = value["uniqueCodeCount"]
        rows = value["rows"]
        review = value["review"]
        if (type(size) is not int or not 1 <= size <= 30000 or not isinstance(rows, list) or not rows
                or not isinstance(review, dict) or not all(isinstance(codes, list) for codes in review.values())):
            return None
        codes = [row[1] for row in rows]
        codes.extend(code for exclusions in review.values() for code in exclusions)
        repeated = value["repeatedCodes"]
        captured_size = value["capturedRowCount"]
        if (len(codes) != size or len(set(codes)) != size or not isinstance(repeated, dict)
                or not repeated.keys() <= set(codes) or not all(type(n) is int and n >= 2 for n in repeated.values())
                or type(captured_size) is not int or captured_size != size + sum(n - 1 for n in repeated.values())
                or captured_size > 30000):
            return None
        instruments = {}
        for canonical, raw, name, venue, etf in rows:
            if (not SYMBOL.fullmatch(canonical) or not SYMBOL.fullmatch(raw) or canonical in instruments
                    or canonical in QUALIFIED_COLLISIONS
                    or (canonical != raw and (raw, canonical) != ("BRK-B", "BRK.B"))
                    or not isinstance(name, str) or not name.strip() or len(name) > 255
                    or venue not in VENUES or type(etf) is not bool):
                return None
            instruments[canonical] = {"name": name, "group": "ETF" if etf else "美股", "venue": venue,
                                      "currency": "USD", "timezone": "America/New_York",
                                      "binanceSymbol": raw}
        return instruments
    except (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError, OverflowError):
        return None


def apply_roster(original, roster):
    """Overlay display identities without overwriting incompatible archival tickers."""
    if roster is None:
        return original, None
    merged = dict(original)
    eligible = set()
    aliases = {alias: target for target, row in original.items() for alias in row.get("legacy", [])}
    fields = ("group", "venue", "currency", "timezone")
    for code, current in roster.items():
        if code in QUALIFIED_COLLISIONS:
            continue
        old = original.get(code)
        if code in aliases and aliases[code] != code:
            continue
        if old and any(old.get(key) != current[key] for key in fields):
            qualified = qualified_collision(code, old, current)
            if qualified and qualified not in merged and qualified not in aliases:
                merged[qualified] = {**current, "displaySymbol": code, "catalogOnly": True}
                eligible.add(qualified)
            continue
        if old is None:
            merged[code] = current
        eligible.add(code)
    return merged, frozenset(eligible)
