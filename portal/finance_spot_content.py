"""Read-only asset information and public Square content for spot markets."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from threading import Lock
from time import time
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from django.core.cache import cache


BINANCE_WEB = "https://www.binance.com/bapi/"
CMC_WEB = "https://api.coinmarketcap.com/data-api/v3/"
CMC_ZH = "https://coinmarketcap.com/zh/currencies/"
COINGECKO = "https://api.coingecko.com/api/v3/"
CAPITAL_FLOW = BINANCE_WEB + "earn/v1/public/indicator/capital-flow/info"
CAPITAL_FLOW_INTERVALS = {"MINUTE_15": "15m", "HOUR_1": "1h", "HOUR_4": "4h", "DAY_1": "1d"}
_locks = tuple(Lock() for _ in range(32))
_workers = ThreadPoolExecutor(max_workers=6, thread_name_prefix="spot-content")


def _read(url, params):
    response = requests.get(url, params=params, headers={"Accept": "application/json", "lang": "zh-CN"},
                            timeout=(3, 7), allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200 or len(response.content) > 8 * 1024 * 1024:
        raise ValueError("Unexpected public data response")
    if url.startswith(CMC_ZH):
        page = BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
        payload = json.loads(page.select_one("#__NEXT_DATA__").string)
        identity = payload["props"]["pageProps"]["detailRes"]["detail"]["id"]
        for section in page.select(".faq-content-wrapper"):
            heading = section.parent.find_previous_sibling()
            title = heading.get_text(" ", strip=True) if heading else ""
            if title.startswith(("什么是", "什麼是")) or title.rstrip("？?").endswith(("是什么", "是什麼")):
                return {"id": identity, "intro": section.get_text("", strip=True)}
        return {"id": identity, "intro": ""}
    body = response.json(parse_float=Decimal) if url == CAPITAL_FLOW else response.json()
    if url.startswith(BINANCE_WEB) and body.get("success") is not True:
        raise ValueError("Binance public data unavailable")
    if url.startswith(CMC_WEB) and body.get("status", {}).get("error_code") not in (None, 0, "0"):
        raise ValueError("CMC public data unavailable")
    data = body if url.startswith(COINGECKO) else body.get("data")
    if data is None:
        raise ValueError("Missing public data")
    return data


def _cached(key, url, params, ttl):
    key = "finance-spot-content:" + key
    with _locks[hash(key) % len(_locks)]:
        stored = cache.get(key)
        now = time()
        if stored and stored[0] > now:
            return stored[1], stored[2], stored[3]
        try:
            data = _read(url, params)
            captured = datetime.now(UTC).isoformat(timespec="seconds")
            result = (data, captured, False)
            cache.set(key, (now + ttl, *result), 86400)
        except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError, IndexError):
            result = (stored[1], stored[2], True) if stored and stored[1] is not None else (None, None, True)
            cache.set(key, (now + 60, *result), 86400)
        return result


def _number(value):
    try:
        result = Decimal(str(value))
        return format(result, "f") if result.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def capital_flow(symbol, period):
    """Return Binance's order-size buckets for the requested spot market."""
    data, _, stale = _cached(f"capital-flow:{symbol}:{period}", CAPITAL_FLOW,
                             {"symbol": symbol, "period": period}, 30)
    if (not isinstance(data, dict) or data.get("symbol") != symbol or
            data.get("capitalFlowPeriod") != period or type(data.get("updateTimestamp")) is not int
            or data["updateTimestamp"] <= 0):
        return None
    buckets = (
        ("big", "buyTakerBigVolume", "buyMakerBigVolume", "bigVolumeNetInflow"),
        ("medium", "buyTakerMediumVolume", "buyMakerMediumVolume", "mediumVolumeNetInflow"),
        ("small", "buyTakerSmallVolume", "buyMakerSmallVolume", "smallVolumeNetInflow"),
        ("total", "totalBuyTakerFlow", "totalBuyMakerFlow", "totalNetInflow"),
    )
    rows = []
    for size, *fields in buckets:
        buy, sell, net = (_number(data.get(field)) for field in fields)
        if None in (buy, sell, net) or Decimal(buy) < 0 or Decimal(sell) < 0:
            return None
        rows.append({"size": size, "buy": buy, "sell": sell, "net": net})
    return {"period": period, "time": data["updateTimestamp"], "stale": stale, "rows": rows}


def _products():
    return _cached("products", BINANCE_WEB + "asset/v2/public/asset-service/product/get-products",
                   {"includeEtf": "true"}, 300)


def _cmc_markets_page(start):
    return _cached(f"cmc-markets:{start}", CMC_WEB + "exchange/market-pairs/latest",
                   {"slug": "binance", "category": "spot", "start": start, "limit": 500}, 21600)


def _cmc_identity(pair):
    first, _, _ = _cmc_markets_page(1)
    if not isinstance(first, dict) or first.get("slug") != "binance":
        return None
    rows = list(first.get("marketPairs") or [])
    pages = range(501, int(first.get("numMarketPairs") or len(rows)) + 1, 500)
    for page, _, _ in _workers.map(_cmc_markets_page, pages):
        if isinstance(page, dict) and page.get("slug") == "binance":
            rows.extend(page.get("marketPairs") or [])
    base = pair["base"].casefold()
    quote = pair["quote"].casefold()
    candidates = [row for row in rows if row.get("exchangeSlug") == "binance"
                  and row.get("category") == "spot" and str(row.get("baseSymbol", "")).casefold() == base
                  and type(row.get("baseCurrencyId")) is int]
    exact = {row["baseCurrencyId"] for row in candidates if str(row.get("quoteSymbol", "")).casefold() == quote}
    ids = exact or {row["baseCurrencyId"] for row in candidates}
    return next(iter(ids)) if len(ids) == 1 else None


def _intro(text):
    if not isinstance(text, str):
        return ""
    # The provider returns a long Markdown reference article. Display its lead
    # section as plain text and omit unrelated FAQ sections and embedded links.
    lines = text.splitlines()
    paragraphs = []
    for line in lines:
        line = line.strip()
        if line.startswith("#"):
            if paragraphs:
                break
            continue
        if not line:
            continue
        line = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"<[^>]+>", "", line).strip()
        if line:
            paragraphs.append(line)
        if sum(map(len, paragraphs)) >= 700:
            break
    return "\n\n".join(paragraphs)[:1200]


# Chinese summaries aligned with Binance Academy's project introductions.
_BINANCE_INTROS_ZH = {
    1: "比特币（BTC）是一种去中心化的点对点数字货币。中本聪于 2008 年发表白皮书，网络于 2009 年启动。"
       "交易由公开网络共同验证，用户无需经由银行即可转账。按协议，比特币的总发行量上限为 2,100 万枚。",
    1027: "以太坊是一个支持智能合约的开源区块链平台。开发者可以用它运行去中心化应用。"
          "以太币（ETH）是网络的原生资产，可用来支付手续费，也可通过质押参与网络的安全维护。",
    1839: "BNB 于 2017 年发行，最初用于币安交易手续费折扣，后来成为 BNB Chain 生态的原生效用代币。"
          "它可用于支付链上手续费、质押和参与生态应用。BNB 的定期销毁机制会减少供应量。",
    5426: "Solana 是一条面向高吞吐量和低交易费用的公有区块链。它采用权益证明，并通过历史证明为交易排序，"
          "支持并行执行。SOL 是网络的原生代币，可用于支付交易手续费以及质押。",
}


def _chinese_intro(detail):
    original = _intro(detail.get("description"))
    if re.search(r"[\u3400-\u9fff]", original):
        return original
    identity, slug, symbol = detail.get("id"), detail.get("slug"), detail.get("symbol")
    if identity in _BINANCE_INTROS_ZH:
        return _BINANCE_INTROS_ZH[identity]
    if not isinstance(symbol, str) or not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", slug):
        return ""
    localized, _, _ = _cached(f"cmc-intro-zh:{slug}", CMC_ZH + slug + "/", {}, 21600)
    if isinstance(localized, dict) and localized.get("id") == identity:
        intro = _intro(localized.get("intro"))
        if re.search(r"[\u3400-\u9fff]", intro):
            return intro
    params = {"localization": "true", "tickers": "false", "market_data": "false",
              "community_data": "false", "developer_data": "false", "sparkline": "false"}
    data, _, _ = _cached(f"coin-intro-zh:{slug}", COINGECKO + "coins/" + slug, params, 21600)
    if not isinstance(data, dict) or data.get("id") != slug or str(data.get("symbol", "")).casefold() != symbol.casefold():
        return ""
    descriptions = data.get("description") or {}
    intro = _intro(descriptions.get("zh") or descriptions.get("zh-tw"))
    return intro if re.search(r"[\u3400-\u9fff]", intro) else ""


def asset_profile(pair):
    products, product_time, product_stale = _products()
    product = next((row for row in (products if isinstance(products, list) else []) if row.get("s") == pair["symbol"]
                    and row.get("b") == pair["base"] and row.get("q") == pair["quote"]), {})
    profile = {"name": product.get("an") or pair.get("name") or pair["base"], "unit": pair["base"],
               "circulating": _number(product.get("cs")), "time": product_time, "stale": product_stale}
    identity = _cmc_identity(pair)
    if identity is None:
        return profile
    detail, captured, stale = _cached(f"cmc-detail:{identity}", CMC_WEB + "cryptocurrency/detail",
                                      {"id": identity}, 300)
    if not isinstance(detail, dict) or detail.get("id") != identity:
        return profile
    stats = detail.get("statistics") or {}
    profile.update(name=detail.get("name") or profile["name"], unit=detail.get("symbol") or pair["base"],
                   time=detail.get("latestUpdateTime") or captured, stale=stale,
                   introduction=_chinese_intro(detail))
    fields = {"rank": "rank", "marketCap": "marketCap", "fullyDiluted": "fullyDilutedMarketCap",
              "dominance": "marketCapDominance", "volume": "volume24h", "circulating": "circulatingSupply",
              "maxSupply": "maxSupply", "totalSupply": "totalSupply", "high": "highAllTime", "low": "lowAllTime"}
    direct_supply = profile.get("circulating")
    profile.update({key: _number(stats.get(source)) for key, source in fields.items()})
    if profile["circulating"] is None and profile["unit"] == pair["base"]:
        profile["circulating"] = direct_supply
    if profile["marketCap"] and profile["volume"] and Decimal(profile["marketCap"]) > 0:
        profile["volumeRatio"] = _number(Decimal(profile["volume"]) / Decimal(profile["marketCap"]) * 100)
    # Binance's issue date differs from CMC's first market observation for
    # some established assets. Only use the explicitly checked issue dates.
    issue_dates = {1: "2009-01-03", 1027: "2014-07-24", 1839: "2017-07-08"}
    issue_prices = {1027: "0.308", 1839: "0.15"}
    profile.update(highDate=stats.get("highAllTimeTimestamp"), lowDate=stats.get("lowAllTimeTimestamp"),
                   issueDate=issue_dates.get(identity), issuePrice=issue_prices.get(identity),
                   infiniteSupply=detail.get("isInfiniteMaxSupply") is True)
    urls = detail.get("urls") or {}
    for key, provider in (("website", "website"), ("whitepaper", "technical_doc"), ("explorer", "explorer")):
        values = urls.get(provider) or []
        profile[key] = next((value for value in values if isinstance(value, str) and urlsplit(value).scheme == "https"), None)
    return profile


def _asset_mentions(row):
    mentions = set()
    for key in ("tradingPairs", "tradingPairsV2", "userInputTradingPairs"):
        for pair in row.get(key) or []:
            if isinstance(pair, dict):
                for field in ("code", "symbol", "assetCode"):
                    if isinstance(pair.get(field), str):
                        mentions.add(pair[field].strip().casefold())
    for key in ("coinPairList", "hashtagList"):
        for value in row.get(key) or []:
            if isinstance(value, str):
                mentions.add(value.strip().lstrip("#$").casefold())
    return mentions


def _related(row, pair, name=""):
    keys = {pair["base"].casefold(), pair["symbol"].casefold()}
    if _asset_mentions(row) & keys:
        return True
    title = " ".join(str(row.get(key) or "") for key in ("title", "subTitle"))
    tags = {value.casefold() for value in re.findall(r"[#$]([\w]+)", title)}
    if keys & tags:
        return True
    return bool(len(name) >= 4 and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", title, re.I))


def _image_url(value):
    if isinstance(value, dict):
        value = value.get("url")
    if not isinstance(value, str):
        return None
    url = urlsplit(value)
    return value if url.scheme == "https" and url.hostname in {"bin.bnbstatic.com", "public.bnbstatic.com"} else None


def _images(row):
    values = [row.get("coverMeta"), row.get("cover"), *(row.get("images") or []), *(row.get("imageList") or [])]
    return list(dict.fromkeys(url for value in values if (url := _image_url(value))))[:8]


def _post(row, detail=False):
    return {"id": str(row.get("id")), "author": row.get("authorName") or row.get("displayName") or "",
            "verified": bool(row.get("authorIsVerified")), "title": row.get("title") or "",
            "text": (row.get("bodyTextOnly") if detail else row.get("subTitle")) or "",
            "date": row.get("createTime") if detail else row.get("date"),
            "likes": row.get("likeCount"), "comments": row.get("commentCount"), "views": row.get("viewCount"),
            "shares": row.get("shareCount"), "images": _images(row)}


def _square_page(kind, page):
    path = "composite/v4/friendly/pgc/feed/news/list" if kind == "news" else "composite/v3/friendly/pgc/content/article/list"
    params = {"pageIndex": page, "pageSize": 20}
    if kind != "news":
        params["type"] = 1 if kind == "hot" else 2
    return _cached(f"square:{kind}:{page}", BINANCE_WEB + path, params, 180)


def square_posts(pair, kind, batch=0):
    products, _, _ = _products()
    name = next((row.get("an", "") for row in (products if isinstance(products, list) else []) if row.get("b") == pair["base"]), "")
    posts, seen, available, outdated, last_page_exists = [], set(), False, False, False
    start = batch * 6 + 1
    for page, _, stale in _workers.map(lambda index: _square_page(kind, index), range(start, start + 6)):
        if not isinstance(page, dict):
            outdated = True
            continue
        available = True
        outdated |= stale
        last_page_exists = bool(page.get("vos"))
        for row in page.get("vos") or []:
            identifier = str(row.get("id", ""))
            if identifier.isdigit() and identifier not in seen and _related(row, pair, name):
                posts.append(_post(row))
                seen.add(identifier)
    if kind != "hot":
        posts.sort(key=lambda post: post.get("date") or 0, reverse=True)
    return {"posts": posts, "state": "ok" if available else "unavailable", "stale": outdated,
            "nextPage": batch + 1 if last_page_exists and batch < 7 else None}


def square_post(identifier):
    data, _, _ = _cached(f"square-post:{identifier}", BINANCE_WEB +
                         "composite/v3/friendly/pgc/special/content/detail/" + identifier, {}, 600)
    if not isinstance(data, dict) or str(data.get("id")) != identifier:
        return None
    # The caller selects a public article by ID; the upstream supplies its
    # original body and author, so no HTML or credentials are replayed.
    return _post(data, detail=True)
