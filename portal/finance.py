"""Read-only Binance market snapshots and public finance routes."""

import json
import sqlite3
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock, local
from time import monotonic, time
from urllib.parse import urlencode
from uuid import UUID

import requests
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.gzip import gzip_page
from django.views.decorators.http import require_safe
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from .access import is_owner, owner_required
from .catalog import enabled
from .finance_tradfi_issuer import issuer_profile
from . import finance_alpaca, finance_intraday, finance_latest, finance_live, finance_logo_store, finance_spot_candles, finance_spot_content, finance_tradfi as tradfi
from .finance_history import (DAY, DERIVED, PERIODS, WINDOW_BARS, archived_daily, bucket_start, candle_rows,
                              daily_boundary, display_rows, history_window, load_daily_catalog, save_daily_archive,
                              supported, window_start)
from .finance_strategies import (STRATEGIES, STRATEGY_KEYS, builtin_strategy_records, strategy_articles,
                                 strategy_page, strategy_text)


SPOT = "https://data-api.binance.vision"
BINANCE = "https://www.binance.com/zh-CN"
FAVORITES = ("BTCUSDT", "ETHUSDT", "BNBUSDT")
MARKETS = {
    "spot": ("加密货币（现货）", SPOT, "/api/v3/"),
    "tradfi": ("传统金融", "https://www.binance.com", "/fapi/v1/"),
}
DEFAULT_SYMBOLS = {"spot": FAVORITES[0], "tradfi": ""}
ASSET_LOGOS = json.loads(Path(__file__).with_name("finance_asset_logos.json").read_text(encoding="utf-8"))
CATALOG_LOGOS = json.loads(Path(__file__).with_name("finance_catalog_logos.json").read_text(encoding="utf-8"))
# Verified and legacy logos are kept in separate maps. A legacy image is
# display-only compatibility and never evidence of issuer approval.
TRADFI_OFFICIAL_LOGOS = {
    code: item["file"] for code, item in json.loads(
        Path(__file__).with_name("finance_official_logos.json").read_text(encoding="utf-8")).items()
    if item["kind"] != "commons" and code != "0700"  # The Tencent example is also local-only.
}
TRADFI_GROUPS = {
    "COMMODITY": "商品",
    "EQUITY": "美股",
    "CN_EQUITY": "中国内地股票",
    "HK_EQUITY": "港股",
    "KR_EQUITY": "韩国股票",
    "TW_EQUITY": "台湾股票",
    "FX": "外汇",
}
# Cross-referenced with Nasdaq Trader's ETF flag and Binance's non-US listings.
TRADFI_ETFS = frozenset("""
    AMDL ANDD ANUU ARTY BITO BWET DAMD DRAM EIDO EWJ EWT EWY EWZ EWZS GDX IBIT IGV INTW
    IWM KORU KSTR LYTE MSTU MUU MVLL NVD NVDL QQQ RAM SKDD SKUU SMH SNXX SOXL SOXS SOXX SPY
    SQQQ STXX TBT TMF TQQQ TSLL TZA URNM UVXY XBI XLE ZCSH CSOPSKHYNIX2L CSOPSAMSUNG2L KODEX200
""".split())
TRADFI_REGIONS = {"us": "美股", "hk": "港股"}
TRADFI_SECURITY_TYPES = {"stock": "股票", "etf": "ETF"}
ASSET_NAMES = json.loads(Path(__file__).with_name("finance_names.json").read_text(encoding="utf-8"))
# Binance reused these ticker codes for different instruments.
# ANT's Anthropic predecessor used a different ticker and quoted share count.
HISTORY_START = {
    ("spot", "LUNAUSDT"): datetime(2022, 5, 31, tzinfo=UTC),
    ("spot", "LUNATRY"): datetime(2022, 9, 16, tzinfo=UTC),
    ("tradfi", "MDTUSDT"): datetime(2026, 10, 21, tzinfo=UTC),
    ("tradfi", "NUUSDT"): datetime(2026, 11, 12, tzinfo=UTC),
    ("tradfi", "ANTUSDT"): datetime(2026, 11, 17, tzinfo=UTC),
}
SPOT_CATALOG_PARAMS = {"permissions": "SPOT", "showPermissionSets": "false", "symbolStatus": "TRADING"}

_cache = OrderedDict()
_guard = Lock()
_locks = tuple(Lock() for _ in range(32))
_backoff_until = {}
_market_workers = ThreadPoolExecutor(max_workers=8, thread_name_prefix="binance-public")
_connections = local()


def timestamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


def history_start(market, symbol):
    listed = HISTORY_START.get((market, symbol))
    return int(listed.timestamp() * 1000) if listed else 0


def delay_from(response):
    value = response.headers.get("Retry-After", "")
    try:
        return max(1, int(value))
    except ValueError:
        try:
            return max(1, parsedate_to_datetime(value).timestamp() - time())
        except (ValueError, TypeError, OverflowError):
            return 60


def upstream_get(url, **kwargs):
    if not hasattr(_connections, "session"):
        session = requests.Session()
        retry = Retry(total=1, allowed_methods={"GET"}, status_forcelist=(502, 503, 504),
                      raise_on_status=False, respect_retry_after_header=False)
        session.mount("https://", HTTPAdapter(max_retries=retry))
        _connections.session = session
    return _connections.session.get(url, **kwargs)


def upstream_url(path, params, market):
    _, host, prefix = MARKETS[market]
    url = f"{host}{prefix}{path}"
    if params:
        url += "?" + urlencode(params)
    return url


def snapshot(path, params, ttl, normalize, *, market="spot"):
    url = upstream_url(path, params, market)
    with _locks[hash(url) % len(_locks)]:
        with _guard:
            cached = _cache.get(url)
            if cached and cached[0] > monotonic():
                return cached[1]
            held = monotonic() < _backoff_until.get(market, 0)
        state = "limited" if held else "unavailable"
        if not held:
            try:
                timeout = (4, 12) if market == "spot" and path == "exchangeInfo" and "symbol" not in params else (2, 3)
                response = upstream_get(url, timeout=timeout, allow_redirects=False)
                if response.status_code in (418, 429):
                    state = "limited"
                    with _guard:
                        _backoff_until[market] = max(_backoff_until.get(market, 0), monotonic() + delay_from(response))
                elif response.status_code == 451:
                    state = "restricted"
                elif response.status_code == 400 and path == "exchangeInfo" and "symbol" in params:
                    if response.json().get("code") == -1121:
                        return {"source": "Binance", "time": timestamp(), "state": "ok", "data": {}}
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


def describe_pair(market, pair):
    name = ASSET_NAMES[market].get(pair["base"]) or pair.get("name") or pair["base"]
    quote_name = ASSET_NAMES["spot"].get(pair["quote"], pair["quote"])
    return {**pair, "name": name, "quote_name": quote_name}


def catalog(market="spot", symbol=None):
    def normalize(payload):
        pairs = {}
        for row in payload["symbols"]:
            if row.get("status") != "TRADING":
                continue
            if market == "spot":
                if row.get("isSpotTradingAllowed") is not True:
                    continue
            elif row.get("contractType") != "TRADIFI_PERPETUAL":
                continue
            symbol, base, quote = row["symbol"], row["baseAsset"], row["quoteAsset"]
            pair = {"symbol": symbol, "base": base, "quote": quote}
            if market == "spot" and row.get("filters"):
                filters = {item["filterType"]: item for item in row["filters"]}
                price_filter = filters.get("PRICE_FILTER", {})
                lot_filter = filters.get("LOT_SIZE", {})
                notional = filters.get("NOTIONAL", filters.get("MIN_NOTIONAL", {}))
                pair["rules"] = {
                    "tickSize": price_filter.get("tickSize"), "stepSize": lot_filter.get("stepSize"),
                    "minQty": lot_filter.get("minQty"), "minNotional": notional.get("minNotional"),
                    "orderTypes": row.get("orderTypes", []),
                    "basePrecision": row.get("baseAssetPrecision"), "quotePrecision": row.get("quoteAssetPrecision"),
                }
            if market == "tradfi":
                pair["group"] = "ETF" if base in TRADFI_ETFS else TRADFI_GROUPS.get(row.get("underlyingType"), "其他传统资产")
                if symbol == "ANTUSDT":
                    pair["group"] = "其他传统资产"
            pairs[symbol] = describe_pair(market, pair)
        return pairs
    params = SPOT_CATALOG_PARAMS if market == "spot" else {}
    if symbol is not None:
        params = {"symbol": symbol, "showPermissionSets": "false"}
    result = snapshot("exchangeInfo", params, 600, normalize, market=market)
    if result["data"] is None:
        local_catalog = load_daily_catalog(market)
        if local_catalog:
            data = local_catalog["data"]
            if symbol is not None:
                data = {symbol: data[symbol]} if symbol in data else None
            if data is not None:
                labels = {code: describe_pair(market, pair) for code, pair in data.items()}
                return {**result, "data": labels, "time": local_catalog["time"], "stale": True}
    return result


def decimal_text(value):
    if not isinstance(value, str) or not Decimal(value).is_finite():
        raise ValueError("Invalid Binance decimal")
    return value


def ticker(row, summary=False):
    fields = {"price": "lastPrice", "change": "priceChangePercent", "value": "quoteVolume",
              "high": "highPrice", "low": "lowPrice"}
    if not summary:
        fields["volume"] = "volume"
    result = {**{key: decimal_text(row[source]) for key, source in fields.items() if row.get(source) is not None},
              "time": row.get("closeTime")}
    if not summary and type(row.get("count")) is int:
        result["trades"] = row["count"]
    return result


def depth_payload(row):
    return {"sequence": row.get("lastUpdateId", row.get("T", 0)),
            **{side: [[decimal_text(p), decimal_text(q)] for p, q in row[side]] for side in ("bids", "asks")}}


def market_snapshots(market="spot"):
    def normalize(rows):
        return {row["symbol"]: ticker(row, summary=True) for row in rows}
    return snapshot("ticker/24hr", {}, 5, normalize, market=market)


def daily_open_prices(symbols):
    """Load UTC opens in batches, including genuine zero-volume daily candles."""
    today = int(time() * 1000) // DAY * DAY
    codes = sorted(symbols)

    def normalize(rows):
        return {row["symbol"]: (row["openTime"], decimal_text(row["openPrice"]) if row["count"] > 0 else None)
                for row in rows}

    pending = [_market_workers.submit(snapshot, "ticker/tradingDay", {
        "symbols": json.dumps(codes[start:start + 100], ensure_ascii=False, separators=(",", ":")),
        "timeZone": "0", "symbolStatus": "TRADING",
    }, 180, normalize) for start in range(0, len(codes), 100)]
    opens, empty = {}, []
    for task in pending:
        for code, (opened, price) in (task.result()["data"] or {}).items():
            if opened != today:
                continue
            if price is None:
                empty.append(code)
            elif Decimal(price) > 0:
                opens[code] = (price, None)
    # The trading-day ticker reports zero prices when no trades occurred. The
    # actual daily candle can still carry the previous close with zero volume.
    pending = {code: _market_workers.submit(snapshot, "klines", {
        "symbol": code, "interval": "1d", "limit": 1,
    }, 30, candle_rows) for code in empty}
    for code, task in pending.items():
        rows = task.result()["data"] or []
        if rows and rows[-1][0] == today and Decimal(rows[-1][1]) > 0:
            row = rows[-1]
            opens[code] = (row[1], row[4])
    return today, opens


def spot_market_changes(prices, symbols):
    today, opens = daily_open_prices(symbols)
    result = {}
    for code, row in prices.items():
        if code not in symbols:
            continue
        opening, candle_close = opens.get(code, (None, None))
        price = row.get("price")
        close = candle_close or (price if (row.get("time") or 0) >= today else None)
        change = None
        if opening is not None and close is not None and Decimal(close) > 0:
            change = format((Decimal(close) - Decimal(opening)) / Decimal(opening) * 100, "f")
        result[code] = {**row, "change": change, "dailyOpen": opening, "dailyDate": today, "dailyClose": candle_close}
    return result


def keep_closed_tail(market, symbol, tail, today, floor):
    closed = [row for row in tail if row[0] < today]
    if not closed:
        return
    archive = archived_daily(market, symbol)
    if not archive or closed[-1][0] <= archive["data"][-1][0]:
        return
    rows = {row[0]: row for row in archive["data"] if row[0] >= floor}
    rows.update((row[0], row) for row in closed)
    try:
        save_daily_archive(market, symbol, max(archive["end"], closed[-1][0] + DAY),
                           [rows[opened] for opened in sorted(rows)], timestamp())
    except (sqlite3.Error, ValueError):
        pass


def daily_chart_snapshot(market, symbol, limit):
    local_rows = archived_daily(market, symbol, limit)
    floor = history_start(market, symbol)
    saved = [row for row in local_rows["data"] if row[0] >= floor] if local_rows else []
    if not saved:
        return snapshot("klines", {"symbol": symbol, "interval": "1d", "limit": limit}, 5,
                        lambda rows: [row for row in candle_rows(rows) if row[0] >= floor], market=market)
    start = min(local_rows["end"], saved[-1][0] + DAY)
    today = int(time() * 1000) // DAY * DAY
    tail_days = max(1, (today - start) // DAY + 1)
    query = {"symbol": symbol, "interval": "1d", "limit": min(limit, tail_days)}
    if tail_days <= limit:
        query["startTime"] = start
    tail = snapshot("klines", query, 5, lambda rows: candle_rows(rows, query.get("startTime", 0)), market=market)
    if tail["state"] == "ok":
        if "startTime" in query and tail["data"] and tail["data"][0][0] < today:
            keep_closed_tail(market, symbol, tail["data"], today, floor)
        joined = {row[0]: row for row in saved}
        joined.update((row[0], row) for row in tail["data"])
        return {**tail, "data": [joined[opened] for opened in sorted(joined)[-limit:]], "cache": "local"}
    return {**tail, "data": saved, "time": local_rows["time"], "cache": "local", "stale": True}


SPOT_RETURN_DAYS = (7, 30, 90, 180, 365)


def spot_statistics(symbol):
    """Read exact UTC daily reference closes and recent daily OHLCV."""
    chart = daily_chart_snapshot("spot", symbol, max(SPOT_RETURN_DAYS) + 2)
    today = int(time() * 1000) // DAY * DAY
    rows = {row[0]: row for row in chart["data"] or [] if row[0] <= today}
    references = {days: rows[today - days * DAY][4]
                  for days in SPOT_RETURN_DAYS if today - days * DAY in rows}
    return {"state": chart["state"], "time": chart["time"], "stale": chart.get("stale", False),
            "date": today, "references": references,
            "days": [rows[opened] for opened in sorted(rows) if opened >= today - 29 * DAY]}


def detail_snapshot(symbol, interval, market="spot", part=""):
    query = {"symbol": symbol}
    base_period = DERIVED.get(interval, interval)
    limit = WINDOW_BARS if interval not in (base_period, "line") else 300

    def trades(rows):
        return [{"id": str(row["id"]), "price": decimal_text(row["price"]),
                 "quantity": decimal_text(row["qty"]).removeprefix("-"), "time": row["time"],
                 "sell": row["isBuyerMaker"]}
                for row in rows]

    def premium(data):
        row = data[0] if isinstance(data, list) else data
        return {**{key: decimal_text(row[key]) for key in ("markPrice", "indexPrice", "lastFundingRate")},
                "nextFundingTime": row.get("nextFundingTime")}

    def selected_ticker(row):
        if row.get("symbol", symbol) != symbol:
            raise ValueError("Binance returned a different symbol")
        return ticker(row)

    jobs = {}
    if part != "activity":
        jobs["ticker"] = ("ticker/24hr", query, 5, selected_ticker)
        if base_period != "1d":
            floor = history_start(market, symbol)
            jobs["candles"] = ("klines", {**query, "interval": base_period, "limit": limit}, 5,
                              lambda rows: [row for row in candle_rows(rows) if row[0] >= floor])
    if part != "chart":
        jobs["depth"] = ("depth", {**query, "limit": 20}, 5, depth_payload)
        jobs["trades"] = ("trades", {**query, "limit": 50}, 5, trades)
        if market == "tradfi":
            jobs["extra"] = ("premiumIndex", query, 5, premium)
            jobs["interest"] = ("openInterest", query, 15, lambda row: decimal_text(row["openInterest"]))
    if market == "spot" and part != "activity" and base_period != "1d":
        jobs["daily"] = ("klines", {**query, "interval": "1d", "limit": 1}, 5, candle_rows)
    pending = {name: _market_workers.submit(snapshot, *args, market=market) for name, args in jobs.items()}
    if part != "activity" and base_period == "1d":
        pending["candles"] = _market_workers.submit(daily_chart_snapshot, market, symbol, limit)
    result = {name: task.result() for name, task in pending.items()}
    candles = result.get("candles")
    if market == "spot" and part != "activity":
        daily = candles if base_period == "1d" else result.pop("daily")
        today = int(time() * 1000) // DAY * DAY
        rows = daily.get("data") or []
        result["dailyCandle"] = rows[-1] if rows and rows[-1][0] == today else None
    if candles and candles["data"]:
        rows = candles["data"]
        result["candles"] = {**candles, "data": display_rows(rows, interval, trim_first=len(rows) == limit)}
    return result


def check_enabled():
    if not enabled("finance"):
        raise Http404


def market_context(market, symbol):
    if market not in MARKETS or not valid_symbol(symbol):
        raise Http404
    if market == "spot":
        url = upstream_url("exchangeInfo", SPOT_CATALOG_PARAMS, market)
        with _guard:
            cached = _cache.get(url)
        # A cold look-up for one spot pair does not wait for the full catalog.
        info = cached[1] if cached and cached[0] > monotonic() else catalog(market, symbol)
    else:
        info = catalog(market)
    symbol_row = (info["data"] or {}).get(symbol)
    if info["data"] is not None and symbol_row is None:
        raise Http404
    return symbol_row, info


def valid_symbol(symbol):
    return 1 <= len(symbol) <= 60 and symbol.replace("-", "").replace("_", "").isalnum()


def tradfi_directory_region(row):
    if (row["venue"], row["currency"], row["timezone"]) == ("HKEX", "HKD", "Asia/Hong_Kong"):
        return "hk"
    if row["currency"] == "USD" and row["timezone"] == "America/New_York":
        return "us"
    return None


def tradfi_directory_scope(request):
    region, security = request.GET.get("region"), request.GET.get("type")
    return (region if region in TRADFI_REGIONS else "us",
            security if security in TRADFI_SECURITY_TYPES else "stock")


def tradfi_directory_url(region, security):
    return reverse("finance") + "?" + urlencode({"market": "tradfi", "region": region, "type": security})


def tradfi_legacy_logos():
    result = {}
    for code, filename in ASSET_LOGOS["tradfi"].items():
        historical = tradfi.BASE_INSTRUMENTS.get(code)
        current = tradfi.INSTRUMENTS.get(code)
        # Use the original listing key only. New listings with a qualified key
        # or a changed market/type never borrow a logo via display aliases.
        if historical and current and all(
            historical.get(field) == current.get(field) for field in ("venue", "group", "currency")
        ):
            result[code] = filename
    return result


def tradfi_asset_logos(request):
    images = {code: {"file": filename, "legacy": True} for code, filename in tradfi_legacy_logos().items()}
    for code, logo in CATALOG_LOGOS.items():
        row = tradfi.INSTRUMENTS.get(code)
        if (row and all(row.get(field) == logo[field] for field in ("venue", "group", "currency"))
                and (tradfi.instrument_names(code, row).get("fullName") or row.get("name")) == logo["fullName"]):
            images.setdefault(code, {"file": logo["file"], "issuer": True})
    images.update(TRADFI_OFFICIAL_LOGOS)
    if not local_finance_preview(request):
        return images
    return {**images, **{
        code: {"url": reverse("finance-tradfi-logo", kwargs={"symbol": code}),
               "svg": entry["file"].endswith(".svg"),
               **({"merckNotice": True} if entry == finance_logo_store.MERCK_LOCAL else {}),
               **({"inset": True} if entry == finance_logo_store.FIGMA_LOCAL else {})}
        for code, entry in finance_logo_store.local_manifest(tradfi.INSTRUMENTS).items()
    }}


def tradfi_scope_metadata(request, subset):
    return {
        "symbol": next(iter(subset), ""),
        "logos": {code: logo for code, logo in tradfi_asset_logos(request).items() if code in subset},
        "aliases": {alias: code for alias, code in tradfi.ALIASES.items() if code in subset},
    }


def market_template(request, market, symbol="", *, instrument_page=False):
    original = market == "tradfi"
    intervals = [(code, label, code in tradfi.DAILY_PERIODS if original else supported(market, code),
                  tradfi.actual_period(code) if original else DERIVED.get(code, code))
                 for code, label in PERIODS if not original or code in tradfi.PERIODS]
    logos = tradfi_asset_logos(request) if original else ASSET_LOGOS[market]
    aliases, regions, security_types = {}, (), ()
    region, security = "", ""
    display_symbol = symbol
    instrument_names, identity = {}, {}
    if original:
        visible = tradfi.visible_catalog()
        if instrument_page:
            identity = tradfi.INSTRUMENTS[symbol]
            instrument_names = tradfi.instrument_names(symbol, identity, local_preview=local_finance_preview(request),
                                                       release_preview=_finance_access(request) == "ready")
            display = {symbol: identity}
        else:
            region, security = tradfi_directory_scope(request)
            display = {code: entry for code, entry in visible.items()
                       if tradfi_directory_region(entry) == region and tradfi.asset_type(entry) == security}
            if symbol not in display:
                symbol = next(iter(tradfi.directory_order(display)), "")
            regions = [(label, tradfi_directory_url(code, security), region == code)
                       for code, label in TRADFI_REGIONS.items()]
            security_types = [(label, tradfi_directory_url(region, code), security == code)
                              for code, label in TRADFI_SECURITY_TYPES.items()]
        aliases = {alias: code for alias, code in tradfi.ALIASES.items() if code in display}
        logos = {code: logo for code, logo in logos.items() if code in display}
        display_symbol = display.get(symbol, {}).get("displaySymbol", symbol)
    quote_access = _finance_access(request) if original else ""
    response = render(request, "portal/finance.html", {
        "active": "finance", "finance_page": "market", "market": market, "symbol": symbol,
        "display_symbol": display_symbol,
        "instrument_page": instrument_page, "spot_detail": instrument_page and not original,
        "instrument_names": instrument_names, "instrument_identity": identity,
        "issuer_profile": issuer_profile(symbol, identity) if identity and tradfi.asset_type(identity) == "stock" else None,
        "instrument_kind": TRADFI_SECURITY_TYPES.get(tradfi.asset_type(identity), identity.get("group")) if identity else "",
        "quote_access": quote_access, "alpaca_only": quote_access == "ready" and not is_owner(request.user),
        "asset_logos": logos,
        "intervals": intervals, "default_period": "1d", "default_period_label": "1日",
        "official_market": BINANCE + "/markets/overview" if not original else "",
        "market_title": MARKETS[market][0],
        "market_source": "原市场行情" if original else "币安现货",
        "original_aliases": aliases,
        "markets": [(code, config[0]) for code, config in MARKETS.items()],
        "directory_regions": regions, "directory_types": security_types,
        "directory_region": region, "directory_type": security,
        "directory_official_cn": (
            f"{BINANCE}/markets/tradfi-{'HK' if region == 'hk' else 'US'}-"
            f"{'ETFs' if security == 'etf' else 'Stocks'}" if region else ""
        ),
    })
    if original:
        response["Cache-Control"] = "private, no-store"
    return response


@require_safe
def overview(request):
    check_enabled()
    market = request.GET.get("market", "spot")
    if market not in MARKETS:
        raise Http404
    return market_template(request, market, DEFAULT_SYMBOLS[market])


@require_safe
def market_home(request):
    check_enabled()
    return render(request, "portal/finance_market_home.html", {
        "active": "finance", "finance_page": "market-home",
        "market": "tradfi" if request.GET.get("market") == "tradfi" else "spot",
    })


@require_safe
def detail(request, market, symbol):
    check_enabled()
    if market == "tradfi":
        original = tradfi.resolve(symbol, redirect_legacy=True)
        if original != symbol:
            return redirect("finance-market", market=market, symbol=original)
        return market_template(request, market, original, instrument_page=True)
    # Route validation is cheap. The data endpoint separately checks the Binance catalog.
    if market not in MARKETS or not valid_symbol(symbol):
        raise Http404
    return market_template(request, market, symbol, instrument_page=True)


@never_cache
@require_safe
@owner_required
def my_account(request):
    check_enabled()
    if _finance_access(request) != "ready":
        raise Http404
    if "wallet" in request.GET:
        return redirect(reverse("finance-my-binance") + "?" + urlencode({"wallet": request.GET["wallet"]}))
    return render(request, "portal/finance_my.html", {
        "active": "finance", "finance_page": "my-account",
    })


@never_cache
@require_safe
@owner_required
def binance_account(request):
    check_enabled()
    if _finance_access(request) != "ready":
        raise Http404
    from . import finance_binance_account

    account = finance_binance_account.snapshot()
    wallets = account.get("wallets", [])
    selected = next((wallet for wallet in wallets if wallet["id"] == request.GET.get("wallet")), None)
    rows = []
    stock_logos = tradfi_asset_logos(request)
    logo_root = static("portal/asset-logos/")
    for wallet in ([selected] if selected else wallets):
        for asset in wallet["assets"]:
            code = asset["asset"]
            display, market, symbol = code, "spot", code + "USDT"
            logo = ASSET_LOGOS["spot"].get(code)
            name = asset["name"]
            if code.startswith("EQ_"):
                original = code.removeprefix("EQ_")
                identity = tradfi.INSTRUMENTS.get(original)
                if identity and tradfi.asset_type(identity) in {"stock", "etf"} and tradfi_directory_region(identity) == "us":
                    display, market, symbol = original, "tradfi", original
                    logo = stock_logos.get(original)
                    name = identity.get("name", name)
                else:
                    market = ""
            if code == "USDT" or not valid_symbol(symbol):
                market = ""
            logo = logo if isinstance(logo, dict) else {"file": logo}
            row = {**asset, "wallet": wallet["name"], "display": display, "name": name,
                   "logo_url": logo.get("url") or (logo_root + logo["file"] if logo.get("file") else ""),
                   "market": market, "symbol": symbol}
            rows.append(row)
    rows.sort(key=lambda row: (row["valuation"] is not None, row["valuation"] or Decimal(0)), reverse=True)
    grouped = {}
    for row in rows:
        holding = grouped.get(row["asset"])
        if holding is None:
            grouped[row["asset"]] = dict(row)
        else:
            holding["total"] += row["total"]
            if holding["valuation"] is None or row["valuation"] is None:
                holding["valuation"] = None
            else:
                holding["valuation"] += row["valuation"]
    holdings = sorted(grouped.values(), key=lambda row: (row["valuation"] is not None, row["valuation"] or Decimal(0)), reverse=True)

    return render(request, "portal/finance_my_account.html", {
        "active": "finance", "finance_page": "my-account", "account": account,
        "wallets": wallets, "selected": selected, "asset_rows": rows, "holdings": holdings,
    })


@require_safe
def paper_trading(request):
    check_enabled()
    return render(request, "portal/finance_paper_trading.html", {
        "active": "finance", "finance_page": "paper-trading",
    })


@require_safe
def strategy(request):
    check_enabled()
    records = builtin_strategy_records()
    entries = []
    for slug, entry in STRATEGIES.items():
        record = records.get(STRATEGY_KEYS[slug])
        if record and record.deleted:
            continue
        entries.append({"slug": slug, **entry, **strategy_text(slug, record.live if record else None)})
    entries.extend({"slug": str(record.pk), "title": record.live["title"], "summary": record.live["summary"]}
                   for record in strategy_articles().filter(live__isnull=False).order_by("-live_updated", "id"))
    return render(request, "portal/finance_strategy.html", {
        "active": "finance", "finance_page": "strategy", "strategy_entries": entries,
    })


@require_safe
def strategy_detail(request, slug):
    check_enabled()
    key = STRATEGY_KEYS.get(slug)
    if key:
        record = builtin_strategy_records().get(key)
        if record and record.deleted:
            raise Http404
    else:
        try:
            key = UUID(slug)
        except ValueError as exc:
            raise Http404 from exc
        record = get_object_or_404(strategy_articles(), pk=key, live__isnull=False)
    template, context = strategy_page(key, record.live if record else None)
    if is_owner(request.user):
        context["strategy_edit_url"] = reverse("desk-edit", args=[key])
    return render(request, template, context)


@require_safe
@gzip_page
def markets_api(request):
    check_enabled()
    market = request.GET.get("market", "spot")
    if market not in MARKETS:
        raise Http404
    if "quotes" in request.GET:
        owner = local_finance_preview(request)
        if market != "tradfi" or not (owner or _alpaca_browser(request)):
            raise Http404
        if request.method != "GET" or len(request.GET.getlist("quotes")) != 1:
            raise Http404
        result = finance_live.latest(request.GET["quotes"].split(","), iex_only=not owner)
        response = JsonResponse(result)
        response["Cache-Control"] = "private, no-store"
        return response
    if market == "tradfi":
        result = tradfi.market_data(request.GET.get("catalog") == "1", local_preview=local_finance_preview(request),
                                    release_preview=_finance_access(request) == "ready")
        if request.GET.get("board") == "1":
            fields = ("symbol", "displaySymbol", "base", "name", "chineseName", "shortName", "currency")
            prices = result["ticker"]["data"] if result["ticker"] else {}
            result["catalog"]["data"] = {
                code: {field: row[field] for field in fields if field in row}
                for code, row in result["catalog"]["data"].items() if row["currency"] in {"USD", "HKD"}
            }
            if result["ticker"] is not None:
                result["ticker"]["data"] = {
                    code: {field: row[field] for field in ("price", "sessionOpen", "high", "low", "value", "time")
                           if field in row}
                    for code, row in prices.items() if code in result["catalog"]["data"]
                }
            response = JsonResponse(result)
            response["Cache-Control"] = "private, no-store"
            return response
        if "region" in request.GET or "type" in request.GET:
            region, security = tradfi_directory_scope(request)
            catalog_rows = result["catalog"]["data"]
            subset = {code: row for code, row in catalog_rows.items()
                      if tradfi_directory_region(row) == region and row["assetType"] == security}
            result["catalog"]["data"] = subset
            if result["ticker"] is not None:
                result["ticker"]["data"] = {code: row for code, row in result["ticker"]["data"].items()
                                             if code in subset}
            if request.GET.get("directory") == "1":
                result["directory"] = tradfi_scope_metadata(request, subset)
                response = JsonResponse(result)
                response["Cache-Control"] = "private, no-store"
                return response
        response = JsonResponse(result)
        response["Cache-Control"] = "private, no-store"
        return response
    prices_request = None if request.GET.get("catalog") == "1" else _market_workers.submit(market_snapshots, market)
    info = catalog(market)
    prices = prices_request.result() if prices_request else None
    if not info["data"]:
        prices = None
    elif prices and prices["data"] is not None:
        prices = {**prices, "data": spot_market_changes(prices["data"], info["data"])}
    return JsonResponse({"catalog": info, "ticker": prices, "favorites": FAVORITES if market == "spot" else []})


def _finance_access(request):
    """Network boundary for local-only features; this does not imply ownership."""
    if (request.META.get("REMOTE_ADDR") not in {"127.0.0.1", "::1"}
            or any(key in {"HTTP_FORWARDED", "HTTP_X_REAL_IP", "HTTP_VIA", "HTTP_X_FORWARDED"}
                   or key.startswith("HTTP_X_FORWARDED_") for key in request.META)
            or request.META.get("HTTP_SEC_FETCH_SITE", "none") not in {"same-origin", "none"}):
        return "direct"
    host = request.get_host().lower()
    if not (host == "[::1]" or host.startswith("[::1]:") or host.partition(":")[0] in {"127.0.0.1", "localhost"}):
        return "direct"
    if not finance_logo_store.local_profile():
        return "profile"
    if "HTTP_ORIGIN" in request.META and request.META["HTTP_ORIGIN"] != f"{request.scheme}://{host}":
        return "direct"
    return "ready"


def local_finance_preview(request):
    # Local files and non-Alpaca sources retain their separate owner gate.
    return _finance_access(request) == "ready" and is_owner(request.user)


def _alpaca_browser(request):
    # Only the local board can initiate anonymous requests. Reject navigations,
    # embedded resources and cross-port/cross-origin browser requests. A custom
    # header also protects browsers without Fetch Metadata via CORS preflight.
    return (request.method == "GET" and _finance_access(request) == "ready"
            and request.META.get("HTTP_SEC_FETCH_SITE", "same-origin") == "same-origin"
            and request.META.get("HTTP_X_REQUESTED_WITH") == "XMLHttpRequest")


@require_safe
def tradfi_logo(request, symbol):
    if not local_finance_preview(request):
        raise Http404
    result = finance_logo_store.image_data(symbol, tradfi.INSTRUMENTS)
    if result is None:
        raise Http404
    content, content_type = result
    response = HttpResponse(content, content_type=content_type)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return response


@require_safe
@gzip_page
def detail_api(request, market, symbol):
    check_enabled()
    if market == "tradfi":
        interval = request.GET.get("interval", "1d")
        part = request.GET.get("part", "")
        if interval not in tradfi.PERIODS or part not in {"", "chart", "latest", "statistics"}:
            return JsonResponse({"error": "原市场暂未提供该行情类型或周期"}, status=400)
        code = tradfi.resolve(symbol)
        owner = local_finance_preview(request)
        board = _alpaca_browser(request)
        if part == "statistics":
            result = tradfi.statistics_data(code, local_preview=owner)
        elif part == "latest":
            if request.method != "GET":
                raise Http404
            if board and interval in tradfi.INTRADAY_PERIODS and finance_intraday.eligible(code):
                result = finance_intraday.latest(code, interval)
            else:
                result = finance_latest.latest_data(code, interval, local_preview=owner,
                                                    alpaca_only=board and not owner)
        else:
            result = tradfi.chart_data(code, interval, local_preview=owner,
                                       release_preview=_finance_access(request) == "ready")
            if board and finance_intraday.eligible(code) and finance_alpaca.configured():
                result["pair"]["intradayPeriods"] = sorted(tradfi.INTRADAY_PERIODS)
        response = JsonResponse(result)
        response["Cache-Control"] = "private, no-store"
        return response
    interval = request.GET.get("interval", "1d")
    if not supported(market, interval):
        return JsonResponse({"error": "不支持的 K 线周期"}, status=400)
    part = request.GET.get("part", "")
    if part not in {"", "chart", "activity", "statistics", "info", "square", "square-post", "flow", "latest"}:
        return JsonResponse({"error": "不支持的行情分组"}, status=400)
    if request.GET.get("closed") == "1":
        if part != "chart" or DERIVED.get(interval, interval) != "1d" or not valid_symbol(symbol):
            return JsonResponse({"error": "不支持的本地日线查询"}, status=400)
        local_catalog = load_daily_catalog(market)
        pair = (local_catalog["data"] if local_catalog else {}).get(symbol)
        limit = 300 if interval == "1d" else WINDOW_BARS
        saved = archived_daily(market, symbol, limit) if pair else None
        if not saved:
            return JsonResponse({"error": "该品种尚无本地日线"}, status=404)
        floor = history_start(market, symbol)
        rows = [row for row in saved["data"] if row[0] >= floor]
        if not rows:
            return JsonResponse({"error": "该品种尚无本地日线"}, status=404)
        return JsonResponse({"pair": describe_pair(market, pair), "interval": interval, "candles": {
            "state": "ok", "time": saved["time"], "cache": "local",
            "data": display_rows(rows, interval, trim_first=len(rows) == limit),
        }})
    pair, info = market_context(market, symbol)
    if pair is None:
        error = {"restricted": "数据源限制当前网络访问", "limited": "数据源暂时限流"}
        return JsonResponse({"catalog": info, "error": error.get(info["state"], "暂时无法核对交易对")}, status=503)
    if part == "latest":
        def selected_ticker(row):
            if row.get("symbol") != symbol:
                raise ValueError("Binance returned a different symbol")
            return ticker(row)
        return JsonResponse({"pair": pair, "ticker": snapshot("ticker/24hr", {"symbol": symbol}, 5, selected_ticker)})
    if part == "statistics":
        return JsonResponse({"pair": pair, "statistics": spot_statistics(symbol)})
    if part == "info":
        return JsonResponse({"pair": pair, "profile": finance_spot_content.asset_profile(pair)})
    if part in {"square", "square-post"}:
        if part == "square-post" and "post" not in request.GET:
            return JsonResponse({"error": "无效帖子编号"}, status=400)
        return square_api(request)
    if part == "flow":
        period = request.GET.get("period", "DAY_1")
        if period not in finance_spot_content.CAPITAL_FLOW_INTERVALS:
            return JsonResponse({"error": "不支持的资金流向周期"}, status=400)

        def normalize(rows):
            result = []
            for row in rows:
                opened, volume, bought = row[0], Decimal(decimal_text(row[5])), Decimal(decimal_text(row[9]))
                if not 0 <= bought <= volume:
                    raise ValueError("Inconsistent taker volume")
                result.append({"time": opened, "buy": format(bought, "f"),
                               "sell": format(volume - bought, "f"), "net": format(bought * 2 - volume, "f")})
            return result
        flow = snapshot("klines", {"symbol": symbol, "interval": finance_spot_content.CAPITAL_FLOW_INTERVALS[period], "limit": 7}, 15, normalize, market="spot")
        return JsonResponse({"flow": flow, "capitalFlow": finance_spot_content.capital_flow(symbol, period)})
    result = detail_snapshot(symbol, interval, market, part)
    return JsonResponse({"pair": pair, "interval": interval, **result})


@require_safe
@gzip_page
def square_api(request):
    check_enabled()
    if request.GET.get("market") == "tradfi":
        from .finance_tradfi_news import market_news
        category = request.GET.get("kind", "latest")
        if category not in {"latest", "us", "hk"}:
            return JsonResponse({"error": "不支持的资讯分类"}, status=400)
        page = request.GET.get("page", "0")
        if page not in {str(value) for value in range(48)}:
            return JsonResponse({"error": "无效资讯页码"}, status=400)
        return JsonResponse(market_news(category, int(page)))
    if "post" in request.GET:
        identifier = request.GET["post"]
        if not identifier.isascii() or not identifier.isdigit() or len(identifier) > 20:
            return JsonResponse({"error": "无效帖子编号"}, status=400)
        post = finance_spot_content.square_post(identifier)
        if post is None:
            return JsonResponse({"error": "帖子暂不可读取"}, status=503)
        return JsonResponse({"post": post})
    kind = request.GET.get("kind", "latest")
    if kind not in {"latest", "hot", "news"}:
        return JsonResponse({"error": "不支持的广场分类"}, status=400)
    page = request.GET.get("page", "0")
    if page not in {str(value) for value in range(48)}:
        return JsonResponse({"error": "无效帖子页码"}, status=400)
    return JsonResponse(finance_spot_content.square_posts(kind, int(page)))


@require_safe
@gzip_page
def history_api(request, market, symbol):
    check_enabled()
    if market not in MARKETS or (market != "tradfi" and not valid_symbol(symbol)):
        raise Http404
    interval = request.GET.get("interval", "1d")
    allowed = interval in tradfi.PERIODS if market == "tradfi" else supported(market, interval)
    if not allowed:
        return JsonResponse({"error": "该市场无此周期的可靠数据"}, status=400)
    raw = request.GET.get("before", "")
    if not raw.isascii() or not raw.isdigit() or len(raw) > 13 or not 0 < int(raw) <= int(time() * 1000):
        return JsonResponse({"error": "历史游标无效"}, status=400)
    before = int(raw)
    if market == "tradfi":
        series = request.GET.get("series")
        result = tradfi.history_data(tradfi.resolve(symbol), interval, before,
                                     local_preview=local_finance_preview(request), history_series=series)
        if result is not None:
            response = JsonResponse(result)
        elif series:
            response = JsonResponse({"state": "archive-changed", "error": "本地档案已切换，请刷新看盘"}, status=409)
        else:
            response = JsonResponse({"state": "unavailable", "error": "该周期暂无本地原市场历史"}, status=404)
        response["Cache-Control"] = "private, no-store"
        return response
    base = DERIVED.get(interval, interval)
    query = {"symbol": symbol, "interval": base}
    floor = history_start(market, symbol)
    archived = daily_boundary(market, symbol) if base == "1d" else None
    if archived:
        earliest = max(archived[0], floor)
        first = {"source": "Binance", "time": archived[-1], "state": "ok", "cache": "local"}
    else:
        pair, info = market_context(market, symbol)
        if pair is None:
            return JsonResponse({"error": "暂时无法核对交易对", "state": info["state"]}, status=503)
        first = snapshot("klines", {**query, "startTime": floor, "limit": 1}, 3600, candle_rows, market=market)
        if first["state"] != "ok":
            local_bounds = finance_spot_candles.bounds(symbol, base) if market == "spot" else None
            if not local_bounds:
                return JsonResponse(first, status=503)
            earliest = max(local_bounds[0], floor)
        else:
            earliest = first["data"][0][0] if first["data"] else None
    derived = interval not in (base, "line")
    earliest_bucket = bucket_start(earliest, interval) if earliest is not None and derived else earliest
    if earliest_bucket is None or before <= earliest_bucket:
        return JsonResponse({**first, "data": [], "earliest": earliest, "nextBefore": None})
    if derived and bucket_start(before, interval) != before:
        return JsonResponse({"error": "历史游标未对齐周期"}, status=400)
    block = window_start(before, base)
    start = max(block, earliest)

    def fetch(start_at, before_at):
        return snapshot("klines", {**query, "startTime": start_at, "endTime": before_at - 1, "limit": 1000},
                        60, lambda rows: candle_rows(rows, start_at, before_at), market=market)

    result = finance_spot_candles.window(symbol, base, start, before) if market == "spot" else None
    if result is None:
        result = history_window(market, symbol, base, start, before, fetch,
                                prefer_local=bool(archived and archived[2] >= before))
    if result["state"] != "ok":
        return JsonResponse(result, status=503)
    return JsonResponse({**result, "data": display_rows(result["data"], interval),
                         "earliest": earliest, "nextBefore": block if start > earliest else None})


@require_safe
def depth_api(request, symbol):
    check_enabled()
    pair, _ = market_context("spot", symbol)
    if pair is None:
        return JsonResponse({"error": "暂时无法核对交易对"}, status=503)
    return JsonResponse(snapshot("depth", {"symbol": symbol, "limit": 1000}, 1, depth_payload))
