import os
from collections import OrderedDict, deque
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase

from . import finance_alpaca as alpaca, finance_intraday as intraday, finance_tradfi as tradfi


class IntradayBarsTest(SimpleTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, APCA_API_KEY_ID="demo-id", APCA_API_SECRET_KEY="demo-secret"))
        self.enterContext(patch.object(alpaca, "_console_credentials", None))
        self.enterContext(patch.object(alpaca, "_retry_at", 0))
        self.enterContext(patch.object(alpaca, "_request_times", deque(), create=True))
        self.enterContext(patch.object(intraday, "_cache", OrderedDict()))
        self.enterContext(patch.object(intraday, "_requests", deque()))
        self.network = self.enterContext(patch.object(alpaca.requests, "get"))
        self.now = datetime(2026, 12, 16, 15, 48, 20, tzinfo=UTC)
        self.enterContext(patch.object(alpaca, "_now", side_effect=lambda: self.now))
        self.rows = {k: dict(tradfi.BASE_INSTRUMENTS[k]) for k in ("AAPL", "QQQ", "0700", "2800")}
        self.rows["AACI"] = dict(self.rows["AAPL"], name="Armada Acquisition Corp. III", venue="NASDAQ")
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", self.rows))
        self.enterContext(patch.object(tradfi, "visible_catalog", return_value=self.rows))

    @staticmethod
    def bar(t="2026-12-16T15:00:00Z", **other):
        return dict({"t": t, "o": 121, "h": 124, "l": 120, "c": Decimal("123.123456789"), "v": 37}, **other)

    @staticmethod
    def response(bars=None, symbol="AAPL", status=200, **extra):
        return Mock(status_code=status, headers={"Retry-After": "90"},
                    json=Mock(return_value={"symbol": symbol, "bars": bars, **extra}))

    def test_iex_raw_timeframes_opening_stamps_and_cache(self):
        for n, (interval, frame) in enumerate((("1m", "1Min"), ("5m", "5Min"), ("15m", "15Min"),
                                               ("30m", "30Min"), ("1h", "1Hour"))):
            symbol = "QQQ" if n % 2 else "AAPL"
            self.network.return_value = self.response([self.bar(), self.bar("2026-12-16T14:00:00Z")], symbol)
            result = intraday.latest(symbol, interval)
            self.assertEqual(result, intraday.latest(symbol, interval))
            self.assertEqual(self.network.call_count, n + 1)
            self.assertEqual((result["state"], result["feed"], result["intraday"], result["partial"]),
                             ("ok", "iex", True, interval == "1h"))
            self.assertNotIn("ticker", result)
            self.assertNotIn("demo-secret", str(result))
            opened = int(datetime(2026, 12, 16, 15, tzinfo=UTC).timestamp() * 1000)
            self.assertEqual(result["chartThrough"], opened)
            self.assertEqual(result["data"][0][0], opened - 3600000)
            self.assertEqual(result["data"][1], [opened, "121", "124", "120", "123.123456789", "37"])
            call = self.network.call_args
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertEqual(call.args[0], alpaca.BASE + symbol + "/bars")
            params = call.kwargs["params"]
            self.assertEqual((params["timeframe"], params["feed"], params["limit"], params["currency"],
                              params["sort"], params["end"], params["adjustment"]),
                             (frame, "iex", 300, "USD", "desc", self.now.isoformat(), "raw"))

    def test_page_token_is_server_only_and_gaps_are_not_filled(self):
        self.network.side_effect = [
            self.response([self.bar("2026-12-16T15:47:00Z")], next_page_token="cursor"),
            self.response([self.bar("2026-12-16T15:04:00Z")])]
        result = intraday.latest("AAPL", "1m")
        self.assertEqual(len(result["data"]), 2)
        self.assertEqual(result["data"][1][0] - result["data"][0][0], 43 * 60000)
        self.assertFalse(result["partial"])
        self.assertNotIn("cursor", str(result))
        self.assertNotIn("page_token", self.network.call_args_list[0].kwargs["params"])
        self.assertEqual(self.network.call_args_list[1].kwargs["params"]["page_token"], "cursor")

    def test_only_visible_exact_us_stock_or_etf_allowed(self):
        for code, interval in (("AAPL", "1d"), ("AAPL", "1s"), ("0700", "1m"), ("2800", "1h"),
                               ("UNKNOWN", "1m"), ("../", "5m")):
            self.assertEqual(intraday.latest(code, interval)["state"], "unsupported")
        for changed in ({"currency": "EUR"}, {"catalogOnly": True}, {"venue": "KRX"}, {"name": "Other company"}):
            with patch.dict(self.rows["AACI"], changed):
                self.assertEqual(intraday.latest("AACI", "1h")["state"], "unsupported")
        with patch.dict(os.environ, APCA_API_SECRET_KEY=""):
            self.assertEqual(intraday.latest("AAPL", "1m")["state"], "unconfigured")
        self.network.assert_not_called()

    def test_identity_floor_market_timezone_and_dst(self):
        self.now = datetime(2026, 4, 2, 16, tzinfo=UTC)
        self.network.return_value = self.response([self.bar("2026-03-26T14:00:00Z")], symbol="AACI")
        self.assertEqual(intraday.latest("AACI", "1h")["state"], "unavailable")
        self.assertEqual(self.network.call_args.kwargs["params"]["start"], "2026-03-27T00:00:00-04:00")
        self.network.return_value = self.response([self.bar("2026-03-27T09:30:00-04:00")], symbol="AACI")
        result = intraday.latest("AACI", "30m")
        self.assertEqual(result["chartThrough"], int(datetime(2026, 3, 27, 13, 30, tzinfo=UTC).timestamp() * 1000))

    def test_invalid_or_empty_windows_never_become_quotes_or_daily_bars(self):
        bad = [self.response([self.bar(**changed)]) for changed in (
            {"c": 0}, {"v": False}, {"h": 110}, {"v": -1}, {"o": "NaN"}, {"currency": "EUR"},
            {"t": "2026-12-16T15:30:00Z"}, {"t": "2026-12-16T16:00:00Z"}, {"t": "2026-01-16T15:00:00Z"})]
        bad.extend([self.response([self.bar()], "QQQ"), self.response([self.bar()], feed="sip"),
                    self.response([self.bar()], timeframe="1Day"), self.response([]), self.response(None),
                    self.response([self.bar()] * 301), self.response([self.bar(), self.bar()])])
        for response in bad:
            self.network.return_value = response
            with patch.object(intraday, "_cache", OrderedDict()):
                result = intraday.latest("AAPL", "1h")
                self.assertEqual((result["state"], result["data"], result["chartThrough"]), ("unavailable", [], None))

    def test_transport_failure_credentials_rate_limit_and_retry(self):
        self.network.return_value = self.response(status=403)
        self.assertEqual(intraday.latest("AAPL", "1m")["state"], "restricted")
        with patch.dict(os.environ, APCA_API_KEY_ID="changed"):
            self.network.side_effect = requests.Timeout("demo-secret")
            result = intraday.latest("AAPL", "1m")
            self.assertEqual(result["state"], "unavailable")
            self.assertNotIn("demo-secret", str(result))
            self.network.side_effect = None
        with patch.object(intraday, "_requests", deque([intraday.monotonic()] * 30)):
            self.assertEqual(intraday.latest("QQQ", "1m")["state"], "limited")
        self.network.return_value = self.response(status=429)
        self.assertEqual(intraday.latest("AAPL", "15m")["state"], "limited")
        self.assertEqual(intraday.latest("QQQ", "5m")["state"], "limited")
        self.assertEqual(self.network.call_count, 3)

    def test_bound_pages_and_refresh_current_candle_without_fake_trades(self):
        self.network.side_effect = [self.response([self.bar(f"2026-12-16T15:4{i}:00Z")], next_page_token=str(i))
                                    for i in (7, 6, 5, 4)]
        result = intraday.latest("AAPL", "1m")
        self.assertEqual((len(result["data"]), self.network.call_count), (3, 3))
        self.network.side_effect = None
        self.network.return_value = self.response([self.bar("2026-12-16T15:48:00Z")])
        self.now += timedelta(seconds=13)
        with patch.object(intraday, "monotonic", return_value=intraday.monotonic() + 13):
            result = intraday.latest("AAPL", "1m")
        self.assertEqual((result["partial"], self.network.call_count), (True, 4))
