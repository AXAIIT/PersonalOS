"""Reviewed public Binance HK Stocks parameters matched to exact HKEX counters."""

import json
import re
from datetime import UTC, date, datetime, timedelta


BINANCE_SOURCE = "https://www.binance.com/en/trade-parameters?biz=hkstocks"
HKEX_SOURCE = "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx"
HKEX_SUPPLEMENT = ("https://www.hkex.com.hk/-/media/HKEX-Market/Services/Trading/Securities/"
                   "Securities-Lists/ISINs-assigned-by-Other-Numbering-Agencies/isino.xls")
SCOPE = "binance_hk_stocks_trade_parameters"
HK_TYPES = {
    ("Equity", "Equity Securities (Main Board)"): ("港股", "stock"),
    ("Equity", "Equity Securities (GEM)"): ("港股", "stock"),
    ("Exchange Traded Products", "Exchange Traded Funds"): ("ETF", "etf"),
    ("Real Estate Investment Trusts", ""): ("REIT", "reit"),
    ("Exchange Traded Products", "Leveraged and Inverse"): ("杠杆与反向 ETP", "leveraged_inverse_etp"),
    ("Equity", "Investment Companies"): ("投资公司", "investment_company"),
    ("Equity", "Depositary Receipts"): ("存托凭证", "depositary_receipt"),
}
HK_ASSET_TYPES = dict(HK_TYPES.values())
CODE = re.compile(r"[0-9]{5}")
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
HASH = re.compile(r"[0-9a-f]{64}")


def canonical_code(raw_code):
    if (isinstance(raw_code, str) and CODE.fullmatch(raw_code)
            and raw_code != "00000"):
        return raw_code[1:] if raw_code.startswith("0") else raw_code
    return None


def _valid_header(payload, now):
    if (not isinstance(payload, dict) or type(payload.get("schema")) is not int or payload["schema"] != 1
            or payload.get("product") != "stocks" or payload.get("scope") != SCOPE
            or payload.get("currentTradabilityVerified") is not False
            or payload.get("venue") != "HKEX" or payload.get("currency") != "HKD"):
        return False
    binance, hkex = payload.get("binance"), payload.get("hkex")
    if not isinstance(binance, dict) or not isinstance(hkex, dict):
        return False
    if binance.get("url") != BINANCE_SOURCE or hkex.get("url") != HKEX_SOURCE:
        return False
    if any(not isinstance(source.get("sha256"), str) or not HASH.fullmatch(source["sha256"])
           for source in (binance, hkex)):
        return False
    try:
        captured = datetime.fromisoformat(binance["capturedAtUtc"])
        effective = date.fromisoformat(hkex["asOfHongKong"])
    except (ValueError, TypeError, KeyError):
        return False
    return captured.utcoffset() == timedelta(0) and captured <= now and effective <= captured.date()


def _valid_supplement(payload):
    supplement = payload.get("hkexSupplement")
    return (isinstance(supplement, dict) and supplement.get("url") == HKEX_SUPPLEMENT
            and isinstance(supplement.get("sha256"), str) and HASH.fullmatch(supplement["sha256"]))


def _match(raw_code, row, *, supplemental_verified=False):
    code = canonical_code(raw_code)
    if not code or not isinstance(row, dict) or row.get("hkexCode") != raw_code:
        return None, "counter_mismatch"
    if row.get("currency") != "HKD" or row.get("hkexCurrency") != "HKD":
        return None, "currency_mismatch"
    if row.get("tradability") not in (None, "BUY", "BUY_SELL"):
        return None, "not_confirmed_buy_supported"
    lots = (row.get("boardLot"), row.get("hkexBoardLot"))
    if any(type(lot) is not int or lot <= 0 for lot in lots) or lots[0] != lots[1]:
        return None, "board_lot_mismatch"
    category, subcategory = row.get("category"), row.get("subcategory")
    kind = HK_TYPES.get((category, subcategory)) if isinstance(category, str) and isinstance(subcategory, str) else None
    if kind is None:
        return None, "outside_direct_security_types"
    isin, name = row.get("isin"), row.get("name")
    # HKEX lists three ordinary shares with an explicitly unavailable ISIN.
    # Supplemental evidence is not a substitute for an exact HKD counter/lot.
    if isin is None:
        if not (supplemental_verified and kind[1] == "stock" and row.get("supplementalOrdinaryShare") is True):
            return None, "missing_isin"
    elif not isinstance(isin, str) or not ISIN.fullmatch(isin):
        return None, "invalid_isin"
    if not isinstance(name, str) or not name.strip():
        return None, "missing_hkex_name"
    return {"name": name, "group": kind[0], "venue": "HKEX", "currency": "HKD",
            "timezone": "Asia/Hong_Kong", "exchangeCode": raw_code}, None


def verified_roster(payload, *, now=None):
    """Accept only reviewed, exact-counter matches from the pinned official sources."""
    now = now or datetime.now(UTC)
    if not _valid_header(payload, now):
        return {}
    rows, review = payload.get("rows"), payload.get("review")
    count = payload["binance"].get("rows")
    if (not isinstance(rows, dict) or not isinstance(review, dict) or rows.keys() & review.keys()
            or type(count) is not int or count != len(rows) + len(review)):
        return {}
    supplemental = _valid_supplement(payload)
    return {canonical_code(raw): entry for raw, row in rows.items()
            if (entry := _match(raw, row, supplemental_verified=supplemental)[0]) is not None}


def load_roster(path):
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            return {}
        return verified_roster(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def overlay_registry(base, roster):
    """Preserve old market identities, aliases and archives; overlay verified HK types."""
    result, admitted = dict(base), {}
    for code, entry in roster.items():
        old = base.get(code, {})
        if old and (any(old.get(key) != entry[key] for key in ("venue", "currency", "timezone"))
                    or (old["group"] != entry["group"] and
                        not (old["group"] == "ETF" and entry["group"] == "杠杆与反向 ETP"))):
            continue
        merged = {**entry, **old, "group": entry["group"]}
        result[code] = admitted[code] = merged
    return result, admitted
