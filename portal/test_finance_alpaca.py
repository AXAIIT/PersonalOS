import json
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase

from . import finance_alpaca as alpaca
from . import finance_latest, finance_tradfi as tradfi


class AlpacaBasicTest(SimpleTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 15, 16, tzinfo=UTC)
        self.env = {"APCA_API_KEY_ID": "test-key", "APCA_API_SECRET_KEY": "test-secret"}
        self.enterContext(patch.dict(os.environ, self.env))
        self.enterContext(patch.object(alpaca, "_now", side_effect=lambda: self.now))
        self.enterContext(patch.object(alpaca, "_cache", {}))
        self.enterContext(patch.object(alpaca, "_retry_at", 0))
        self.get = self.enterContext(patch.object(alpaca.requests, "get"))
        self.trade = {"symbol": "AAPL", "trade": {
            "x": "V", "p": Decimal("172.123456789"), "s": 100, "t": "2026-12-15T15:59:59.123456789Z"}}
        self.bars = {"symbol": "AAPL", "bars": [
            {"t": "2026-12-11T05:00:00Z", "o": 167, "h": 170, "l": 166, "c": 169, "v": 500},
            {"t": "2026-12-14T05:00:00Z", "o": 169, "h": 171, "l": 167, "c": 170, "v": 1200},
        ], "next_page_token": None}

    @staticmethod
    def response(data=None, status=200, **headers):
        return Mock(status_code=status, headers=headers, json=Mock(return_value=data))

    def read(self, symbol="AAPL", **kwargs):
        return alpaca.snapshot(symbol, tradfi.INSTRUMENTS[symbol], **kwargs)

    def test_requires_exact_us_stock_and_both_credentials(self):
        for symbol in ("009150", "CL"):
            self.assertEqual(self.read(symbol)["state"], "unsupported")
        for name in self.env:
            with patch.dict(os.environ, {name: ""}):
                self.assertEqual(self.read()["state"], "unconfigured")
        self.get.assert_not_called()

    def test_amex_uses_original_us_data_and_never_the_admission_service(self):
        instrument = tradfi.INSTRUMENTS["LGL"]
        self.assertEqual(instrument["venue"], "NYSE American")
        self.assertEqual(finance_latest.MICS[instrument["venue"]], "XASE")
        self.get.side_effect = [self.response({**self.trade, "symbol": "LGL"}),
                                self.response({**self.bars, "symbol": "LGL"})]
        with patch.dict(os.environ, TWELVE_DATA_API_KEY="", BINANCE_STOCKS_CATALOG_KEY=""):
            result = finance_latest.provider_snapshot("LGL", instrument, local_preview=True)
        self.assertEqual((result["source"], result["feed"], result["historyFeed"]), ("Alpaca", "iex", "sip"))
        self.assertEqual([c.args[0] for c in self.get.call_args_list],
                         [alpaca.BASE + "LGL/trades/latest", alpaca.BASE + "LGL/bars"])
        self.assertEqual(self.get.call_args_list[1].kwargs["params"]["timeframe"], "1Day")

    def test_exchange_metadata_or_catalog_key_does_not_enable_market_data(self):
        with patch.dict(os.environ, TWELVE_DATA_API_KEY="", BINANCE_STOCKS_CATALOG_KEY="catalog-only"):
            for symbol in ("0939", "2800"):
                entry = tradfi.INSTRUMENTS[symbol]
                self.assertEqual(entry["venue"], "HKEX")
                self.assertFalse(alpaca.supports(symbol, entry))
                result = finance_latest.provider_snapshot(symbol, entry, local_preview=True)
                self.assertEqual(result["state"], "unconfigured")
                self.assertNotIn("ticker", result)
            us = tradfi.INSTRUMENTS["LGL"]
            self.assertFalse(alpaca.supports("LGL", {**us, "venue": "HKEX"}))
            self.assertEqual(finance_latest.provider_snapshot("LGL", us, local_preview=False)["state"],
                             "unconfigured")
        self.get.assert_not_called()

    def test_iex_exact_trade_and_completed_sip_bars_have_distinct_provenance(self):
        self.get.side_effect = [self.response(self.trade), self.response(self.bars)]
        result = self.read()
        self.assertEqual((result["source"], result["feed"], result["session"]), ("Alpaca", "iex", "recent"))
        self.assertEqual(result["sourceTimestamp"], self.trade["trade"]["t"])
        self.assertEqual(result["quotedAt"], int(datetime(2026, 12, 15, 15, 59, 59, 123000, UTC).timestamp() * 1000))
        self.assertEqual(result["ticker"]["price"], "172.123456789")
        self.assertTrue(all(result["ticker"][field] is None for field in ("high", "low", "change", "value")))
        self.assertEqual(result["historyFeed"], "sip")
        self.assertEqual(result["rows"][-1], [int(datetime(2026, 12, 14, tzinfo=UTC).timestamp() * 1000), "169", "171", "167", "170", "1200"])
        self.assertNotIn("test-secret", json.dumps(result))
        latest, daily = self.get.call_args_list
        self.assertEqual(latest.args, ("https://data.alpaca.markets/v2/stocks/AAPL/trades/latest",))
        self.assertEqual(latest.kwargs["params"]["feed"], "iex")
        self.assertEqual(daily.args, ("https://data.alpaca.markets/v2/stocks/AAPL/bars",))
        self.assertEqual(daily.kwargs["params"]["adjustment"], "split")
        self.assertEqual(daily.kwargs["params"]["asof"], "-")
        self.assertEqual(daily.kwargs["params"]["timeframe"], "1Day")
        end = datetime.fromisoformat(daily.kwargs["params"]["end"])
        self.assertEqual(end, datetime(2026, 12, 15, 4, 59, 59, tzinfo=UTC))
        for call in (latest, daily):
            self.assertEqual(call.kwargs["headers"]["APCA-API-SECRET-KEY"], "test-secret")
            self.assertNotIn("test-secret", str(call.kwargs["params"]))
            self.assertFalse(call.kwargs["allow_redirects"])

    def test_stale_trade_is_not_relabelled_as_current(self):
        self.trade["trade"]["t"] = "2026-12-15T14:29:59Z"
        self.get.side_effect = [self.response(self.trade), self.response(self.bars)]
        result = self.read()
        self.assertEqual((result["feed"], result["session"]), ("iex", "delayed"))
        self.assertEqual(result["ticker"]["price"], "172.123456789")

    def test_more_recent_completed_sip_close_beats_stale_iex(self):
        self.trade["trade"]["t"] = "2026-12-11T17:30:00Z"
        self.get.side_effect = [self.response(self.trade), self.response(self.bars)]
        result = self.read()
        self.assertEqual((result["feed"], result["session"]), ("sip", "eod"))
        self.assertIsNone(result["quotedAt"])
        self.assertNotIn("sourceTimestamp", result)
        self.assertEqual(result["ticker"]["price"], "170")

    def test_quote_is_available_without_sip_entitlement_and_http_cache_is_separate(self):
        self.get.side_effect = [self.response(self.trade), self.response(status=403)]
        result = self.read()
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["historyState"], "restricted")
        self.assertEqual(result["rows"], [])
        self.assertEqual(self.read(include_history=False)["session"], "recent")
        self.now += timedelta(minutes=4)
        self.assertEqual(self.read(include_history=False)["session"], "delayed")
        self.assertEqual(self.get.call_count, 2)

    def test_sip_cutoff_is_delayed_and_completed_even_just_after_local_midnight(self):
        self.now = datetime(2026, 12, 15, 5, 5, tzinfo=UTC)
        self.get.side_effect = [self.response(status=404), self.response({"symbol": "AAPL", "bars": []})]
        self.read()
        end = datetime.fromisoformat(self.get.call_args_list[-1].kwargs["params"]["end"])
        self.assertEqual(end, datetime(2026, 12, 14, 4, 59, 59, tzinfo=UTC))
        self.assertGreater(self.now - end, timedelta(minutes=15))

    def test_bad_trade_or_daily_data_fails_closed_independently(self):
        for corrupt_trade, corrupt_bars in (
            ({**self.trade, "symbol": "TSLA"}, self.bars),
            ({**self.trade, "trade": {**self.trade["trade"], "x": "N"}}, self.bars),
            ({**self.trade, "trade": {**self.trade["trade"], "t": "2026-12-17T15:59:59Z"}}, self.bars),
            ({**self.trade, "trade": {**self.trade["trade"], "p": "NaN"}}, self.bars),
            ({**self.trade, "trade": {**self.trade["trade"], "p": -1}}, self.bars),
            ({**self.trade, "trade": {**self.trade["trade"], "t": "2026-12-15"}}, self.bars),
        ):
            with self.subTest(trade=corrupt_trade), patch.object(alpaca, "_cache", {}):
                self.get.side_effect = [self.response(corrupt_trade), self.response(corrupt_bars)]
                self.assertEqual(self.read()["session"], "eod")
        for changed_bar in ({"t": "2026-12-15T05:00:00Z"}, {"t": "2026-12-14T04:00:00Z"}, {"h": 1}, {"v": -1}):
            with self.subTest(bar=changed_bar), patch.object(alpaca, "_cache", {}):
                bars = {**self.bars, "bars": [self.bars["bars"][0], {**self.bars["bars"][1], **changed_bar}]}
                self.get.side_effect = [self.response(self.trade), self.response(bars)]
                result = self.read()
                self.assertEqual(result["session"], "recent")
                self.assertEqual(result["rows"], [])

    def test_pagination_and_failures(self):
        self.get.side_effect = [
            self.response(self.trade),
            self.response({**self.bars, "bars": self.bars["bars"][:1], "next_page_token": "next"}),
            self.response({**self.bars, "bars": self.bars["bars"][1:]}),
        ]
        self.assertEqual(len(self.read()["rows"]), 2)
        self.assertEqual(self.get.call_args.kwargs["params"]["page_token"], "next")
        self.get.side_effect = requests.Timeout("test-secret")
        self.assertEqual(self.read("BRK.B"), {"state": "unavailable"})
        self.assertIn("/BRK.B/", self.get.call_args.args[0])

    def test_global_backoff_and_no_other_provider_calls(self):
        self.get.return_value = self.response(status=429, **{"Retry-After": "90"})
        self.assertEqual(self.read(), {"state": "limited"})
        self.assertEqual(self.read("TSLA"), {"state": "limited"})
        self.get.assert_called_once()
