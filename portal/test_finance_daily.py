import os
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from . import finance, finance_daily, finance_latest, finance_tradfi as tradfi
from .management.commands.import_tradfi_history import Importer, dated


def when(day):
    return date.fromisoformat(day)


def row(day, close="100"):
    return [dated(day), "99", "105", "95", close, "120"]


class DailyAuditTests(SimpleTestCase):
    dates = ["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10",
             "2026-12-11", "2026-12-14"]
    days_in_archive = dates[:4] + dates[5:6]

    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(DATA_ROOT=Path(root), PROFILE="test", HTTPS_HOST=""))
        self.win = SimpleNamespace(start=when("2026-11-01"), end=when("2026-12-15"),
                                   expected=tuple(map(when, self.dates)), pending=(when("2026-12-15"),),
                                   next_due=datetime(2026, 12, 16, 4, tzinfo=UTC))
        self.calendar = self.enterContext(patch.object(finance_daily, "coverage_window", return_value=self.win))

    def archive(self, symbol, basis=None):
        with closing(sqlite3.connect(tradfi.archive_path())) as db, db:
            for query in tradfi.TABLES:
                db.execute(query)
            url = ("https://finance.yahoo.com/quote/005930.KS/" if symbol == "005930" else
                   "https://finance.yahoo.com/quote/069500.KS/" if symbol == "069500" else
                   "https://www.nasdaq.com/market-activity/etf/qqq/historical" if symbol == "QQQ" else
                   "https://www.nasdaq.com/market-activity/stocks/aapl/historical")
            Importer(Path("."), db).add(
                symbol, [(day, "99", "105", "95", "100", 120) for day in self.days_in_archive],
                "Fixture", url, basis or ("原市场成交日线 · 未复权" if symbol.startswith("0") else "拆股调整 · 不含分红复权"))
        return tradfi.series_rows(symbol)[symbol, "1d"]

    def run_audit(self, symbol, data, archive=None, interval="1d"):
        return finance_daily.overlay(symbol, tradfi.INSTRUMENTS[symbol], data, archive, interval)

    def test_four_pilot_asset_types_have_independent_raw_daily_overlay(self):
        for symbol, feed in finance_daily.PILOT_FEEDS.items():
            with self.subTest(symbol=symbol):
                archive = self.archive(symbol)
                before = tradfi.archive_path().read_bytes()
                result = {"state": "ok", "historyFeed": feed, "rows": [row(d) for d in self.dates]}
                audit, data, through = self.run_audit(symbol, result, archive)
                self.assertEqual(audit["overlap"], 5)
                self.assertEqual(audit["state"], "verified")
                self.assertEqual(audit["missing"], [])
                self.assertEqual(audit["pending"], ["2026-12-15"])
                self.assertEqual(audit["lastObserved"], "2026-12-14")
                self.assertEqual(audit["contiguousThrough"], "2026-12-14")
                self.assertEqual(data, [row("2026-12-10"), row("2026-12-14")])
                self.assertEqual(through, dated("2026-12-14"))
                self.assertEqual(tradfi.archive_path().read_bytes(), before)
                tradfi.archive_path().unlink()

    def test_missing_middle_day_prevents_contiguous_coverage_claim(self):
        archive = self.archive("AAPL")
        days = [d for d in self.dates if d != "2026-12-10"]
        result = {"state": "ok", "historyFeed": "sip", "rows": [row(d) for d in days]}
        audit, extra, _ = self.run_audit("AAPL", result, archive)
        self.assertEqual(audit["missing"], ["2026-12-10"])
        self.assertEqual(audit["lastObserved"], "2026-12-14")
        self.assertEqual(audit["contiguousThrough"], "2026-12-09")
        self.assertEqual(extra, [row("2026-12-14")])

    def test_refuses_mid_window_conflict_or_insufficient_overlap_not_just_latest_close(self):
        archive = self.archive("QQQ")
        for online in ([row(d, "101" if d == "2026-12-08" else "100") for d in self.dates],
                       [row("2026-12-11"), row("2026-12-14")]):
            audit, extra, _ = self.run_audit("QQQ", {"historyFeed": "sip", "rows": online}, archive)
            self.assertEqual(audit["state"], "unmatched")
            self.assertEqual(audit["missing"], ["2026-12-10", "2026-12-14"])
            self.assertFalse(extra)
        # Correct close alone is not enough.
        online = [row(d) for d in self.dates]
        online[2][2] = "106"
        self.assertEqual(self.run_audit("QQQ", {"historyFeed": "sip", "rows": online}, archive)[0]["state"], "unmatched")

    def test_unknown_calendar_and_wrong_feed_fail_closed(self):
        archive = self.archive("AAPL")
        result = {"state": "ok", "source": "Twelve Data", "rows": [row(d) for d in self.dates]}
        audit, extra, _ = self.run_audit("AAPL", result, archive)
        self.assertEqual((audit["state"], audit["backfilled"], extra), ("archive", 0, []))
        self.calendar.return_value = None
        audit, extra, _ = self.run_audit("AAPL", {"historyFeed": "sip", **result}, archive)
        self.assertEqual(audit["state"], "calendarUnknown")
        self.assertNotIn("missing", audit)
        self.assertEqual(extra, [row("2026-12-14")])  # positive future provider rows may extend the tail
        audit, extra, _ = self.run_audit("AAPL", {**result, "historyFeed": "sip", "rows": [row("2026-12-14")]}, archive)
        self.assertFalse(extra)
        self.assertTrue(audit["mismatch"])

    def test_price_match_is_not_proof_of_adjustment_basis(self):
        archive = self.archive("AAPL", "来源提供的 OHLCV · 复权口径待核验")
        result = {"state": "ok", "historyFeed": "sip", "rows": [row(d) for d in self.dates]}
        audit, data, _ = self.run_audit("AAPL", result, archive)
        self.assertEqual(audit["overlap"], 5)
        self.assertEqual(audit["state"], "basisUnknown")
        self.assertFalse(data)
        separate = finance_daily.independent_daily("AAPL", result, audit, archive, "1d")
        self.assertEqual(separate["data"], result["rows"])
        self.assertIsNone(finance_daily.independent_daily("AAPL", result, audit, archive, "1w"))

    def test_provider_only_keeps_completed_history_before_audit_window(self):
        result = {"state": "ok", "historyFeed": "sip",
                  "rows": [row("2026-10-30"), *[row(d) for d in self.dates]]}
        audit, data, _ = self.run_audit("AAPL", result)
        self.assertEqual(audit["windowStart"], "2026-11-01")
        self.assertEqual(data[0][0], dated("2026-10-30"))
        self.assertEqual(audit["tested"], len(self.dates))

    def test_no_derived_korean_online_bars_no_premature_krx_dates(self):
        result = {"state": "ok", "historyFeed": "krx-eod", "rows": [row(d) for d in self.dates + ["2026-12-15"]]}
        audit, extra, _ = self.run_audit("069500", result, None, interval="1w")
        self.assertEqual(audit["state"], "providerOnly")
        self.assertEqual(audit["lastObserved"], "2026-12-14")
        self.assertFalse(extra)
        _, daily, _ = self.run_audit("069500", result)
        self.assertEqual(daily[-1][0], dated("2026-12-14"))

    def test_api_owner_only_and_stale_ticker_does_not_discard_verified_data(self):
        self.archive("QQQ")
        url = "/finance/api/v1/market/tradfi/QQQ/?part=latest"
        primary = {"state": "ok", "source": "Alpaca", "feed": "sip", "session": "eod",
                   "ticker": {"time": dated("2026-12-10")}, "historyFeed": "sip",
                   "rows": [row(d) for d in self.dates]}
        with patch.object(finance, "enabled", return_value=True), patch.object(
                finance, "is_owner", return_value=True) as owner, patch.object(
                    finance_latest.finance_alpaca, "snapshot", return_value=primary) as fetch, patch.dict(
                        os.environ, TWELVE_DATA_API_KEY=""):
            result = self.client.get(url, HTTP_HOST="127.0.0.1")
            self.assertEqual(result["Cache-Control"], "private, no-store")
            self.assertIsNone(result.json()["ticker"])
            self.assertEqual(result.json()["dailyAudit"]["backfilled"], 2)
            self.assertEqual(result.json()["chart"], "extended")
            self.assertNotIn("dailyAudit", self.client.get(
                url, HTTP_HOST="127.0.0.1", HTTP_X_FORWARDED_FOR="192.0.2.20").json())
            owner.return_value = False
            self.assertNotIn("dailyAudit", self.client.get(url, HTTP_HOST="127.0.0.1").json())
            fetch.assert_called_once()
