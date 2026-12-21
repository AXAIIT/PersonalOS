import os
from collections import OrderedDict, deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import requests
from django.test import SimpleTestCase

from . import finance, finance_alpaca as alpaca, finance_hk_quotes, finance_live as live, finance_tradfi as tradfi


class LatestTradesTest(SimpleTestCase):
    url = "/finance/api/v1/markets/"
    us = {"x": "V", "p": "193.25000001", "s": 100, "t": "2026-12-16T15:59:59.123456789Z"}
    hk = {"m": "XHKG", "p": "27.38", "s": "500", "t": "2026-12-16T06:30:29.345678901Z"}

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(DATA_ROOT=root, PROFILE="test", HTTPS_HOST=""))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.owner = self.enterContext(patch.object(finance, "is_owner", return_value=True))
        self.enterContext(patch.dict(os.environ, APCA_API_KEY_ID="dummy-id", APCA_API_SECRET_KEY="dummy-secret",
                                    ALPACA_HK_LIVE=""))
        self.enterContext(patch.object(live, "_cache", OrderedDict()))
        self.enterContext(patch.object(live, "_requests", deque()))
        self.enterContext(patch.object(live, "_retry", {}))
        self.delayed_us = self.enterContext(patch.object(live, "_delayed_us", return_value={}))
        self.hk_fallback = self.enterContext(patch.object(
            finance_hk_quotes, "latest", return_value={"state": "unavailable", "feed": "yahoo_hk", "data": {}}))
        self.enterContext(patch.object(alpaca, "_retry_at", 0))
        self.clock = datetime(2026, 12, 16, 16, 0, tzinfo=UTC)
        self.enterContext(patch.object(alpaca, "_now", side_effect=lambda: self.clock))
        self.network = self.enterContext(patch.object(alpaca.requests, "get"))
        self.rows = {code: dict(tradfi.BASE_INSTRUMENTS[code]) for code in ("AAPL", "QQQ", "0700", "2800")}
        self.rows["0700"]["exchangeCode"] = "00700"
        self.rows["POSX"] = dict(self.rows["AAPL"], name="Synthetic", binanceSymbol="POSX")
        self.rows["AACI"] = dict(self.rows["POSX"], name="Armada Acquisition Corp. III", binanceSymbol="AACI")
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", self.rows))
        self.enterContext(patch.object(tradfi, "visible_catalog", return_value=self.rows))

    def response(self, trades=None, status=200):
        self.network.return_value = Mock(status_code=status, headers={"Retry-After": "130"},
                                         json=Mock(return_value={"trades": trades}))

    def get(self, codes, status=200, **meta):
        response = self.client.get(self.url, {"market": "tradfi", "quotes": codes},
                                   HTTP_HOST="127.0.0.1", **meta)
        self.assertEqual(response.status_code, status)
        self.assertNotIn(b"dummy-id", response.content)
        self.assertNotIn(b"dummy-secret", response.content)
        if status == 200:
            self.assertEqual(response["Cache-Control"], "private, no-store")
            return response.json()

    def test_iex_batch_newly_imported_and_bundled_stock_and_etf_no_archive_write(self):
        self.response({"POSX": self.us, "QQQ": self.us, "AAPL": self.us})
        result = self.get("POSX,QQQ,AAPL")
        self.assertEqual((result["state"], result["feed"]), ("ok", "iex"))
        self.assertEqual(set(result["data"]), {"POSX", "QQQ", "AAPL"})
        self.assertEqual(result["data"]["POSX"], {"price": "193.25000001", "source": "Alpaca", "feed": "iex",
                         "time": 1797379200000, "quotedAt": 1797436799123, "session": "recent"})
        self.network.assert_called_once_with(
            "https://data.alpaca.markets/v2/stocks/trades/latest",
            params={"symbols": "POSX,QQQ,AAPL", "currency": "USD", "feed": "iex"},
            headers={"APCA-API-KEY-ID": "dummy-id", "APCA-API-SECRET-KEY": "dummy-secret"},
            timeout=(2, 3), allow_redirects=False)
        self.assertFalse(tradfi.archive_path().exists())
        self.clock += timedelta(seconds=60)
        self.assertEqual(self.get("QQQ")["data"]["QQQ"]["session"], "delayed")
        self.network.assert_called_once()

    def test_texas_stock_exchange_etf_can_receive_read_only_market_data(self):
        self.rows["OILT"] = dict(self.rows["QQQ"], name="Texas Capital Texas Oil Index ETF",
                                 venue="Texas Stock Exchange", binanceSymbol="OILT")
        self.response({"OILT": self.us})
        result = self.get("OILT")
        self.assertEqual((result["state"], result["feed"], set(result["data"])), ("ok", "iex", {"OILT"}))
        self.assertEqual(result["data"]["OILT"]["price"], "193.25000001")
        self.assertFalse(tradfi.archive_path().exists())
        self.network.assert_called_once()

    def test_pcg_does_not_request_parent_price_for_subsidiary_name(self):
        self.rows["PCG"] = dict(self.rows["AAPL"], venue="NYSE", name="Pacific Gas & Electric Co. Common Stock")
        self.assertEqual(self.get("PCG")["state"], "unsupported")
        self.network.assert_not_called()
        self.rows["PCG"] = dict(self.rows["PCG"], name="PG&E Corporation Common Stock")
        self.response({"PCG": self.us})
        self.assertIn("PCG", self.get("PCG")["data"])

    def test_hk_stock_and_etf_require_opt_in_native_currency_and_exact_mic(self):
        self.assertEqual(self.get("0700,2800")["state"], "unavailable")
        self.hk_fallback.assert_called_once()
        self.network.assert_not_called()
        self.clock = datetime(2026, 12, 16, 6, 30, 30, tzinfo=UTC)
        with patch.dict(os.environ, ALPACA_HK_LIVE="1"):
            self.response({"700:XHKG": self.hk, "2800:XHKG": self.hk})
            result = self.get("0700,2800")
            self.assertEqual(set(result["data"]), {"0700", "2800"})
            self.assertEqual((result["feed"], result["data"]["0700"]["session"]), ("xhkg", "recent"))
            self.network.assert_called_once_with(
                "https://data.alpaca.markets/v3/stocks/xhkg/latest/trades",
                params={"symbols": "700:XHKG,2800:XHKG"},
                headers={"APCA-API-KEY-ID": "dummy-id", "APCA-API-SECRET-KEY": "dummy-secret"},
                timeout=(2, 3), allow_redirects=False)
            for key, overrides in (("0700:XHKG", {}), ("700:XNAS", {}), ("700:XHKG", {"m": "XNAS"}),
                                   ("700:XHKG", {"currency": "CNY"}), ("700:XHKG", {"p": False})):
                with self.subTest(key=key, overrides=overrides), patch.object(live, "_cache", OrderedDict()):
                    self.response({key: self.hk | overrides})
                    self.assertEqual(self.get("0700")["data"], {})
        self.assertEqual(self.get("0700")["state"], "unavailable")

    def test_loopback_header_or_owner_and_input_bounded_to_exact_directory(self):
        for meta in ({"REMOTE_ADDR": "192.0.2.1"}, {"HTTP_FORWARDED": "for=example"},
                     {"HTTP_SEC_FETCH_SITE": "cross-site"}, {"HTTP_X_FORWARDED_FOR": "192.0.2.1"}):
            self.get("AAPL", 404, **meta)
        self.get(["AAPL", "QQQ"], 404)
        with self.settings(HTTPS_HOST="example.test"):
            self.get("QQQ", 404)
        self.owner.return_value = False
        self.get("AAPL", 404)
        self.owner.return_value = True
        for codes in ("", "posx", "../", "AAPL,0700", "AAPL,AAPL", "AAPL,UNKNOWN", "700:XHKG",
                      ",".join(f"SYM{i}" for i in range(31))):
            self.assertEqual(self.get(codes)["state"], "unsupported")
        for changes in ({"catalogOnly": True}, {"currency": "EUR"}, {"group": "商品"}, {"venue": "KRX"}):
            with patch.dict(self.rows["POSX"], changes):
                self.assertEqual(self.get("POSX")["state"], "unsupported")
        with patch.dict(self.rows["0700"], exchangeCode="02800"):
            self.assertEqual(self.get("0700")["state"], "unsupported")
        with patch.dict(os.environ, APCA_API_SECRET_KEY=""):
            self.assertEqual(self.get("AAPL")["state"], "unconfigured")
        self.network.assert_not_called()

    def test_guest_read_only_local_iex_does_not_open_hk_credentials(self):
        self.owner.return_value = False
        self.response({"AAPL": self.us, "QQQ": self.us})
        meta = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        with patch.dict(os.environ, ALPACA_HK_LIVE="1"):
            self.assertEqual(self.get("0700", **meta)["state"], "unavailable")
        self.network.assert_not_called()
        self.assertEqual(set(self.get("AAPL,QQQ", **meta)["data"]), {"AAPL", "QQQ"})
        self.network.assert_called_once()

    def test_shared_budget_blocks_the_next_request_before_network_access(self):
        self.response({"AAPL": self.us})
        with patch.object(alpaca, "_request_times", deque([alpaca.monotonic()] * alpaca.REQUESTS_PER_MINUTE)):
            self.assertEqual(self.get("AAPL")["state"], "limited")
            self.assertEqual(alpaca.historical_daily("AAPL", self.rows["AAPL"])["state"], "limited")
        self.network.assert_not_called()

    def test_hk_delayed_quote_checks_identity_and_marks_source(self):
        response = Mock()
        response.json.return_value = {"chart": {"result": [{"meta": {
            "symbol": "0700.HK", "currency": "HKD", "exchangeName": "HKG",
            "exchangeTimezoneName": "Asia/Hong_Kong", "instrumentType": "EQUITY",
            "regularMarketPrice": "341.00", "regularMarketTime": 1797436799,
        }}]}}
        with patch.object(finance_hk_quotes.requests, "get", return_value=response), \
                patch.object(finance_hk_quotes, "time", return_value=1797436800):
            quote = finance_hk_quotes._read("0700", self.rows["0700"])
            self.assertEqual((quote["price"], quote["source"], quote["feed"], quote["session"]),
                             ("341.00", "Yahoo Finance", "yahoo_hk", "delayed"))
            response.json.return_value["chart"]["result"][0]["meta"]["symbol"] = "9988.HK"
            with self.assertRaises(ValueError):
                finance_hk_quotes._read("0700", self.rows["0700"])

    def test_hk_etf_classified_as_equity_requires_matching_fund_name(self):
        fund = {"venue": "HKEX", "currency": "HKD", "group": "ETF",
                "name": "CSOP HSCEI Covered Call"}
        meta = {"symbol": "2802.HK", "currency": "HKD", "exchangeName": "HKG",
                "exchangeTimezoneName": "Asia/Hong_Kong", "instrumentType": "EQUITY",
                "longName": "CSOP ETF Series - CSOP HSCEI Covered Call Active ETF",
                "regularMarketPrice": "6.17", "regularMarketTime": 1797436799}
        response = Mock()
        response.json.return_value = {"chart": {"result": [{"meta": meta}]}}
        with patch.object(finance_hk_quotes.requests, "get", return_value=response), \
                patch.object(finance_hk_quotes, "time", return_value=1797436800):
            self.assertEqual(finance_hk_quotes._read("2802", fund)["price"], "6.17")
            meta["longName"] = "Another unrelated company"
            with self.assertRaises(ValueError):
                finance_hk_quotes._read("2802", fund)

    def test_only_requested_and_valid_prints_survive(self):
        for overrides in ({"x": "Q"}, {"p": "NaN"}, {"p": "0"}, {"s": -2}, {"t": "yesterday"},
                          {"t": "2026-12-16T16:00:01Z"}, {"t": "2026-03-26T16:00:01Z"}):
            with self.subTest(overrides=overrides), patch.object(live, "_cache", OrderedDict()):
                self.response({"AACI": self.us | overrides, "POSX": self.us})
                self.assertEqual(set(self.get("AACI,QQQ,POSX")["data"]), {"POSX"})
        self.response({"AAPL": self.us, "QQQ": self.us})
        self.assertEqual(self.get("AAPL")["state"], "unavailable")

    def test_older_iex_price_uses_more_recent_delayed_sip(self):
        old = self.us | {"t": "2026-12-16T15:00:00Z"}
        self.response({"AAPL": old})
        delayed = {"price": "194.25", "source": "Alpaca", "feed": "delayed_sip",
                   "time": 1797379200000, "quotedAt": 1797435600000}
        self.delayed_us.return_value = {"AAPL": delayed}
        result = self.get("AAPL")
        self.assertEqual(result["data"]["AAPL"], {**delayed, "session": "delayed"})
        self.delayed_us.assert_called_once()

    def test_delayed_sip_validates_fifteen_minute_delay(self):
        trade = self.us | {"x": "Q", "t": (self.clock - timedelta(minutes=16)).isoformat()}
        self.assertEqual(live._trade("AAPL", self.rows["AAPL"], "delayed_sip", trade, self.clock)["feed"],
                         "delayed_sip")
        trade["t"] = (self.clock - timedelta(minutes=2)).isoformat()
        with self.assertRaises(ValueError):
            live._trade("AAPL", self.rows["AAPL"], "delayed_sip", trade, self.clock)

    def test_no_permission_does_not_spill_to_another_exchange_or_fetch_bars(self):
        for status in (401, 403):
            with patch.dict(os.environ, ALPACA_HK_LIVE="1"), patch.object(live, "_retry", {}):
                self.response(status=status)
                self.assertEqual(self.get("0700")["state"], "unavailable")
                self.assertEqual(self.get("2800")["state"], "unavailable")
                self.network.assert_called_once()
                self.network.reset_mock()
        self.network.side_effect = requests.Timeout("dummy-secret")
        self.assertEqual(self.get("AAPL")["state"], "unavailable")

    def test_global_throttle_and_shared_alpaca_retry_after(self):
        self.response(status=429)
        self.assertEqual(self.get("AAPL")["state"], "limited")
        self.assertEqual(self.get("QQQ")["state"], "limited")
        with patch.dict(os.environ, ALPACA_HK_LIVE="1"):
            self.assertEqual(self.get("0700")["state"], "limited")
        self.network.assert_called_once()
        with patch.object(live, "_requests", deque([live.monotonic()] * 60)), patch.object(live, "_retry", {}), \
                patch.object(alpaca, "_retry_at", 0):
            self.assertEqual(self.get("POSX")["state"], "limited")
        self.network.assert_called_once()


class HongKongReferenceTest(SimpleTestCase):
    now = datetime(2026, 12, 21, 7, 0, tzinfo=UTC).timestamp()
    visible = {
        "3587": {"name": "ICBC UBS AI", "group": "ETF", "listed": "2026-09-30"},
        "0700": {"name": "TENCENT", "group": "港股"},
        "2911": {"name": "CSOP MicroStrategy Daily (2x) Leveraged Product", "group": "ETF"},
    }

    @staticmethod
    def line(code="03587", *, name="ICBC UBS AI", kind="GP-FUND", price="17.000",
             stamp="2026/12/21 14:21:16", currency="HKD"):
        fields = [""] * 78
        for index, value in ((0, "100"), (2, code), (3, price), (30, stamp),
                             (46, name), (63, kind), (75, currency)):
            fields[index] = value
        return f'v_hk{code}="' + "~".join(fields) + '";'

    def test_reference_has_verified_identity_and_is_not_a_trade(self):
        body = self.line() + "\n" + self.line("02911", name="PINE TECH RTS", kind="GP")
        response = Mock(content=body.encode("gb18030"))
        with patch.object(finance_hk_quotes.requests, "get", return_value=response) as network, \
                patch.object(finance_hk_quotes, "time", return_value=self.now):
            rows = finance_hk_quotes._read_reference(["3587", "2911"], self.visible)
        self.assertEqual(set(rows), {"3587"})
        self.assertEqual(rows["3587"], {
            "price": "17.000", "time": 1797811200000, "quotedAt": 1797834076000,
            "source": "腾讯证券", "feed": "tencent_hk", "session": "reference"})
        network.assert_called_once_with(
            "https://qt.gtimg.cn/q=hk03587,hk02911",
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"},
            timeout=(2, 5), allow_redirects=False)

    def test_reference_rejects_wrong_identity_currency_type_and_time(self):
        invalid = (
            self.line(name="ANOTHER FUND"), self.line(kind="GP"), self.line(currency="USD"),
            self.line(price="NaN"), self.line(price="0"), self.line(stamp="2026/12/21 16:00:00"),
            self.line(stamp="2026/09/29 15:00:00"),
            self.line().replace('~03587~', '~00700~'), self.line() + "\n" + self.line(),
        )
        with patch.object(finance_hk_quotes, "time", return_value=self.now):
            for body in invalid:
                with self.subTest(body=body[:80]), patch.object(
                        finance_hk_quotes.requests, "get", return_value=Mock(content=body.encode("gb18030"))):
                    self.assertEqual(finance_hk_quotes._read_reference(["3587"], self.visible), {})

    def test_reference_fallback_threshold_uses_hong_kong_weekday_hours(self):
        hkt = ZoneInfo("Asia/Hong_Kong")
        for day, hour, minute, expected in (
                (21, 9, 29, 86400), (21, 9, 30, 2700), (21, 12, 30, 2700),
                (21, 15, 59, 2700), (21, 16, 0, 86400), (19, 12, 30, 86400)):
            with self.subTest(day=day, hour=hour, minute=minute):
                stamp = datetime(2026, 12, day, hour, minute, tzinfo=hkt).timestamp()
                self.assertEqual(finance_hk_quotes._reference_stale_after(stamp), expected)

    def test_reference_fallback_threshold_selects_only_stale_prices(self):
        for now, age_minutes, should_fallback in (
                (self.now, 44, False), (self.now, 45, True),
                (self.now + 7200, 46, False), (self.now + 7200, 1500, True)):
            with self.subTest(now=now, age_minutes=age_minutes), \
                    patch.object(finance_hk_quotes, "_cache", OrderedDict()), \
                    patch.object(finance_hk_quotes, "time", return_value=now):
                old = {"price": "16.00", "quotedAt": int(now * 1000) - age_minutes * 60000}
                reference = {"price": "17.00", "quotedAt": int(now * 1000) - 60000}
                with patch.object(finance_hk_quotes, "_read", return_value=old), \
                        patch.object(finance_hk_quotes, "_read_reference", return_value={"3587": reference}) as fallback:
                    result = finance_hk_quotes.latest({"3587": None}, self.visible)
                self.assertEqual(result["data"]["3587"], reference if should_fallback else old)
                self.assertEqual(fallback.called, should_fallback)

    def test_reference_fills_stale_or_missing_price_without_replacing_fresh(self):
        now_ms = int(self.now * 1000)
        old = {"price": "16.00", "quotedAt": now_ms - 3 * 86400000}
        fresh = {"price": "341.00", "quotedAt": now_ms - 60000}
        reference = {"price": "17.00", "quotedAt": now_ms - 120000, "feed": "tencent_hk",
                     "source": "腾讯证券", "session": "reference", "time": 1797811200000}
        with patch.object(finance_hk_quotes, "_cache", OrderedDict()), \
                patch.object(finance_hk_quotes, "time", return_value=self.now), \
                patch.object(finance_hk_quotes, "_read", side_effect=lambda code, row: old if code == "3587" else fresh), \
                patch.object(finance_hk_quotes, "_read_reference", return_value={"3587": reference}) as fallback:
            result = finance_hk_quotes.latest({"3587": None, "0700": None}, self.visible)
            self.assertEqual(result["data"], {"3587": reference, "0700": fresh})
            fallback.assert_called_once_with(["3587"], self.visible)
            self.assertEqual(finance_hk_quotes.latest({"3587": None}, self.visible)["data"]["3587"], reference)
            fallback.assert_called_once()

        with patch.object(finance_hk_quotes, "_cache", OrderedDict()), \
                patch.object(finance_hk_quotes, "time", return_value=self.now), \
                patch.object(finance_hk_quotes, "_read", side_effect=requests.Timeout), \
                patch.object(finance_hk_quotes, "_read_reference", return_value={"3587": reference}):
            self.assertEqual(finance_hk_quotes.latest({"3587": None}, self.visible)["data"]["3587"], reference)

        with patch.object(finance_hk_quotes, "_cache", OrderedDict()), \
                patch.object(finance_hk_quotes, "time", return_value=self.now), \
                patch.object(finance_hk_quotes, "_read", return_value=old), \
                patch.object(finance_hk_quotes, "_read_reference", side_effect=requests.Timeout):
            self.assertEqual(finance_hk_quotes.latest({"3587": None}, self.visible)["data"]["3587"], old)

        older_reference = {**reference, "quotedAt": old["quotedAt"] - 1000}
        with patch.object(finance_hk_quotes, "_cache", OrderedDict()), \
                patch.object(finance_hk_quotes, "time", return_value=self.now), \
                patch.object(finance_hk_quotes, "_read", return_value=old), \
                patch.object(finance_hk_quotes, "_read_reference", return_value={"3587": older_reference}):
            self.assertEqual(finance_hk_quotes.latest({"3587": None}, self.visible)["data"]["3587"], old)
