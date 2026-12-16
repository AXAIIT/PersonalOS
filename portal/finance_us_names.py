"""Presentation-only names for U.S. stocks and ETFs; never pricing identities."""
import re
from functools import lru_cache
from unicodedata import combining, east_asian_width


HAN = re.compile(r"[\u3400-\u9fff]")
# Names already verified from individual issuer/regulatory publications. This is
# a small fallback for the bundled roster, not a copy of the local US snapshot.
BUNDLED_FULL_NAMES = {
    # https://www.sec.gov/Archives/edgar/data/1158114/000143774926005875/aaoi20251231_10k.htm
    "AAOI": ("NASDAQ", "美股", "应用光电", "Applied Optoelectronics, Inc. - Common Stock"),
    # https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm
    "AAPL": ("NASDAQ", "美股", "苹果", "Apple Inc. - Common Stock"),
    # https://www.invesco.com/us/en/financial-products/etfs/invesco-qqq-trust-series-1.html
    "QQQ": ("NASDAQ", "ETF", "纳斯达克 100 ETF", "Invesco QQQ Trust, Series 1"),
    # https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy
    "SPY": ("NYSE Arca", "ETF", "标普 500 ETF", "State Street SPDR S&P 500 ETF Trust"),
}
IDENTITY = ("group", "venue", "currency", "timezone")
COMMON_SHARE = re.compile(
    r"(?:\s+-\s+|\s*[,;]\s*|\s+)"
    r"(?:class\s+[a-z0-9]+\s+|series\s+[a-z0-9]+\s+)?"
    r"(?:(?:new\s+|non[- ]voting\s+)?(?:common|ordinary|capital)\s+(?:stock|shares?)"
    r"|(?:american\s+)?deposit[ao]ry\s+(?:shares?|receipts?)(?:,?\s+each\b.+)?"
    r"|ADSs?|ADRs?)\.?$", re.I,
)
LEGAL_FORM = re.compile(
    r",?\s+(?:inc(?:orporated)?|corp(?:oration)?|co(?:mpany)?|ltd|limited|plc|n\.v|s\.a|a\.g|l\.?l\.?c)\.?"
    r"(?=\s+(?:[IVX]{1,6}|[0-9]+)$|$)", re.I,
)
EXCHANGE_TRADED_FUND = re.compile(r"\bexchange[- ]traded fund(?: shares)?\b", re.I)
ETF_SHARES = re.compile(r"\bETF Shares$", re.I)
ETF_TRUST = re.compile(r"\bETF Trust$", re.I)
ETF_LIST_BOILERPLATE = re.compile(r"\s+ETF(?= - |$)", re.I)
STATE_STREET_SPDR = re.compile(r"^State Street (?=SPDR\b)", re.I)
QQQ_TRUST = re.compile(r"^Invesco QQQ Trust, Series 1$", re.I)
ENGLISH_IN_PARENS = re.compile(r"[（(]([A-Za-z][^（）()]*)[）)]$")
LIST_WIDTH = 34


def is_us_security(entry):
    return (entry.get("group") in {"美股", "ETF"} and entry.get("currency") == "USD"
            and entry.get("timezone") == "America/New_York")


def same_market(first, second):
    return second and all(first.get(field) == second.get(field) for field in IDENTITY)


@lru_cache(maxsize=16384)
def short_name(full, is_etf):
    normalized = " ".join(full.split())
    if is_etf:
        if QQQ_TRUST.fullmatch(normalized):
            return "Invesco QQQ"
        return ETF_TRUST.sub("ETF", ETF_SHARES.sub("ETF", EXCHANGE_TRADED_FUND.sub("ETF", normalized)))
    issuer = COMMON_SHARE.sub("", normalized).rstrip(" ,.-")
    return LEGAL_FORM.sub("", issuer).strip(" ,.-") or normalized


def columns(value):
    return sum(0 if combining(char) else 2 if east_asian_width(char) in {"F", "W"} else 1
               for char in value)


def compact_etf(value):
    # ETF families often start with the same long issuer/strategy label.
    # Keep contiguous whole words at both ends so the underlying, expiry,
    # or direction at the end still distinguishes sibling products.
    branded = STATE_STREET_SPDR.sub("", value)
    if columns(branded) <= LIST_WIDTH:
        return branded
    # The user is already in the ETF tab. Reserve the narrow list space
    # for fund-specific words when the type suffix is otherwise redundant.
    branded = ETF_LIST_BOILERPLATE.sub("", branded)
    if columns(branded) <= LIST_WIDTH:
        return branded
    words = branded.split()
    if len(words) < 3 or columns(words[0]) > 12:
        return ""
    head = words[0]
    index = 1
    while index < len(words) - 1 and columns(head + " " + words[index]) <= 12:
        head += " " + words[index]
        index += 1
    tail = []
    for word in reversed(words[index + 1:]):
        candidate = " ".join([word, *tail])
        if columns(head + " … " + candidate) > LIST_WIDTH:
            break
        tail.insert(0, word)
    return head + " … " + " ".join(tail) if tail else ""


@lru_cache(maxsize=16384)
def compact_name(value, is_etf=False):
    """Bound list labels only; search and details retain the unclipped text."""
    widths = [0 if combining(char) else 2 if east_asian_width(char) in {"F", "W"} else 1
              for char in value]
    if sum(widths) <= LIST_WIDTH:
        return value
    if is_etf and not HAN.search(value) and (fragment := compact_etf(value)):
        return fragment
    width = 0
    for index, size in enumerate(widths):
        width += size
        if width >= LIST_WIDTH:
            # Budget for the ellipsis; leave combining marks attached to the
            # preceding character, and prefer a word boundary in Latin text.
            prefix = value[:index]
            word = prefix.rfind(" ")
            return (prefix[:word] if word >= LIST_WIDTH // 2 and not HAN.search(value)
                    else prefix).rstrip(" ,.-") + "…"
    return value


def metadata(symbol, entry, *, bundled=None, roster=None):
    if not is_us_security(entry):
        return {}
    original = entry["name"]
    # Match the locally reviewed row only within the same market identity.
    # A qualified equity key can have a look-alike commodity in the old registry.
    roster_row = (roster or {}).get(entry.get("displaySymbol", symbol))
    matching_snapshot = same_market(entry, roster_row)
    localized = bundled["name"] if same_market(entry, bundled) else original
    chinese = localized if HAN.search(localized) else ""
    bilingual = ENGLISH_IN_PARENS.search(chinese)
    if bilingual and not HAN.search(bilingual[1]):
        chinese = chinese[:bilingual.start()].rstrip()
    if matching_snapshot:
        full = roster_row["name"]
    else:
        fallback = BUNDLED_FULL_NAMES.get(symbol)
        if fallback and (entry["venue"], entry["group"], original) == fallback[:3]:
            full = fallback[3]
        else:
            full = "" if HAN.search(original) else original
    short = short_name(full, entry["group"] == "ETF") if full else ""
    # A curated existing English brand such as SpaceX is a better short name
    # than a legal issuer string. Only adopt it with the same bundled identity.
    if matching_snapshot and same_market(entry, bundled) and not HAN.search(localized):
        brand = short_name(localized, entry["group"] == "ETF")
        if len(brand) < len(short):
            short = brand
    return {"fullName": full, "shortName": short, "chineseName": chinese,
            "displayName": compact_name(chinese or short, entry["group"] == "ETF")}
