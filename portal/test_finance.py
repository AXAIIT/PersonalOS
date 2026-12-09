import gzip
from collections import OrderedDict
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase

from . import finance


class FinanceTest(SimpleTestCase):
    def setUp(self):
        self.mock_catalog = self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.enterContext(patch.object(finance, "_cache", OrderedDict()))
        self.enterContext(patch.object(finance, "_backoff_until", {}))

    @patch("portal.finance.upstream_get")
    def test_catalog_and_detail_use_only_public_data_and_keep_decimal_precision(self, get):
        exchange = {"symbols": [
            {"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT",
             "status": "TRADING", "isSpotTradingAllowed": True},
            {"symbol": "PAUSEDUSDT", "status": "HALT", "isSpotTradingAllowed": True},
        ]}
        ticker = {"lastPrice": "0.00000010", "priceChangePercent": "-0.01", "quoteVolume": "2.5",
                  "highPrice": "0.00000012", "lowPrice": "0.00000009", "closeTime": 25}
        payloads = {
            "exchangeInfo": exchange, "ticker/24hr": ticker, "klines": [[0, *["0.1"] * 5]],
            "depth": {"lastUpdateId": 23, "bids": [["1", "2"]], "asks": [["3", "4"]]},
            "trades": [{"id": 88, "price": "0.00000010", "qty": "5", "time": 24, "isBuyerMaker": True}],
        }
        get.side_effect = lambda url, **kwargs: Mock(
            status_code=200, json=Mock(return_value=payloads[url.split("/api/v3/")[1].split("?")[0]]))
        response = self.client.get("/finance/api/v1/market/spot/BTCUSDT/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ticker"]["data"]["price"], "0.00000010")
        self.assertEqual(response.json()["depth"]["data"]["sequence"], 23)
        self.assertTrue(response.json()["trades"]["data"][0]["sell"])
        self.assertIn("exchangeInfo?symbol=BTCUSDT&", get.call_args_list[0].args[0])
        for call in get.call_args_list:
            self.assertTrue(call.args[0].startswith(finance.SPOT + "/api/v3/"))
            self.assertFalse(call.kwargs["allow_redirects"])
        self.assertEqual(self.client.get("/finance/api/v1/market/spot/PAUSEDUSDT/").status_code, 404)
        self.assertEqual(self.client.get("/finance/api/v1/market/spot/BTCUSDT/?interval=99m").status_code, 400)
        self.assertEqual(self.client.post("/finance/api/v1/market/spot/BTCUSDT/").status_code, 405)
        self.assertEqual(get.call_count, 6)

    @patch("portal.finance.upstream_get")
    def test_request_backoff_and_last_good_snapshot_survive_failure(self, get):
        get.side_effect = [
            Mock(status_code=200, json=Mock(return_value=[1])),
            Mock(status_code=429, headers={"Retry-After": "120"}),
            requests.exceptions.SSLError("unavailable"),
        ]
        first = finance.snapshot("klines", {"symbol": "BTCUSDT"}, 0, list)
        limited = finance.snapshot("klines", {"symbol": "BTCUSDT"}, 5, list)
        self.assertEqual(limited["time"], first["time"])
        self.assertEqual(limited["data"], first["data"])
        self.assertTrue(limited["stale"])
        self.assertEqual(finance.snapshot("trades", {}, 5, list)["state"], "limited")
        self.assertEqual(finance.snapshot("ticker", {}, 5, list, market="tradfi")["state"], "unavailable")
        self.assertEqual(get.call_count, 3)

    @patch("portal.finance.upstream_get", return_value=Mock(status_code=451))
    def test_restricted_market_and_disabled_module(self, get):
        response = self.client.get("/finance/api/v1/markets/?market=tradfi&catalog=1")
        self.assertEqual(response.json()["catalog"]["state"], "restricted")
        self.assertIsNone(response.json()["ticker"])
        get.assert_called_once()
        self.mock_catalog.return_value = False
        for url in ("/finance/", "/finance/strategy/", "/finance/strategy/dollar-cost-averaging/",
                    "/finance/market/spot/BTCUSDT/",
                    "/finance/api/v1/markets/"):
            self.assertEqual(self.client.get(url).status_code, 404)

    @patch("portal.finance.upstream_get")
    def test_tradfi_exposes_only_active_traditional_assets(self, get):
        gold = {"symbol": "XAUUSDT", "baseAsset": "XAU", "quoteAsset": "USDT",
                "contractType": "TRADIFI_PERPETUAL", "underlyingType": "COMMODITY", "status": "TRADING"}
        payloads = {
            "exchangeInfo": {"symbols": [gold,
                                         {**gold, "symbol": "QQQUSDT", "baseAsset": "QQQ", "underlyingType": "EQUITY"},
                                         {**gold, "symbol": "TSLAUSDT", "baseAsset": "TSLA", "underlyingType": "EQUITY"},
                                         {**gold, "symbol": "BTCUSDT", "contractType": "PERPETUAL"},
                                         {**gold, "symbol": "DELISTED", "status": "SETTLING"}]},
            "ticker/24hr": [{"symbol": "XAUUSDT", "lastPrice": "4000"},
                            {"symbol": "BTCUSDT", "lastPrice": "60000"}],
        }
        get.side_effect = lambda url, **kwargs: Mock(
            status_code=200, json=Mock(return_value=payloads[url.split("/fapi/v1/")[1].split("?")[0]]))
        response = self.client.get("/finance/api/v1/markets/?market=tradfi").json()
        self.assertEqual(response["catalog"]["data"]["XAUUSDT"]["group"], "商品")
        self.assertEqual(response["catalog"]["data"]["XAUUSDT"]["name"], "黄金")
        self.assertEqual(response["catalog"]["data"]["QQQUSDT"]["group"], "ETF")
        self.assertEqual(response["catalog"]["data"]["TSLAUSDT"]["group"], "美股")
        self.assertEqual(list(response["ticker"]["data"]), ["XAUUSDT"])
        self.assertEqual(self.client.get("/finance/api/v1/market/tradfi/BTCUSDT/").status_code, 404)
        self.assertEqual(get.call_count, 2)

    @patch("portal.finance.snapshot")
    @patch("portal.finance.catalog")
    def test_chart_and_activity_fetch_independently(self, catalog, snapshot):
        catalog.return_value = {"state": "ok", "data": {"BTCUSDT": {"symbol": "BTCUSDT"}}}
        snapshot.return_value = {"state": "ok", "data": [], "time": None, "padding": "x" * 200}
        url = "/finance/api/v1/market/spot/BTCUSDT/"
        chart = self.client.get(url, {"part": "chart"}, headers={"accept-encoding": "gzip"})
        self.assertEqual(chart.headers["Content-Encoding"], "gzip")
        self.assertIn(b'"candles"', gzip.decompress(chart.content))
        self.assertEqual({call.args[0] for call in snapshot.call_args_list}, {"ticker/24hr", "klines"})
        snapshot.reset_mock()
        activity = self.client.get(url, {"part": "activity"}).json()
        self.assertEqual(set(activity), {"pair", "interval", "depth", "trades"})
        self.assertEqual({call.args[0] for call in snapshot.call_args_list}, {"depth", "trades"})
        self.assertEqual(self.client.get(url, {"part": "bad"}).status_code, 400)

    def test_retired_finance_routes_are_unavailable(self):
        for path in ("/finance/services/", "/finance/account/", "/finance/api/v1/account/balances/"):
            self.assertEqual(self.client.get(path).status_code, 404)
        for market in ("usdm", "coinm", "options", "alpha"):
            for path in (f"/finance/?market={market}", f"/finance/market/{market}/BTCUSDT/",
                         f"/finance/api/v1/markets/?market={market}", f"/finance/api/v1/market/{market}/BTCUSDT/"):
                self.assertEqual(self.client.get(path).status_code, 404)
