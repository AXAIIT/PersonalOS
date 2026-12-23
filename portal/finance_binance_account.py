"""Private, read-only Binance account data, fetched from the official REST API."""
import hashlib
import hmac
from decimal import Decimal, InvalidOperation
from threading import Lock
from time import monotonic, time
from urllib.parse import urlencode

import requests
from django.utils import timezone

from . import finance_credential_store as vault

TARGET = "PersonalOS:Binance"
BASE = "https://api.binance.com"
WALLETS = {
    "Spot": "现货", "Funding": "资金", "Cross Margin": "全仓杠杆",
    "Isolated Margin": "逐仓杠杆", "USDⓈ-M Futures": "U 本位合约",
    "COIN-M Futures": "币本位合约", "Earn": "理财", "Options": "期权",
    "Trading Bots": "交易机器人", "Copy Trading": "跟单交易",
}
_lock = Lock()
_cached = None
_expires = 0.0


def signed_get(path, pair, **params):
    query = urlencode({**params, "timestamp": int(time() * 1000), "recvWindow": 5000})
    signature = hmac.new(pair[1].encode("ascii"), query.encode("ascii"), hashlib.sha256).hexdigest()
    response = requests.get(f"{BASE}{path}?{query}&signature={signature}",
                            headers={"X-MBX-APIKEY": pair[0]}, timeout=(4, 8),
                            allow_redirects=False)
    if response.status_code != 200:
        return None
    return response.json()


def number(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Invalid account amount")
    return amount


def asset_rows(entries, valuations=None):
    valuations = valuations or {}
    rows = []
    for entry in entries:
        amounts = {field: number(entry.get(field, "0")) for field in ("free", "locked", "freeze", "withdrawing")}
        total = sum(amounts.values(), Decimal("0"))
        if total or any(amounts.values()):
            asset = entry["asset"]
            details = valuations.get(asset, {})
            # For this request Binance returns the chosen quoteAsset (USDT) in btcValuation.
            valuation = entry.get("btcValuation", details.get("valuation"))
            rows.append({"asset": asset, "name": entry.get("assetName", details.get("name", "")),
                         **amounts, "total": total,
                         "valuation": number(valuation) if valuation is not None else None})
    return sorted(rows, key=lambda row: row["asset"])


def fetch():
    try:
        pair = vault.load(TARGET)
    except (OSError, ValueError):
        return {"error": "无法读取币安凭据。"}
    if not pair:
        return {"error": "尚未配置币安 API 密钥。"}
    try:
        raw = signed_get("/sapi/v1/asset/wallet/balance", pair, quoteAsset="USDT", needBalanceDetail="true")
        if not isinstance(raw, list):
            return {"error": "币安钱包查询失败，请检查 API 读取权限、IP 白名单及连接状态。"}
        wallets = []
        for index, wallet in enumerate(raw):
            name = wallet["walletName"]
            wallets.append({"id": str(index), "name": WALLETS.get(name, name),
                            "amount": number(wallet["balance"]), "active": wallet.get("activate"),
                            "assets": asset_rows(wallet.get("assetBalances") or []),
                            "detail": "assetBalances" in wallet})
        result = {"wallets": wallets, "total": sum((w["amount"] for w in wallets), Decimal("0")),
                  "updated": timezone.now()}
    except (requests.RequestException, ValueError, KeyError, TypeError, InvalidOperation):
        return {"error": "币安钱包暂时无法连接或返回了无法解析的数据。"}
    try:
        btc_wallets = signed_get("/sapi/v1/asset/wallet/balance", pair, quoteAsset="BTC")
        if isinstance(btc_wallets, list):
            btc_by_name = {item["walletName"]: number(item["balance"]) for item in btc_wallets}
            if all(wallet["walletName"] in btc_by_name for wallet in raw):
                result["total_btc"] = sum((btc_by_name[wallet["walletName"]] for wallet in raw), Decimal("0"))
                for wallet, raw_wallet in zip(wallets, raw):
                    wallet["btc_amount"] = btc_by_name[raw_wallet["walletName"]]
    except (requests.RequestException, ValueError, KeyError, TypeError, InvalidOperation):
        pass
    try:
        account = signed_get("/api/v3/account", pair, omitZeroBalances="true")
        if isinstance(account, dict) and "balances" in account:
            result["account_type"] = account.get("accountType")
            if account.get("uid") is not None:
                result["uid"] = str(account["uid"])
            for wallet, raw_wallet in zip(wallets, raw):
                if raw_wallet["walletName"] == "Spot":
                    # Spot account is authoritative for available and locked balances.
                    valuations = {row["asset"]: row for row in wallet["assets"]}
                    wallet["assets"] = asset_rows(account["balances"], valuations)
                    wallet["detail"] = True
                    break
    except (requests.RequestException, ValueError, KeyError, TypeError, InvalidOperation):
        pass
    try:
        info = signed_get("/sapi/v1/account/info", pair)
        if isinstance(info, dict) and type(info.get("vipLevel")) is int:
            result["vip_level"] = info["vipLevel"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass
    if result["total"] > 0 and all(wallet["amount"] >= 0 for wallet in wallets):
        for wallet in wallets:
            wallet["share"] = wallet["amount"] / result["total"] * 100
    return result


def snapshot():
    global _cached, _expires
    with _lock:
        if monotonic() >= _expires:
            _cached = fetch()
            _expires = monotonic() + 10
        return _cached
