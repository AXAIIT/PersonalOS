import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase

from . import finance, finance_latest, finance_tradfi
from .management.commands.import_tradfi_history import Importer, dated


class LatestQuotesTest(SimpleTestCase):
    def setUp(self):
        work = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(DATA_ROOT=Path(work)))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.owner = self.enterContext(patch.object(finance, "is_owner", return_value=True))
        self.enterContext(patch.dict(finance_latest.finance_daily.PILOT_FEEDS, clear=True))
        self.enterContext(patch.dict(os.environ, TWELVE_DATA_API_KEY="unit-test-only"))
        self.enterContext(patch.object(finance_latest, "_cache", {}))
        self.enterContext(patch.object(finance_latest, "_retry_at", 0))
        self.get = self.enterContext(patch.object(finance_latest.requests, "get"))
        self.meta = {"symbol": "AAPL", "mic_code": "XNAS", "currency": "USD", "type": "Common Stock",
                     "interval": "1day"}
        self.day = {"datetime": "2025-12-10", "open": "100", "high": "104", "low": "99", "close": "102",
                    "volume": "400"}
        self.stamp = int(datetime(2025, 12, 10, 15, 30, tzinfo=UTC).timestamp())
        self.enterContext(patch.object(finance_latest, "time", return_value=self.stamp + 90))
        self.quote = {**self.meta, **self.day, "timestamp": 1, "last_quote_at": self.stamp,
                      "is_market_open": True, "percent_change": "2.00"}
        self.series = {"meta": self.meta, "values": [self.day, {**self.day, "datetime": "2025-12-09",
                                                               "close": "100"}]}

    def latest(self, symbol="AAPL", interval="1d"):
        response = self.client.get(f"/finance/api/v1/market/tradfi/{symbol}/",
                                   {"part": "latest", "interval": interval}, HTTP_HOST="127.0.0.1")
        self.assertNotIn(b"unit-test-only", response.content)
        return response.json()

    def archive(self, close):
        with closing(sqlite3.connect(finance_tradfi.archive_path())) as db, db:
            for table in finance_tradfi.TABLES:
                db.execute(table)
            Importer(Path("."), db).add(
                "AAPL", [("2025-12-09", "99", "104", "90", close, 12)],
                "Nasdaq", "https://www.nasdaq.com/market-activity/stocks/aapl/historical", "原股成交")

    @staticmethod
    def response(data):
        return Mock(status_code=200, json=Mock(return_value=data))

    def test_daily_extension_keeps_archive_and_verifies_quote_clock(self):
        self.archive("100")
        self.get.side_effect = [self.response(self.series), self.response(self.quote)]
        result = self.latest()
        self.assertEqual(result["session"], "recent")
        self.assertEqual(result["quotedAt"], self.stamp * 1000)
        self.assertEqual(result["ticker"]["change"], "2.00")
        self.assertEqual(result["data"], [[dated("2025-12-10"), "100", "104", "99", "102", "400"]])
        self.assertEqual(self.latest(interval="1w")["data"],
                         [[dated("2025-12-08"), "99", "104", "90", "102", "412"]])
        self.assertEqual(self.latest(interval="1h")["chart"], "archive")
        self.assertEqual(len(finance_tradfi.bars("AAPL", "1d")), 1)
        self.assertEqual(self.get.call_count, 2)
        for call in self.get.call_args_list:
            self.assertNotIn("unit-test-only", call.args[0])
            self.assertNotIn("apikey", call.kwargs["params"])
            self.assertEqual(call.kwargs["params"]["mic_code"], "XNAS")
            self.assertEqual(call.kwargs["headers"]["Authorization"], "apikey unit-test-only")
            self.assertFalse(call.kwargs["allow_redirects"])

    def test_incompatible_history_or_late_price_is_not_live(self):
        self.archive("95")
        self.quote["last_quote_at"] -= 3600
        self.get.side_effect = [self.response(self.series), self.response(self.quote)]
        result = self.latest()
        self.assertEqual(result["session"], "delayed")
        self.assertEqual(result["chart"], "unmatched")
        self.assertNotIn("data", result)

    def test_asian_market_retains_leading_zero_and_daily_only_label(self):
        self.meta.update(symbol="009150", mic_code="XKRX", currency="KRW")
        self.get.return_value = self.response(self.series)
        result = self.latest("009150")
        self.assertEqual(result["session"], "eod")
        self.assertIsNone(result["quotedAt"])
        self.assertEqual(len(result["data"]), 2)
        self.assertEqual(self.get.call_args.kwargs["params"]["symbol"], "009150")
        self.assertEqual(self.get.call_count, 1)

    def test_archive_only_without_key_or_matching_security(self):
        self.assertEqual(self.latest("CL")["state"], "unsupported")
        with patch.dict(os.environ, TWELVE_DATA_API_KEY=""):
            self.assertEqual(self.latest()["state"], "unconfigured")
        self.assertEqual(self.client.get("/finance/api/v1/market/tradfi/BTCUSDT/?part=latest").status_code, 404)
        self.get.assert_not_called()

    def test_rejects_bad_identity_bad_ohlc_and_network_errors(self):
        for field, value in (("symbol", "TSLA"), ("mic_code", "XNYS"), ("type", "ETF"), ("currency", "EUR")):
            with self.subTest(field=field), patch.object(finance_latest, "_cache", {}):
                self.get.return_value = self.response({**self.series, "meta": {**self.meta, field: value}})
                self.assertEqual(self.latest()["state"], "unavailable")
        self.get.return_value = self.response({**self.series, "values": [{**self.day, "close": "NaN"}]})
        self.assertEqual(self.latest()["state"], "unavailable")
        self.get.side_effect = requests.Timeout()
        self.assertEqual(self.latest("MSFT")["state"], "unavailable")

    def test_limits_apply_across_symbols(self):
        self.get.return_value = Mock(status_code=429, headers={"Retry-After": "120"})
        self.assertEqual(self.latest()["state"], "limited")
        self.assertEqual(self.latest("MSFT")["state"], "limited")
        self.get.assert_called_once()


    def test_iex_quote_and_sip_history_are_independent(self):
        self.archive("100")
        stamp = dated("2025-12-11")
        quote = {"price": "105", "time": stamp, "high": None, "low": None, "value": None, "change": None}
        adapter_result = {"state": "ok", "source": "Alpaca", "feed": "iex", "session": "recent",
                          "quotedAt": stamp + 14 * 3600000, "ticker": quote, "historyFeed": "sip",
                          "rows": [[dated("2025-12-09"), "99", "104", "90", "100", "12"],
                                   [dated("2025-12-10"), "100", "104", "99", "102", "400"]]}
        with patch.object(finance_latest.finance_alpaca, "snapshot", return_value=adapter_result):
            result = self.latest()
            self.assertEqual(result["ticker"], quote)
            self.assertEqual((result["chart"], result["chartThrough"]), ("extended", dated("2025-12-10")))
            self.assertNotEqual(result["data"][-1][0], stamp)
            self.assertEqual(self.latest(interval="1h")["chart"], "archive")
            adapter_result["rows"] = []
            self.assertEqual(self.latest()["ticker"], quote)
            self.assertEqual(self.latest()["chart"], "archive")
            adapter_result["ticker"] = {**quote, "time": dated("2025-12-08")}
            self.assertEqual(self.latest()["state"], "outdated")
        self.get.assert_not_called()

    def test_krx_is_daily_only_and_does_not_reach_public_requests(self):
        stamp = dated("2025-12-10")
        eod = {"state": "ok", "session": "eod", "quotedAt": None,
               "ticker": {"price": "10100", "time": stamp},
               "rows": [[stamp, "10100", "10200", "10000", "10100", "5"]]}
        path = "/finance/api/v1/market/tradfi/009150/?part=latest"
        with patch.dict(os.environ, TWELVE_DATA_API_KEY=""), patch.object(
                finance_latest.finance_krx, "snapshot", return_value=eod) as provider:
            response = self.client.get(path, HTTP_HOST="127.0.0.1")
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertEqual(response.json()["feed"], "krx-eod")
            self.assertEqual(response.json()["data"], eod["rows"])
            self.assertEqual(self.latest("009150", "1w")["chart"], "archive")
            for options in ({"REMOTE_ADDR": "192.0.2.10"}, {"HTTP_X_FORWARDED_FOR": "192.0.2.10"},
                            {"HTTP_FORWARDED": "for=192.0.2.10"}, {"HTTP_SEC_FETCH_SITE": "cross-site"}):
                self.assertEqual(self.client.get(path, HTTP_HOST="127.0.0.1", **options).json()["state"], "unconfigured")
            with self.settings(PROFILE="peer-test"):
                self.assertEqual(self.client.get(path, HTTP_HOST="127.0.0.1").json()["state"], "unconfigured")
            self.owner.return_value = False
            self.assertEqual(self.client.get(path, HTTP_HOST="127.0.0.1").json()["state"], "unconfigured")
            self.assertEqual(provider.call_count, 2)
        self.get.assert_not_called()

    def test_falls_back_to_authorized_twelve_data_on_pilot_failure(self):
        with patch.object(finance_latest.finance_alpaca, "snapshot", return_value={"state": "restricted"}):
            self.get.side_effect = [self.response(self.series), self.response(self.quote)]
            result = self.latest()
        self.assertEqual((result["state"], result["source"]), ("ok", "Twelve Data"))
