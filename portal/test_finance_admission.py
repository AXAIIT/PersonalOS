from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import TestCase

from . import finance, finance_admission as admission, finance_tradfi as tradfi


NOW = datetime(2026, 12, 15, tzinfo=UTC)
URL = "https://www.binance.com/en/support/announcement/detail/fixture"
SOURCES = {"direct": URL}


def example(symbol, **changes):
    identity = {key: tradfi.INSTRUMENTS[symbol][key] for key in admission.IDENTITY}
    return {**identity, "source": "direct", "binanceSymbol": symbol, "product": "stocks",
            "event": "new_stock_trading", "effectiveAt": "2026-09-17T13:30:00Z", **changes}


class AdmissionTests(TestCase):
    def test_requires_direct_evidence_not_an_underlying_or_exchange_record(self):
        instruments = {s: tradfi.INSTRUMENTS[s] for s in ("AAPL", "QQQ", "0700", "CL", "OPENAI")}
        def visible(rows, sources=SOURCES):
            return set(admission.admitted_instruments(
                instruments, {"sources": sources, "listings": rows}, now=NOW))

        self.assertEqual(visible({}), set())
        self.assertEqual(visible({s: example(s) for s in ("AAPL", "QQQ", "0700")}),
                         {"AAPL", "QQQ", "0700"})
        for change in ({"group": "ETF"}, {"venue": "NYSE"}, {"currency": "HKD"}, {"timezone": "UTC"},
                       {"source": "unknown"}, {"binanceSymbol": "AAPLB"}, {"product": "bStock"},
                       {"product": "perpetual"}, {"event": "listing_directory"}, {"event": []},
                       {"event": {}}, {"effectiveAt": None}, {"effectiveAt": "2026-09-17"},
                       {"effectiveAt": "2026-12-15T00:00:01Z"}, {"tradability": "SELL"}):
            with self.subTest(change=change):
                self.assertEqual(visible({"AAPL": example("AAPL", **change)}), set())
        for url in ("https://www.nasdaqtrader.com/", "http://www.binance.com/en/support/announcement/detail/test",
                    "https://www.binance.com.evil.com/en/support/announcement/detail/test",
                    "https://www.binance.com/en/markets/tradfi-US-Stocks"):
            self.assertEqual(visible({"AAPL": example("AAPL")}, {"direct": url}), set())

    def test_explicit_share_class_alias_never_normalizes_unrelated_tickers(self):
        instruments = {"BRK.B": tradfi.INSTRUMENTS["BRK.B"]}
        for alias, expected in (("BRK-B", True), ("BRK.B", True), ("BRK.BUSDT", False), ("BRKB", False)):
            evidence = {"sources": SOURCES, "listings": {"BRK.B": example("BRK.B", binanceSymbol=alias)}}
            self.assertEqual(bool(admission.admitted_instruments(instruments, evidence, now=NOW)), expected)

    def test_invalid_or_absent_roster_does_not_admit_every_registered_asset(self):
        with patch.object(Path, "read_text", side_effect=FileNotFoundError):
            self.assertEqual(admission.load_evidence(), {})
        with patch.object(Path, "read_text", return_value="not-json"):
            self.assertEqual(admission.load_evidence(), {})
        for evidence in (None, [], {}, {"sources": SOURCES, "listings": []},
                         {"sources": "bad", "listings": {"AAPL": example("AAPL")}}):
            visible = admission.admitted_instruments(tradfi.INSTRUMENTS, evidence, now=NOW)
            self.assertNotIn("AAPL", visible)
            self.assertNotIn("OPENAI", visible)
            self.assertNotIn("CL", visible)

    def test_discovery_filters_catalog_ticker_groups_default_logos_and_aliases(self):
        self.enterContext(self.settings(DEBUG=True, DATA_ROOT=Path(self.enterContext(TemporaryDirectory()))))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.enterContext(patch.object(finance, "TRADFI_OFFICIAL_LOGOS", {"SPCX": "hidden.svg", "QQQ": "qqq.svg"}))
        self.enterContext(patch.object(tradfi, "US_ROSTER_CODES", None))
        self.enterContext(patch.object(tradfi, "HK_ROSTER", {}))
        self.enterContext(patch.object(tradfi, "DIRECT_EVIDENCE",
                                       {"sources": SOURCES, "listings": {"QQQ": example("QQQ")}}))
        page = self.client.get("/finance/?market=tradfi")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("SPCX", page.context["original_aliases"].values())
        self.assertNotIn("SPCXUSDT", page.context["original_aliases"])
        self.assertEqual(page.context["original_aliases"]["QQQUSDT"], "QQQ")
        self.assertEqual(page.context["asset_logos"], {"QQQ": "qqq.svg"})
        self.assertNotContains(page, "币安已上架")
        self.assertNotIn("韩国股票", page.context["asset_groups"])
        self.assertNotIn("商品", page.context["asset_groups"])
        self.assertNotIn("外汇", page.context["asset_groups"])
        self.assertIn("ETF", page.context["asset_groups"])
        self.assertIn(page.context["symbol"], tradfi.visible_catalog())
        self.assertNotEqual(page.context["symbol"], "SPCX")
        rows = {(s, "1d"): {"ticker": {"price": "1"}} for s in ("SPCX", "QQQ", "005930", "CL")}
        with patch.object(tradfi, "series_rows", return_value=rows), patch.object(finance, "upstream_get") as fetch:
            for only_catalog in ("0", "1"):
                response = self.client.get("/finance/api/v1/markets/", {"market": "tradfi", "catalog": only_catalog}).json()
                catalog = response["catalog"]["data"]
                self.assertIn("QQQ", catalog)
                self.assertNotIn("CL", catalog)
                for symbol in ("SPCX", "005930", "OPENAI"):
                    self.assertNotIn(symbol, catalog)
                if only_catalog == "1":
                    self.assertIsNone(response["ticker"])
                else:
                    self.assertEqual(set(response["ticker"]["data"]), {"QQQ"})
            fetch.assert_not_called()
        # Old saved links still open without returning that instrument to discovery.
        self.assertRedirects(self.client.get("/finance/market/tradfi/SAMSUNGUSDT/"),
                             "/finance/market/tradfi/005930/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/finance/market/tradfi/005930/").status_code, 200)
        self.assertEqual(self.client.get("/finance/api/v1/market/tradfi/005930/").json()["pair"]["symbol"], "005930")

    def test_pinned_evidence_matches_the_original_market_registry(self):
        direct = set(admission.admitted_instruments(tradfi.BASE_INSTRUMENTS, tradfi.DIRECT_EVIDENCE))
        self.assertEqual(direct, set(tradfi.DIRECT_EVIDENCE["listings"]))
        visible = tradfi.visible_catalog()
        self.assertTrue({"AAPL", "QQQ", "SPCX"} <= direct)
        self.assertNotIn("005930", visible)
        self.assertNotIn("069500", visible)
        self.assertNotIn("AAPLB", visible)
        self.assertNotIn("AAPLUSDT", visible)
