"""Presentation-only names for U.S. stocks and ETFs; never pricing identities."""
import re
from functools import lru_cache

from . import finance_us_labels as labels
from .finance_us_etf_names import translated_etf_name
from .finance_us_labels import HAN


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
QQQ_TRUST = re.compile(r"^Invesco QQQ Trust, Series 1$", re.I)
ENGLISH_IN_PARENS = re.compile(r"[（(]([A-Za-z][^（）()]*)[）)]$")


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


def metadata(symbol, entry, *, bundled=None, roster=None, local_preview=False):
    if not is_us_security(entry):
        return {}
    original = entry["name"]
    # Match the locally reviewed row only within the same market identity.
    # A qualified equity key can have a look-alike commodity in the old registry.
    code = entry.get("displaySymbol", symbol)
    roster_row = (roster or {}).get(code)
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
    # A ticker can change hands even on the same venue. Do not search or
    # display the old issuer's Chinese alias or English brand on the new row.
    extra = {}
    if matching_snapshot and same_market(entry, bundled):
        if labels.recycled_ticker(code, full, localized):
            chinese = ""
            extra["name"] = full
        elif not chinese:
            brand = short_name(localized, entry["group"] == "ETF")
            if len(brand) < len(short):
                short = brand
    if not chinese:
        label, origin = labels.lookup(code, entry, full, local_preview=local_preview)
        if label:
            chinese = label.chinese
            extra.update(chineseNameType=label.kind, chineseNameSource=origin, chineseNameSourceUrl=label.source)
        elif full and entry["group"] == "ETF":
            chinese = translated_etf_name(full)
            if chinese:
                extra.update(chineseNameType="译名", chineseNameSource="据英文全称生成")
    # Empty displayName means ticker alone. English stays searchable in all cases.
    return {"fullName": full, "shortName": short, "chineseName": chinese, "displayName": chinese, **extra}
