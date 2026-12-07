"""Signed Binance account queries limited to a local, authenticated administrator."""

from decimal import Decimal, InvalidOperation
from hashlib import sha256
import hmac
from time import time
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from . import finance_credentials
from .finance import catalog, check_enabled, market_snapshots, timestamp


API = "https://api.binance.com"
PERMISSIONS = "/sapi/v1/account/apiRestrictions"
QUERIES = {
    "balances": ("/api/v3/account", "现货余额", ("资产", "可用", "锁定")),
    "open": ("/api/v3/openOrders", "现货挂单", ("交易对", "订单编号", "方向", "价格", "数量", "状态")),
    "orders": ("/api/v3/allOrders", "历史订单", ("交易对", "订单编号", "方向", "价格", "数量", "状态")),
    "trades": ("/api/v3/myTrades", "历史成交", ("交易对", "成交编号", "价格", "数量", "手续费", "时间")),
    "deposits": ("/sapi/v1/capital/deposit/hisrec", "充值记录", ("资产", "数量", "网络", "状态码", "时间")),
    "withdrawals": ("/sapi/v1/capital/withdraw/history", "提现记录", ("资产", "数量", "网络", "状态码", "时间")),
    "margin": ("/sapi/v1/margin/account", "全仓杠杆账户", ("资产", "可用", "借入", "利息", "净资产")),
    "earn-flexible": ("/sapi/v1/simple-earn/flexible/position", "活期理财持仓", ("资产", "总金额", "累计奖励")),
    "earn-locked": ("/sapi/v1/simple-earn/locked/position", "定期理财持仓", ("资产", "持仓数量", "累计奖励")),
    "c2c": ("/sapi/v1/c2c/orderMatch/listUserOrderHistory", "C2C 订单历史",
            ("方向", "资产", "数量", "法币", "总价", "状态", "时间")),
    "convert": ("/sapi/v1/convert/tradeFlow", "兑换历史",
                ("转出资产", "转出数量", "转入资产", "转入数量", "状态", "时间")),
    "transfers": ("/sapi/v1/asset/transfer", "划转历史", ("资产", "数量", "方向", "状态", "时间")),
    "positions-usdm": ("/fapi/v3/positionRisk", "U 本位持仓",
                       ("合约", "方向", "持仓量", "开仓价", "标记价", "未实现盈亏", "强平价")),
    "positions-coinm": ("/dapi/v1/positionRisk", "币本位持仓",
                        ("合约", "方向", "持仓量", "开仓价", "标记价", "未实现盈亏", "强平价")),
}
TRANSFER_TYPES = {
    "MAIN_FUNDING": "现货 → 资金", "FUNDING_MAIN": "资金 → 现货",
    "MAIN_UMFUTURE": "现货 → U 本位", "UMFUTURE_MAIN": "U 本位 → 现货",
    "MAIN_CMFUTURE": "现货 → 币本位", "CMFUTURE_MAIN": "币本位 → 现货",
    "MAIN_MARGIN": "现货 → 全仓杠杆", "MARGIN_MAIN": "全仓杠杆 → 现货",
}
PAGINATED = {"c2c", "transfers", "earn-flexible", "earn-locked"}
REQUIRED_OFF = {"enableWithdrawals", "enableInternalTransfer", "permitsUniversalTransfer", "enableSpotAndMarginTrading"}
READ_FLAGS = {"enableReading", "enableFixReadOnly"}
NON_PERMISSION_FLAGS = {"ipRestrict"}


class AccountError(Exception):
    pass


def signed_get(path, credentials, params=None):
    if path != PERMISSIONS and path not in {config[0] for config in QUERIES.values()}:
        raise AccountError("账户查询未登记")
    key, secret = credentials
    query = urlencode({**(params or {}), "recvWindow": 5000, "timestamp": int(time() * 1000)})
    signature = hmac.new(secret.encode("utf-8"), query.encode("ascii"), sha256).hexdigest()
    host = {"/fapi/v3/positionRisk": "https://fapi.binance.com",
            "/dapi/v1/positionRisk": "https://dapi.binance.com"}.get(path, API)
    try:
        res = requests.get(f"{host}{path}?{query}&signature={signature}", headers={"X-MBX-APIKEY": key},
                           timeout=(2, 4), allow_redirects=False)
        if res.status_code == 451:
            raise AccountError("当前网络无法访问币安账户接口（HTTP 451）")
        if res.status_code in (418, 429):
            raise AccountError("币安账户接口暂时限流")
        if not res.ok:
            raise AccountError("币安拒绝了账户查询，请检查只读密钥、账户权限和时间设置")
        return res.json()
    except (requests.RequestException, ValueError):
        raise AccountError("暂时无法读取币安账户") from None


def verify(credentials):
    permissions = signed_get(PERMISSIONS, credentials)
    if (not isinstance(permissions, dict) or permissions.get("enableReading") is not True
            or any(permissions.get(name) is not False for name in REQUIRED_OFF)
            or any(value is True for name, value in permissions.items()
                   if name not in READ_FLAGS | NON_PERMISSION_FLAGS)):
        raise AccountError("无法确认密钥仅有读取权限")


def access(request):
    check_enabled()
    if (settings.PROFILE != "local" or request.META.get("REMOTE_ADDR") not in {"127.0.0.1", "::1"}
            or request.META.get("HTTP_FORWARDED") or request.META.get("HTTP_X_FORWARDED_FOR")):
        raise Http404
    return request.user.is_active and request.user.is_superuser


def account_rows(view, data):
    if view == "balances":
        return [[row["asset"], row["free"], row["locked"]] for row in data["balances"]
                if Decimal(row["free"]) or Decimal(row["locked"])]
    if view == "margin":
        data = data["userAssets"]
    elif view.startswith("earn-") or view == "transfers":
        data = data["rows"]
    elif view == "c2c":
        data = data["data"]
    elif view == "convert":
        data = data["list"]
    elif view.startswith("positions-"):
        names = ("symbol", "positionSide", "positionAmt", "entryPrice", "markPrice", "unRealizedProfit", "liquidationPrice")
        return [[row.get(name, "") for name in names] for row in data if Decimal(row["positionAmt"])]
    fields = {
        "open": ("symbol", "orderId", "side", "price", "origQty", "status"),
        "orders": ("symbol", "orderId", "side", "price", "origQty", "status"),
        "trades": ("symbol", "id", "price", "qty", "commission", "time"),
        "deposits": ("coin", "amount", "network", "status", "insertTime"),
        "withdrawals": ("coin", "amount", "network", "status", "applyTime"),
        "margin": ("asset", "free", "borrowed", "interest", "netAsset"),
        "earn-flexible": ("asset", "totalAmount", "cumulativeTotalRewards"),
        "earn-locked": ("asset", "amount", "cumulativeRewards"),
        "c2c": ("tradeType", "asset", "amount", "fiat", "totalPrice", "orderStatus", "createTime"),
        "convert": ("fromAsset", "fromAmount", "toAsset", "toAmount", "orderStatus", "createTime"),
        "transfers": ("asset", "amount", "type", "status", "timestamp"),
    }
    return [[row.get(name, "") for name in fields[view]] for row in data]


def usdt_estimate(rows):
    snapshot = market_snapshots()
    if not snapshot["data"]:
        return None
    total = Decimal(0)
    missing = 0
    for asset, free, locked in rows:
        value = snapshot["data"].get(asset + "USDT", {}).get("price")
        if asset == "USDT":
            value = "1"
        if value is None:
            missing += 1
        else:
            total += (Decimal(free) + Decimal(locked)) * Decimal(value)
    return {"amount": str(total.quantize(Decimal("0.01"))), "missing": missing, "priceTime": snapshot["time"],
            "stale": bool(snapshot.get("stale"))}


@never_cache
@require_safe
def account(request):
    if not access(request):
        return redirect("/admin/login/?next=/finance/account/")
    return render(request, "portal/finance_account.html", {
        "active": "finance", "views": QUERIES, "transfer_types": TRANSFER_TYPES,
    })


@never_cache
@require_safe
def account_api(request, view):
    if not access(request):
        return JsonResponse({"error": "请使用本机管理员登录"}, status=403)
    if view not in QUERIES:
        raise Http404
    path, _, columns = QUERIES[view]
    params = {}
    try:
        page = int(request.GET.get("page", "1"))
        if not 1 <= page <= 200:
            raise ValueError
    except ValueError:
        return JsonResponse({"error": "页码超出范围"}, status=400)
    if view in {"orders", "trades"}:
        symbol = request.GET.get("symbol", "BTCUSDT")
        pairs = catalog()["data"]
        if pairs is None:
            return JsonResponse({"error": "暂时无法核对交易对"}, status=503)
        if symbol not in pairs:
            return JsonResponse({"error": "未知现货交易对"}, status=400)
        params.update(symbol=symbol, limit=50)
    if view in {"deposits", "withdrawals", "convert", "transfers"}:
        end = int(time() * 1000)
        params.update(startTime=end - 30 * 86400000, endTime=end)
    if view in {"deposits", "withdrawals", "convert"}:
        params["limit"] = 50
    if view.startswith("earn-"):
        params.update(current=page, size=50)
    if view == "c2c":
        params.update(page=page, rows=50)
    if view == "transfers":
        transfer = request.GET.get("type", "MAIN_FUNDING")
        if transfer not in TRANSFER_TYPES:
            return JsonResponse({"error": "请选择受支持的划转方向"}, status=400)
        params.update(type=transfer, current=page, size=50)
    try:
        credentials = finance_credentials.read()
        if credentials is None:
            raise AccountError("尚未配置币安只读密钥")
        verify(credentials)
        data = signed_get(path, credentials, params)
        rows = account_rows(view, data)
    except AccountError as exc:
        return JsonResponse({"error": str(exc)}, status=503)
    except (OSError, ValueError, TypeError, KeyError, InvalidOperation):
        return JsonResponse({"error": "币安凭据或账户响应不可用"}, status=503)
    estimate = None
    if view == "balances":
        try:
            estimate = usdt_estimate(rows)
        except InvalidOperation:
            pass
    return JsonResponse({"columns": columns, "rows": rows, "time": timestamp(), "estimate": estimate,
                         "page": page if view in PAGINATED else None,
                         "more": view in PAGINATED and len(rows) == 50 and page < 200})
