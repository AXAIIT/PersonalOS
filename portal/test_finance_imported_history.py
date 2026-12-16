import os
import sqlite3
from collections import OrderedDict
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from . import finance, finance_alpaca as alpaca, finance_hk_roster, finance_latest as latest
from . import finance_tradfi as tradfi
from .management.commands.import_tradfi_history import Importer, dated


class ImportedHistoryTest(SimpleTestCase):
    us = {"name": "Synthetic Equity", "group": "美股", "venue": "NASDAQ", "currency": "USD",
          "timezone": "America/New_York", "binanceSymbol": "POSX"}
    hk = {"name": "Synthetic HK ETF", "group": "ETF", "venue": "HKEX", "currency": "HKD",
          "timezone": "Asia/Hong_Kong", "exchangeCode": "08881"}

    def setUp(self):
        work = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(DATA_ROOT=Path(work), PROFILE="test", HTTPS_HOST=""))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.owner = self.enterContext(patch.object(finance, "is_owner", return_value=True))
        unknown = {**self.hk, "exchangeCode": "08882", "group": finance_hk_roster.UNCLASSIFIED_GROUP}
        self.hk_roster = {"8881": self.hk, "8882": unknown}
        self.enterContext(patch.object(tradfi, "HK_ROSTER", self.hk_roster))
        self.enterContext(patch.object(tradfi, "US_ROSTER_CODES", frozenset({"POSX"})))
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", {
            **tradfi.BASE_INSTRUMENTS, **self.hk_roster, "POSX": self.us, "POSY": self.us}))
        self.enterContext(patch.dict(os.environ, APCA_API_KEY_ID="fake-key", APCA_API_SECRET_KEY="fake-secret",
                                    TWELVE_DATA_API_KEY="fake-twelve"))
        self.enterContext(patch.object(latest, "_history_cache", OrderedDict()))
        self.enterContext(patch.object(latest, "_retry_at", 0))
        self.enterContext(patch.object(alpaca, "_retry_at", 0))
        self.enterContext(patch.object(alpaca, "_now", return_value=datetime(2026, 12, 17, 16, tzinfo=UTC)))
        self.enterContext(patch.object(latest, "_hong_kong_date", return_value=date(2026, 12, 17)))
        self.network = self.enterContext(patch.object(latest.requests, "get"))
        self.us_series = {"symbol": "POSX", "bars": [
            {"t": "2026-12-15T05:00:00Z", "o": 8, "h": 11, "l": 8, "c": 10, "v": 99},
            {"t": "2026-12-16T05:00:00Z", "o": 10, "h": 12, "l": 10, "c": 11, "v": 100}]}
        self.hk_bar = {"datetime": "2026-12-16", "open": "9", "high": "11", "low": "8", "close": "10", "volume": "99"}
        self.hk_meta = {"symbol": "8881", "mic_code": "XHKG", "currency": "HKD", "type": "ETF", "interval": "1day"}

    @staticmethod
    def response(data=None, code=200):
        return Mock(status_code=code, headers={}, json=Mock(return_value=data))

    def get(self, symbol, *, interval="1d", part="latest", host="127.0.0.1", **meta):
        response = self.client.get(f"/finance/api/v1/market/tradfi/{symbol}/",
                                   {"part": part, "interval": interval}, HTTP_HOST=host, **meta)
        if part == "latest":
            self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertNotIn(b"fake-secret", response.content)
        self.assertNotIn(b"fake-twelve", response.content)
        return response.json()

    def test_us_imported_history_uses_only_completed_sip_and_caches_across_periods(self):
        self.network.return_value = self.response(self.us_series)
        self.assertEqual(self.get("POSX", part="chart")["candles"]["state"], "unavailable")
        self.network.assert_not_called()
        data = self.get("POSX")
        self.assertEqual((data["state"], data["source"], data["feed"], data["session"], data["chart"]),
                         ("ok", "Alpaca", "sip", "eod", "extended"))
        self.assertTrue(data["historyOnly"])
        self.assertIsNone(data["quotedAt"])
        self.assertEqual(data["data"][-1], [dated("2026-12-16"), "10", "12", "10", "11", "100"])
        self.assertEqual(data["chartThrough"], dated("2026-12-16"))
        self.assertEqual(data["ticker"]["price"], "11")
        self.assertEqual(self.get("POSX", interval="1w")["data"], [[dated("2026-12-14"), "8", "12", "8", "11", "199"]])
        self.assertEqual(self.get("POSX", interval="1m")["state"], "unsupported")
        self.network.assert_called_once()
        self.assertEqual(self.network.call_args.args, (alpaca.BASE + "POSX/bars",))
        params = self.network.call_args.kwargs["params"]
        self.assertEqual((params["feed"], params["asof"], params["currency"], params["adjustment"]),
                         ("sip", "-", "USD", "split"))
        self.assertLess(datetime.fromisoformat(params["end"]), datetime(2026, 12, 17, 5, tzinfo=UTC))
        self.assertFalse(tradfi.archive_path().exists())

    def test_guest_browser_gets_completed_us_days_not_hk_or_unlisted_data(self):
        self.owner.return_value = False
        self.network.return_value = self.response(self.us_series)
        meta = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        with patch.object(tradfi, "visible_catalog", return_value={"POSX": self.us, **self.hk_roster}):
            self.assertEqual(self.get("POSX", **meta)["feed"], "sip")
            self.assertEqual(self.get("8881", **meta)["state"], "unsupported")
            self.assertEqual(self.get("POSY", **meta)["state"], "unsupported")
        self.network.assert_called_once()

    def test_only_reviewed_stocks_and_etfs_for_the_loopback_owner(self):
        for options in ({"host": "testserver"}, {"REMOTE_ADDR": "192.0.2.20"},
                        {"HTTP_FORWARDED": "for=192.0.2.20"}, {"HTTP_X_FORWARDED_FOR": "192.0.2.20"},
                        {"HTTP_SEC_FETCH_SITE": "cross-site"}):
            self.assertEqual(self.get("POSX", **options)["state"], "unsupported")
        for settings in ({"PROFILE": "peer-test"}, {"HTTPS_HOST": "example.test"}):
            with self.settings(**settings):
                self.assertEqual(self.get("8881")["state"], "unsupported")
        for symbol in ("8882", "POSY"):
            self.assertEqual(self.get(symbol)["state"], "unsupported")
        self.owner.return_value = False
        self.assertEqual(self.get("POSX")["state"], "unsupported")
        self.network.assert_not_called()

    def test_archive_remains_exact_and_does_not_use_any_provider(self):
        path = tradfi.archive_path()
        with closing(sqlite3.connect(path)) as db, db:
            for table in tradfi.TABLES:
                db.execute(table)
            Importer(path.parent, db).add("POSX", [("2026-12-01", 10, 12, 8, 11, 99)],
                "Nasdaq", "https://www.nasdaq.com/market-activity/stocks/posx/historical", "fixture")
        original = path.read_bytes()
        self.assertEqual(self.get("POSX", part="chart")["candles"]["data"],
                         [[dated("2026-12-01"), "10", "12", "8", "11", "99"]])
        self.assertEqual(self.get("POSX"), {"state": "archive", "historyOnly": True})
        self.assertEqual(path.read_bytes(), original)
        self.network.assert_not_called()

    def test_hk_requires_verified_security_exact_mic_currency_type_and_previous_day(self):
        for change in ({"symbol": "08881"}, {"mic_code": "XNAS"}, {"currency": "CNY"},
                       {"type": "Common Stock"}, {"type": "Exchange-Traded Note"}, {"interval": "1min"}):
            with self.subTest(change=change), patch.object(latest, "_history_cache", OrderedDict()):
                self.network.return_value = self.response({"meta": self.hk_meta | change, "values": [self.hk_bar]})
                self.assertEqual(self.get("8881")["state"], "unavailable")
        self.network.return_value = self.response({"meta": self.hk_meta,
                                                   "values": [self.hk_bar | {"datetime": "2026-12-17"}]})
        with patch.object(latest, "_history_cache", OrderedDict()):
            self.assertEqual(self.get("8881")["state"], "unavailable")
        self.network.reset_mock()
        self.network.return_value = self.response({"meta": self.hk_meta, "values": [self.hk_bar]})
        result = self.get("8881")
        self.assertEqual((result["feed"], result["session"], result["quotedAt"]), ("twelve-data-eod", "eod", None))
        self.assertEqual(result["data"], [[dated("2026-12-16"), "9", "11", "8", "10", "99"]])
        self.network.assert_called_once()
        self.assertEqual(self.network.call_args.args, ("https://api.twelvedata.com/time_series",))
        call = self.network.call_args.kwargs
        self.assertEqual(call["params"], {"symbol": "8881", "mic_code": "XHKG", "interval": "1day", "outputsize": 300,
                                         "order": "desc", "adjust": "splits", "end_date": "2026-12-16"})
        self.assertEqual(call["headers"], {"Authorization": "apikey fake-twelve"})
        self.assertFalse(call["allow_redirects"])

    def test_missing_or_restricted_key_never_falls_back_to_another_price_or_iex(self):
        with patch.dict(os.environ, APCA_API_KEY_ID="", TWELVE_DATA_API_KEY=""), \
                patch.object(latest, "_history_cache", OrderedDict()):
            self.assertEqual(self.get("POSX")["state"], "unconfigured")
            self.assertEqual(self.get("8881")["state"], "unconfigured")
            self.network.assert_not_called()
        self.network.return_value = self.response(code=403)
        self.assertEqual(self.get("POSX"), {"historyOnly": True, "state": "restricted", "source": "Alpaca"})
        self.network.assert_called_once()
        self.assertTrue(self.network.call_args.args[0].endswith("POSX/bars"))
        self.assertEqual(self.get("8881")["state"], "restricted")
