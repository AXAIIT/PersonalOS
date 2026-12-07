"""Read-only Binance market snapshots and public finance routes."""

from collections import OrderedDict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from threading import Lock
from time import monotonic, time
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .catalog import enabled


SPOT = "https://data-api.binance.vision"
BINANCE = "https://www.binance.com/zh-CN"
INTERVALS = ("1m", "5m", "15m", "1h", "4h", "1d")
FAVORITES = ("BTCUSDT", "ETHUSDT", "BNBUSDT")
MARKETS = {
    "spot": ("现货", SPOT, "/api/v3/"),
    "usdm": ("U 本位合约", "https://fapi.binance.com", "/fapi/v1/"),
    "coinm": ("币本位合约", "https://dapi.binance.com", "/dapi/v1/"),
    "options": ("期权", "https://eapi.binance.com", "/eapi/v1/"),
    "alpha": ("Alpha", "https://www.binance.com", "/bapi/defi/v1/public/alpha-trade/"),
}
PRODUCTS = (
    ("现货", "行情、K 线、盘口与逐笔成交", "站内公开", "/markets/overview"),
    ("U 本位合约", "标记价、资金费率、未平仓量与合约行情", "当前不可达", "/futures/BTCUSDT"),
    ("币本位合约", "永续与交割合约", "当前不可达", "/delivery/btcusd_perpetual"),
    ("期权", "到期日、行权价、报价和波动率", "当前不可达", "/options"),
    ("Alpha", "代币目录、K 线、深度与聚合成交", "站内公开", "/alpha"),
    ("股票与股票期权", "股票行情和产品目录", "原站查看", "/stocks"),
    ("理财与质押", "本机授权后查询活期与定期持仓，其他产品在币安查看", "站内只读", "/earn"),
    ("广场", "帖子和个性化内容", "原站查看", "/square"),
    ("跟单", "跟单榜单和交易员资料", "原站查看", "/copy-trading"),
    ("公告", "上新、下架和服务公告", "原站查看", "/support/announcement"),
    ("个人账户", "现货余额、订单、成交及充提记录，需本机授权", "站内只读", "/my/wallet/account/overview"),
    ("C2C", "本机授权后查询订单历史，挂牌和商家在币安查看", "站内只读", "https://p2p.binance.com/zh-CN"),
    ("兑换与法币", "本机授权后查询兑换历史，买币与法币流水在币安查看", "站内只读", "/convert"),
    ("借贷与杠杆", "本机授权后查询全仓杠杆资产，借贷产品在币安查看", "站内只读", "/loan"),
    ("Web3 钱包", "链上资产、行情与应用", "原站查看", "https://web3.binance.com/zh-CN"),
    ("机构与 VIP", "机构产品和账户服务", "原站查看", "/vip-institutional-services"),
)

_cache = OrderedDict()
_guard = Lock()
_locks = tuple(Lock() for _ in range(32))
_backoff_until = {}


def timestamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


def delay_from(response):
    value = response.headers.get("Retry-After", "")
    try:
        return max(1, int(value))
    except ValueError:
        try:
            return max(1, parsedate_to_datetime(value).timestamp() - time())
        except (ValueError, TypeError, OverflowError):
            return 60


def snapshot(path, params, ttl, normalize, *, market="spot"):
    _, host, prefix = MARKETS[market]
    url = f"{host}{path if path.startswith('/') else prefix + path}"
    if params:
        url += "?" + urlencode(params)
    with _locks[hash(url) % len(_locks)]:
        with _guard:
            cached = _cache.get(url)
            if cached and cached[0] > monotonic():
                return cached[1]
            held = monotonic() < _backoff_until.get(host, 0)
        state = "limited" if held else "unavailable"
        if not held:
            try:
                response = requests.get(url, timeout=(2, 3), allow_redirects=False)
                if response.status_code in (418, 429):
                    state = "limited"
                    with _guard:
                        _backoff_until[host] = max(_backoff_until.get(host, 0), monotonic() + delay_from(response))
                elif response.status_code == 451:
                    state = "restricted"
                elif response.status_code == 200:
                    value = {"source": "Binance", "time": timestamp(), "state": "ok",
                             "data": normalize(response.json())}
                    with _guard:
                        _cache[url] = (monotonic() + ttl, value)
                        _cache.move_to_end(url)
                        if len(_cache) > 512:
                            _cache.popitem(last=False)
                    return value
            except (requests.RequestException, ValueError, TypeError, KeyError, IndexError, AttributeError, InvalidOperation):
                pass
        return {"source": "Binance", "time": cached[1]["time"] if cached else None,
                "state": state, "stale": bool(cached), "data": cached[1]["data"] if cached else None}


def catalog(market="spot"):
    def normalize(payload):
        if market == "alpha":
            payload = alpha_data(payload)
        rows = payload["optionSymbols" if market == "options" else "symbols"]
        return {row["symbol"]: {"symbol": row["symbol"], "base": row.get("baseAsset", row["symbol"]),
                                "quote": row.get("quoteAsset", row.get("settleAsset", "")),
                                **{key: row[key] for key in ("expiryDate", "strikePrice", "side", "contractType")
                                   if key in row}}
                for row in rows if row.get("status", row.get("contractStatus")) == "TRADING"
                and (market != "spot" or row.get("isSpotTradingAllowed"))}
    return snapshot("get-exchange-info" if market == "alpha" else "exchangeInfo", {}, 600, normalize, market=market)


def decimal_text(value):
    if not isinstance(value, str) or not Decimal(value).is_finite():
        raise ValueError("Invalid Binance decimal")
    return value


def alpha_data(payload):
    if payload["code"] != "000000":
        raise ValueError("Binance Alpha request failed")
    return payload["data"]


def alpha_tokens():
    def normalize(payload):
        fields = ("alphaId", "symbol", "name", "chainName", "marketCap", "fdv", "liquidity",
                  "circulatingSupply", "totalSupply", "holders", "listingTime", "contractAddress")
        return {row["alphaId"]: {field: row.get(field) for field in fields}
                for row in alpha_data(payload) if row.get("alphaId")}
    path = "/bapi/defi/v1/public/wallet-direct/buw/wallet/cex/alpha/all/token/list"
    return snapshot(path, {}, 600, normalize, market="alpha")


def ticker(row, market="spot"):
    if isinstance(row, list):
        row = row[0]
    fields = {"price": "lastPrice", "change": "priceChangePercent", "value": "quoteVolume",
              "high": "highPrice", "low": "lowPrice"}
    if market == "options":
        fields.update(value="amount")
    return {**{key: decimal_text(row[source]) for key, source in fields.items() if row.get(source) is not None},
            "time": row.get("closeTime")}


def depth_payload(row):
    return {"sequence": row.get("lastUpdateId", row.get("T", 0)),
            **{side: [[decimal_text(p), decimal_text(q)] for p, q in row[side]] for side in ("bids", "asks")}}


def market_snapshots(market="spot"):
    def normalize(rows):
        return {row["symbol"]: ticker(row, market) for row in rows}
    return snapshot("ticker" if market == "options" else "ticker/24hr", {}, 5, normalize, market=market)


def detail_snapshot(symbol, interval, market="spot"):
    query = {"symbol": symbol}

    def candles(rows):
        return [[row[0], *(decimal_text(value) for value in row[1:6])] for row in rows]

    def trades(rows):
        return [{"id": str(row["id"]), "price": decimal_text(row["price"]),
                 "quantity": decimal_text(row["qty"]).removeprefix("-"), "time": row["time"],
                 "sell": row["side"] == -1 if market == "options" else row["isBuyerMaker"]}
                for row in rows]

    def premium(data):
        row = data[0] if isinstance(data, list) else data
        return {**{key: decimal_text(row[key]) for key in ("markPrice", "indexPrice", "lastFundingRate")},
                "nextFundingTime": row.get("nextFundingTime")}

    def option_marks(rows):
        return {name: decimal_text(rows[0][name]) for name in
                ("markPrice", "markIV", "bidIV", "askIV", "delta", "gamma", "theta", "vega")
                if rows[0].get(name) is not None}

    def selected_ticker(rows):
        row = next((item for item in rows if item.get("symbol") == symbol), None) if isinstance(rows, list) else rows
        if row is None or row.get("symbol", symbol) != symbol:
            raise ValueError("Binance returned a different symbol")
        return ticker(row, market)

    if market == "alpha":
        def alpha_trades(payload):
            return [{"id": str(row["a"]), "price": decimal_text(row["p"]), "quantity": decimal_text(row["q"]),
                     "time": row["T"], "sell": row["m"]} for row in alpha_data(payload)]
        return {
            "ticker": snapshot("ticker", query, 5, lambda row: ticker(alpha_data(row)), market=market),
            "candles": snapshot("klines", {**query, "interval": interval, "limit": 300}, 5,
                                lambda rows: candles(alpha_data(rows)), market=market),
            "depth": snapshot("fullDepth", {**query, "limit": 20}, 5,
                              lambda row: depth_payload(alpha_data(row)), market=market),
            "trades": snapshot("agg-trades", {**query, "limit": 50}, 5, alpha_trades, market=market),
        }
    result = {
        "ticker": snapshot("ticker" if market == "options" else "ticker/24hr", query, 5, selected_ticker, market=market),
        "candles": snapshot("klines", {**query, "interval": interval, "limit": 300}, 5, candles, market=market),
        "depth": snapshot("depth", {**query, "limit": 20}, 5, depth_payload, market=market),
        "trades": snapshot("trades", {**query, "limit": 50}, 5, trades, market=market),
    }
    if market in {"usdm", "coinm"}:
        result["extra"] = snapshot("premiumIndex", query, 5, premium, market=market)
        result["interest"] = snapshot("openInterest", query, 15, lambda row: decimal_text(row["openInterest"]), market=market)
    if market == "options":
        result["extra"] = snapshot("mark", query, 10, option_marks, market=market)
    return result


def check_enabled():
    if not enabled("finance"):
        raise Http404


def market_context(market, symbol):
    if market not in MARKETS or not valid_symbol(symbol):
        raise Http404
    info = catalog(market)
    symbol_row = (info["data"] or {}).get(symbol)
    if info["data"] is not None and symbol_row is None:
        raise Http404
    return symbol_row, info


def valid_symbol(symbol):
    return 1 <= len(symbol) <= 60 and symbol.replace("-", "").replace("_", "").isalnum()


def template_context(page, market="spot"):
    return {"active": "finance", "finance_page": page, "finance_local": settings.PROFILE == "local",
            "market": market, "market_title": MARKETS[market][0],
            "markets": [(code, config[0]) for code, config in MARKETS.items()]}


@require_safe
def overview(request):
    check_enabled()
    market = request.GET.get("market", "spot")
    if market not in MARKETS:
        raise Http404
    return render(request, "portal/finance.html", template_context("overview", market))


@require_safe
def detail(request, market, symbol):
    check_enabled()
    # Route validation is cheap. The data endpoint separately checks the Binance catalog.
    if market not in MARKETS or not valid_symbol(symbol):
        raise Http404
    return render(request, "portal/finance.html", {
        **template_context("detail", market), "symbol": symbol, "intervals": INTERVALS,
    })


@require_safe
def services(request):
    check_enabled()
    return render(request, "portal/finance.html", {
        **template_context("services"),
        "products": [(title, scope, status, path if path.startswith("https://") else BINANCE + path)
                     for title, scope, status, path in PRODUCTS],
    })


@require_safe
def markets_api(request):
    check_enabled()
    market = request.GET.get("market", "spot")
    if market not in MARKETS:
        raise Http404
    info = catalog(market)
    if market == "alpha" and info["data"] and request.GET.get("catalog") != "1":
        tokens = alpha_tokens()["data"] or {}
        info = {**info, "data": {symbol: {**pair, "label": tokens.get(pair["base"], {}).get("symbol"),
                                         "name": tokens.get(pair["base"], {}).get("name")}
                                for symbol, pair in info["data"].items()}}
    prices = market_snapshots(market) if info["data"] and market != "alpha" and request.GET.get("catalog") != "1" else None
    return JsonResponse({"catalog": info, "ticker": prices, "favorites": FAVORITES if market == "spot" else []})


@require_safe
def detail_api(request, market, symbol):
    check_enabled()
    interval = request.GET.get("interval", "15m")
    if interval not in INTERVALS:
        return JsonResponse({"error": "不支持的 K 线周期"}, status=400)
    pair, info = market_context(market, symbol)
    if pair is None:
        error = {"restricted": "数据源限制当前网络访问", "limited": "数据源暂时限流"}
        return JsonResponse({"catalog": info, "error": error.get(info["state"], "暂时无法核对交易对")}, status=503)
    result = detail_snapshot(symbol, interval, market)
    if market == "alpha":
        tokens = alpha_tokens()
        result["token"] = {**tokens, "data": (tokens["data"] or {}).get(pair["base"])}
    return JsonResponse({"pair": pair, "interval": interval, **result})


@require_safe
def depth_api(request, symbol):
    check_enabled()
    pair, _ = market_context("spot", symbol)
    if pair is None:
        return JsonResponse({"error": "暂时无法核对交易对"}, status=503)
    return JsonResponse(snapshot("depth", {"symbol": symbol, "limit": 1000}, 1, depth_payload))
