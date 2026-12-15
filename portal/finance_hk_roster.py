"""Local snapshots of the public Binance HK Stocks parameters directory."""

import json
import re
from datetime import UTC, date, datetime, timedelta


BINANCE_SOURCE = "https://www.binance.com/en/trade-parameters?biz=hkstocks"
HKEX_SOURCE = "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx"
HKEX_SUPPLEMENT = ("https://www.hkex.com.hk/-/media/HKEX-Market/Services/Trading/Securities/"
                   "Securities-Lists/ISINs-assigned-by-Other-Numbering-Agencies/isino.xls")
SCOPE = "binance_hk_stocks_trade_parameters"
DIRECTORY_SCOPE = "binance_hk_market_directory"
MARKET_DIRECTORY = "https://www.binance.com/en/markets/tradfi-HK-Stocks"
MARKET_ETFS = "https://www.binance.com/en/markets/tradfi-HK-ETFs"
CLASSIFIED_GROUPS = {"stock": "港股", "etf": "ETF"}
HK_TYPES = {
    ("Equity", "Equity Securities (Main Board)"): ("港股", "stock"),
    ("Equity", "Equity Securities (GEM)"): ("港股", "stock"),
    ("Exchange Traded Products", "Exchange Traded Funds"): ("ETF", "etf"),
    ("Real Estate Investment Trusts", ""): ("REIT", "reit"),
    ("Exchange Traded Products", "Leveraged and Inverse"): ("杠杆与反向 ETP", "leveraged_inverse_etp"),
    ("Equity", "Investment Companies"): ("投资公司", "investment_company"),
    ("Equity", "Depositary Receipts"): ("存托凭证", "depositary_receipt"),
}
UNCLASSIFIED_GROUP = "香港证券"
HK_ASSET_TYPES = {**dict(HK_TYPES.values()), UNCLASSIFIED_GROUP: "hk_security"}
CODE = re.compile(r"[0-9]{5}")
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
HASH = re.compile(r"[0-9a-f]{64}")


def canonical_code(raw_code):
    if (isinstance(raw_code, str) and CODE.fullmatch(raw_code)
            and raw_code != "00000"):
        return raw_code[1:] if raw_code.startswith("0") else raw_code
    return None


def _valid_header(payload, now):
    if (not isinstance(payload, dict) or type(payload.get("schema")) is not int
            or payload["schema"] not in (1, 2, 3) or payload.get("product") != "stocks"
            or payload.get("currentTradabilityVerified") is not False
            or payload.get("venue") != "HKEX" or payload.get("currency") != "HKD"):
        return False
    schema = payload["schema"]
    scope, source = (DIRECTORY_SCOPE, MARKET_DIRECTORY) if schema == 3 else (SCOPE, BINANCE_SOURCE)
    binance = payload.get("binance")
    if (payload.get("scope") != scope or not isinstance(binance, dict) or binance.get("url") != source
            or (schema == 3 and binance.get("etfsUrl") != MARKET_ETFS)
            or not isinstance(binance.get("sha256"), str) or not HASH.fullmatch(binance["sha256"])):
        return False
    try:
        captured = datetime.fromisoformat(binance["capturedAtUtc"])
        if captured.utcoffset() != timedelta(0) or captured > now:
            return False
        if schema in (2, 3):
            return True
        hkex = payload.get("hkex")
        return (isinstance(hkex, dict) and hkex.get("url") == HKEX_SOURCE
                and isinstance(hkex.get("sha256"), str) and HASH.fullmatch(hkex["sha256"])
                and date.fromisoformat(hkex["asOfHongKong"]) <= captured.date())
    except (ValueError, TypeError, KeyError):
        return False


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


def _binance_only_roster(rows, count, *, classified=False, counts=None):
    """Read all published counters using only classification explicitly present on Binance."""
    if not isinstance(rows, dict) or type(count) is not int or count <= 0 or len(rows) != count:
        return {}
    if classified and (not isinstance(counts, dict) or set(counts) != set(CLASSIFIED_GROUPS)
                       or any(type(n) is not int or n < 0 for n in counts.values())
                       or sum(counts.values()) != count):
        return {}
    observed = dict.fromkeys(CLASSIFIED_GROUPS, 0)
    result = {}
    for raw, row in rows.items():
        code = canonical_code(raw)
        if (not code or code in result or not isinstance(row, dict)
                or row.get("code", raw) != raw or row.get("currency") != "HKD"):
            return {}
        name = row.get("name")
        if not isinstance(name, str) or not name.strip() or not name.isprintable():
            return {}
        kind = row.get("type") if classified else None
        if classified:
            if not isinstance(kind, str) or kind not in CLASSIFIED_GROUPS:
                return {}
            observed[kind] += 1
        result[code] = {"name": name.strip(), "group": CLASSIFIED_GROUPS.get(kind, UNCLASSIFIED_GROUP),
                        "venue": "HKEX", "currency": "HKD", "timezone": "Asia/Hong_Kong", "exchangeCode": raw}
        if classified:
            result[code]["_classifiedSnapshot"] = True
    return result if not classified or observed == counts else {}


def verified_roster(payload, *, now=None):
    """Read either legacy HKEX-checked entries or the exact Binance-only directory."""
    now = now or datetime.now(UTC)
    if not _valid_header(payload, now):
        return {}
    rows, review = payload.get("rows"), payload.get("review")
    count = payload["binance"].get("rows")
    if payload["schema"] in (2, 3):
        # Direct Binance formats never silently carry over old cross-match exclusions.
        return (_binance_only_roster(rows, count, classified=payload["schema"] == 3,
                                     counts=payload["binance"].get("counts"))
                if review in (None, {}) else {})
    if (not isinstance(rows, dict) or not isinstance(review, dict) or rows.keys() & review.keys()
            or type(count) is not int or count != len(rows) + len(review)):
        return {}
    supplemental = _valid_supplement(payload)
    return {canonical_code(raw): entry for raw, row in rows.items()
            if (entry := _match(raw, row, supplemental_verified=supplemental)[0]) is not None}


def _unique_json_keys(pairs):
    decoded = {}
    for key, value in pairs:
        if key in decoded:
            raise ValueError("Duplicate key in HK snapshot")
        decoded[key] = value
    return decoded


def load_roster(path):
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            return {}
        return verified_roster(json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_json_keys))
    except (OSError, ValueError):
        return {}


def overlay_registry(base, roster):
    """Preserve identities and archives; only known entries can supply HK asset types."""
    result, admitted = dict(base), {}
    for code, entry in roster.items():
        old = base.get(code, {})
        if old and any(old.get(key) != entry[key] for key in ("venue", "currency", "timezone")):
            continue
        group = entry["group"]
        binance_only = group == UNCLASSIFIED_GROUP
        classified_snapshot = entry.get("_classifiedSnapshot", False)
        if binance_only and not classified_snapshot:
            group = old.get("group", group)
        elif not binance_only and old and old["group"] != group and (old["group"], group) != ("ETF", "杠杆与反向 ETP"):
            continue
        merged = {**entry, **old, "group": group, "exchangeCode": entry["exchangeCode"]}
        merged.pop("_classifiedSnapshot", None)
        if classified_snapshot or binance_only:
            merged["name"] = entry["name"]
        result[code] = admitted[code] = merged
    return result, admitted
