"""Read-only Binance roster comparisons. Never use derivative prices or silently import a ticker."""
import csv
from datetime import UTC, datetime
import hashlib
import io
import json
import re


STOCKS_URL = "https://api.binance.com/sapi/v1/equity/market/exchangeInfo"
TOKENIZED_URL = "https://api.binance.com/sapi/v1/equity/market/tokenized-assets"
FUTURES_URL = "https://fapi.binance.com/fapi/v1/exchangeInfo"
NASDAQ_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"
SYMBOL = re.compile(r"[A-Z0-9]{1,12}(?:[.\-][A-Z0-9]{1,6})?", re.ASCII)
EXCHANGES = {"N": "NYSE", "P": "NYSE Arca", "Z": "Cboe BZX", "A": "NYSE American", "V": "IEX"}
# Require an explicit non-test listing classification; a generic non-ETF
# row can be a warrant, unit or preferred share, so it is not automatically a stock.
STOCK_LABEL = re.compile(r"common stock|ordinary shares?|american depositary|depositary shares|class [a-z] common|capital stock", re.I)
NON_STOCK = re.compile(r"warrant|\bunits?\b|rights?|preferred|notes?|debentures?|bonds?|when issued", re.I)
TRADFI_TAGS = {"STOCK", "STOCKS", "EQUITY", "EQUITIES", "ETF", "PREIPO", "PRE_IPO", "COMMODITY", "FOREX", "TRADIFI", "TRADFI"}
LIMIT = 24 * 1024 * 1024


def ticker(value):
    if not isinstance(value, str) or not SYMBOL.fullmatch(value):
        raise ValueError("名单内含无效代码。")
    return value


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def parse_json(raw):
    if len(raw) > LIMIT:
        raise ValueError("名单超过允许的大小。")
    return json.loads(raw)


def company_class(name, etf):
    if etf == "Y":
        return "ETF"
    if etf == "N" and STOCK_LABEL.search(name) and not NON_STOCK.search(name):
        return "美股"
    return None


def listing_directory(nasdaq, other):
    """Exact exchange directory names and CQS aliases, never strip ticker punctuation."""
    by_key = {}
    for raw, listed in ((nasdaq, True), (other, False)):
        if raw is None:
            continue
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter="|")
        required = {"Security Name", "ETF", "Test Issue"} | ({"Symbol", "Market Category"} if listed else {"ACT Symbol", "Exchange", "CQS Symbol"})
        if not required <= set(reader.fieldnames or ()):
            raise ValueError("交易所名单列与官方定义不符。")
        created = None
        for row in reader:
            sym = row["Symbol" if listed else "ACT Symbol"]
            if sym.startswith("File Creation Time:"):
                created = sym
                continue
            if row.get("Test Issue") != "N" or not SYMBOL.fullmatch(sym):
                continue
            venue = ("NASDAQ" if row["Market Category"] in {"Q", "G", "S"} else None) if listed else EXCHANGES.get(row["Exchange"])
            name = row["Security Name"]
            group = company_class(name, row["ETF"])
            if not venue or not group or not name or len(name) > 200:
                continue
            # CQS punctuation (e.g. BRK.B) takes precedence as display ID;
            # both exact documented codes can resolve to the same listing.
            canonical = (row.get("CQS Symbol") or "").strip() or sym
            if not SYMBOL.fullmatch(canonical):
                continue
            item = {"symbol": canonical, "name": name, "group": group, "venue": venue,
                    "currency": "USD", "timezone": "America/New_York"}
            for code in {sym, canonical}:
                by_key.setdefault(code, {})[(venue, canonical)] = item
        if not created:
            raise ValueError("交易所名单缺少文件时间戳；不能作为完整名单核对。")
    return by_key


def stocks_report(raw, instruments, directory):
    data = parse_json(raw)
    if not isinstance(data, dict) or data.get("timezone") != "UTC" or not isinstance(data.get("symbols"), list) or not data["symbols"]:
        raise ValueError("不是有效的币安 Stocks 名单。")
    known_us = {s for s, row in instruments.items() if row["currency"] == "USD" and row["timezone"] == "America/New_York"
                and row["group"] in {"美股", "ETF"}}
    active, unavailable, missing, disagreements, matched, check = set(), set(), [], [], [], []
    for row in data["symbols"]:
        code = ticker(row["symbol"])
        condition = row["tradability"]
        if code in active or code in unavailable or condition not in {"BUY_SELL", "BUY", "SELL", "NONE"}:
            raise ValueError("币安 Stocks 名单含重码或未知状态。")
        if condition not in {"BUY_SELL", "BUY"}:
            unavailable.add(code)
            continue
        active.add(code)
        candidates = list(directory.get(code, {}).values())
        if len(candidates) != 1:
            check.append(code)
            continue
        item = candidates[0]
        canonical = item["symbol"]
        if canonical not in instruments:
            missing.append(item)
            continue
        local = instruments[canonical]
        if any(local.get(key) != item[key] for key in ("group", "venue", "currency", "timezone")):
            disagreements.append({"binanceSymbol": code, "local": local, "official": item})
        else:
            matched.append(canonical)
    by_listed = {(r["venue"], r["symbol"]): r for r in missing}
    return {"source": STOCKS_URL, "sourceSha256": digest(raw), "records": len(data["symbols"]),
            "buyable": len(active), "sellOnlyOrUnavailable": sorted(unavailable),
            "exactLocalTickerCount": len(known_us.intersection(active)),
            "identityMatched": sorted(set(matched)), "missingVerified": sorted(by_listed.values(), key=lambda r: r["symbol"]),
            "identityMismatch": disagreements, "needsIdentityReview": sorted(check),
            "localNotInSnapshot": sorted(known_us - active - unavailable - set(matched) -
                                         {d["official"]["symbol"] for d in disagreements})}


def tokenized_report(raw, instruments):
    rows = parse_json(raw)
    if not isinstance(rows, list) or not rows:
        raise ValueError("不是有效的币安 Stocks 代币化名单。")
    entries = {}
    for row in rows:
        asset, underlying = ticker(row["assetCode"]), ticker(row["underlyingEquitySymbol"])
        if asset in entries or type(row["multiplierValid"]) is not bool:
            raise ValueError("代币化名单含重码或未知状态。")
        entries[asset] = {"token": asset, "underlying": underlying, "convertible": row["multiplierValid"],
                          "underlyingExists": underlying in instruments}
    return {"source": TOKENIZED_URL, "sourceSha256": digest(raw), "records": len(entries),
            "entries": [entries[k] for k in sorted(entries)]}


def futures_report(raw, instruments):
    data = parse_json(raw)
    if not isinstance(data, dict) or not isinstance(data.get("symbols"), list) or not data["symbols"]:
        raise ValueError("不是有效的币安期货名单。")
    aliases = {}
    for code, instrument in instruments.items():
        for alias in instrument.get("legacy", []):
            aliases.setdefault(alias, []).append(code)
    tagged, matched, unresolved, seen = 0, {}, [], set()
    for row in data["symbols"]:
        if row.get("status") != "TRADING" or row.get("contractType") != "PERPETUAL":
            continue
        code = row["symbol"]
        if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9_]{1,40}", code, re.ASCII):
            raise ValueError("期货名单包含无效交易对。")
        if code in seen:
            raise ValueError("期货名单含重码。")
        seen.add(code)
        if row.get("quoteAsset") not in {"USDT", "USD1", "USDC"}:
            continue
        subtypes = row.get("underlyingSubType") or []
        if not isinstance(subtypes, list) or not all(isinstance(v, str) for v in subtypes):
            raise ValueError("期货名单的类型字段无效。")
        tags = {str(row.get("underlyingType", "")).upper()} | {v.upper() for v in subtypes}
        explicit = bool(tags & TRADFI_TAGS)
        tagged += explicit
        mapped = aliases.get(code, ())
        if len(mapped) == 1:
            matched[code] = mapped[0]
        elif explicit or mapped:
            unresolved.append({"contract": code, "reportedTags": sorted(tags - {""}), "possibleLocalMappings": mapped})
    return {"source": FUTURES_URL, "sourceSha256": digest(raw), "explicitlyTagged": tagged,
            "matchedLegacyContracts": matched, "unmappedTaggedOrAmbiguous": sorted(unresolved, key=lambda x: x["contract"]),
            "scope": "仅币安期货合约；仅精确登记的别名和明确标记，未推断未分类合约，不能替代原股或 ETF 名单。"}


def build_report(*, instruments, inputs, now=None):
    now = now or datetime.now(UTC)
    directory = listing_directory(inputs.get("nasdaq"), inputs.get("other"))
    report = {"checkedAt": now.isoformat(), "catalogSize": len(instruments),
              "listingDirectories": {name: {"url": url, "sha256": digest(inputs[name])}
                                     for name, url in (("nasdaq", NASDAQ_URL), ("other", OTHER_URL)) if name in inputs}}
    if "stocks" in inputs:
        report["directUSStocks"] = stocks_report(inputs["stocks"], instruments, directory)
    if "tokenized" in inputs:
        report["tokenized"] = tokenized_report(inputs["tokenized"], instruments)
    if "futures" in inputs:
        report["perpetuals"] = futures_report(inputs["futures"], instruments)
    return report
