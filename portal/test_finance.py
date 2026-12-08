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

    @patch("portal.finance.requests.get")
    def test_catalog_and_detail_use_only_public_data_and_keep_decimal_precision(self, get):
        exchange = {"symbols": [
            {"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT",
             "status": "TRADING", "isSpotTradingAllowed": True},
            {"symbol": "PAUSEDUSDT", "status": "HALT", "isSpotTradingAllowed": True},
        ]}
        ticker = {"lastPrice": "0.00000010", "priceChangePercent": "-0.01", "quoteVolume": "2.5",
                  "highPrice": "0.00000012", "lowPrice": "0.00000009", "closeTime": 25}
        get.side_effect = [Mock(status_code=200, json=Mock(return_value=value)) for value in
                           (exchange, ticker, [[0, *["0.1"] * 5]],
                            {"lastUpdateId": 23, "bids": [["1", "2"]], "asks": [["3", "4"]]},
                            [{"id": 88, "price": "0.00000010", "qty": "5", "time": 24, "isBuyerMaker": True}])]
        response = self.client.get("/finance/api/v1/market/spot/BTCUSDT/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ticker"]["data"]["price"], "0.00000010")
        self.assertEqual(response.json()["depth"]["data"]["sequence"], 23)
        self.assertTrue(response.json()["trades"]["data"][0]["sell"])
        for call in get.call_args_list:
            self.assertTrue(call.args[0].startswith(finance.SPOT + "/api/v3/"))
            self.assertFalse(call.kwargs["allow_redirects"])
        self.assertEqual(self.client.get("/finance/api/v1/market/spot/PAUSEDUSDT/").status_code, 404)
        self.assertEqual(self.client.get("/finance/api/v1/market/spot/BTCUSDT/?interval=99m").status_code, 400)
        self.assertEqual(self.client.post("/finance/api/v1/market/spot/BTCUSDT/").status_code, 405)
        self.assertEqual(get.call_count, 5)

    @patch("portal.finance.requests.get")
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
        self.assertEqual(finance.snapshot("ticker", {}, 5, list, market="options")["state"], "unavailable")
        self.assertEqual(get.call_count, 3)

    @patch("portal.finance.requests.get", return_value=Mock(status_code=451))
    def test_restricted_market_and_disabled_module(self, get):
        response = self.client.get("/finance/api/v1/markets/?market=usdm")
        self.assertEqual(response.json()["catalog"]["state"], "restricted")
        self.assertIsNone(response.json()["ticker"])
        get.assert_called_once()
        self.mock_catalog.return_value = False
        for url in ("/finance/", "/finance/strategy/", "/finance/strategy/dollar-cost-averaging/",
                    "/finance/market/spot/BTCUSDT/",
                    "/finance/api/v1/markets/"):
            self.assertEqual(self.client.get(url).status_code, 404)

    @patch("portal.finance.requests.get")
    def test_coin_market_ticker_selects_requested_contract(self, get):
        prices = [{"symbol": "ETHUSD_PERP", "lastPrice": "2"}, {"symbol": "BTCUSD_PERP", "lastPrice": "3"}]
        get.side_effect = [Mock(status_code=200, json=Mock(return_value=prices)), *[Mock(status_code=503)] * 5]
        data = finance.detail_snapshot("BTCUSD_PERP", "15m", "coinm")
        self.assertEqual(data["ticker"]["data"]["price"], "3")
        self.assertIsNone(data["ticker"]["data"].get("value"))
        self.assertEqual(data["candles"]["state"], "unavailable")

    @patch("portal.finance.requests.get")
    def test_alpha_preserves_pair_identity_and_separate_aggregation(self, get):
        responses = [
            {"data": {"lastPrice": "1", "closeTime": 6}},
            {"data": [[1, "1", "2", "0.8", "1.8", "5"]]},
            {"data": {"lastUpdateId": 8, "bids": [["1", "2"]], "asks": [["2", "1"]]}},
            {"data": [{"a": 9007199254740993, "p": "0.01", "q": "1", "T": 7, "m": True}]},
        ]
        get.side_effect = [Mock(status_code=200, json=Mock(return_value={"code": "000000", **value}))
                           for value in responses]
        data = finance.detail_snapshot("ALPHA_1134U", "15m", "alpha")
        self.assertEqual(data["trades"]["data"][0]["id"], "9007199254740993")
        self.assertEqual(data["candles"]["data"][0][4], "1.8")
        self.assertIn("/alpha-trade/agg-trades?", get.call_args.args[0])

    def test_retired_finance_routes_are_unavailable(self):
        for path in ("/finance/services/", "/finance/account/", "/finance/api/v1/account/balances/"):
            self.assertEqual(self.client.get(path).status_code, 404)
