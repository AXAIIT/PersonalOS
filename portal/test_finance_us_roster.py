import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import TestCase

from . import finance, finance_alpaca, finance_latest, finance_tradfi as tradfi, finance_us_roster as roster
from .management.commands.import_tradfi_history import Importer, dated
from scripts.reconcile_binance_us_parameters import reconcile


NASDAQ = b"""Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares
QQQ|Invesco QQQ ETF|Q|N|N|100|Y|N
ABCD|Example Inc Common Stock|Q|N|N|100|N|N
BZ|KANZHUN LIMITED - American Depository Shares|Q|N|N|100|N|N
RISK|Review Company Ordinary Shares|S|N|D|100|N|N
WARR|Example Warrant|Q|N|N|100|N|N
File Creation Time: 1215202607:00|||||||
"""
OTHER = b"""ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
BRK-B|Berkshire Hathaway Inc Common Stock|N|BRK.B|N|100|N|BRK-B
CL|Colgate-Palmolive Common Stock|N|CL|N|100|N|CL
File Creation Time: 1215202607:00||||||
"""


class USRosterTests(TestCase):
    def test_full_capture_is_accounted_for_without_admitting_unknown_or_colliding_codes(self):
        raw = b"QQQ\nQQQ\nABCD\nCL\nBRK-B\nRISK\nWARR\nAAPLUSDT\n037ESC019\n"
        report = reconcile(raw, NASDAQ, OTHER, {"CL": {"group": "商品"}},
                           captured_at="2026-12-15T00:00:00Z", expected_rows=9)
        self.assertEqual(report["counts"], {"stock": 2, "etf": 1})
        self.assertEqual(report["repeatedCodes"], {"QQQ": 2})
        self.assertEqual(report["review"], {
            "existing_identity_collision": ["CL"],
            "missing_or_ambiguous_exchange_identity": ["037ESC019", "AAPLUSDT", "WARR"],
            "nasdaq_financial_status_review": ["RISK"],
        })
        self.assertFalse(report["currentTradabilityVerified"])
        with self.assertRaises(ValueError):
            reconcile(raw, NASDAQ, OTHER, {}, captured_at="2026-12-15T00:00:00Z", expected_rows=8)
        with TemporaryDirectory() as directory:
            path = Path(directory, "snapshot.json")
            path.write_text(json.dumps(report))
            rows = roster.load_roster(path)
            self.assertEqual(set(rows), {"ABCD", "QQQ", "BRK.B"})
            self.assertEqual(rows["BRK.B"]["binanceSymbol"], "BRK-B")
            amended = dict(report, source=roster.SOURCE + "&other=bStocks")
            path.write_text(json.dumps(amended))
            self.assertIsNone(roster.load_roster(path))
            path.write_text(json.dumps(dict(report, rows=report["rows"][:-1])))
            self.assertIsNone(roster.load_roster(path))

    def test_unavailable_snapshot_keeps_lower_scope_published_evidence_and_valid_capture_filters_it(self):
        old = dict(tradfi.BASE_INSTRUMENTS)
        new = {"ABCD": {"name": "Example", "group": "美股", "venue": "NASDAQ", "currency": "USD",
                        "timezone": "America/New_York", "binanceSymbol": "ABCD"}}
        combined, allowed = roster.apply_roster(old, new)
        self.assertIsNone(roster.apply_roster(old, None)[1])
        with patch.object(tradfi, "US_ROSTER_CODES", allowed), patch.object(tradfi, "INSTRUMENTS", combined), \
                patch.object(tradfi, "HK_ROSTER", {}, create=True), patch.object(finance, "enabled", return_value=True):
            result = self.client.get("/finance/api/v1/markets/?market=tradfi&catalog=1").json()
            self.assertEqual(set(result["catalog"]["data"]), {"ABCD", "0700", "0939", "2800", "3033"})
            self.assertNotIn("AAPL", result["catalog"]["data"])
            self.assertEqual(tradfi.resolve("AAPL"), "AAPL")

    def test_admitted_oil_code_collisions_are_two_separate_catalog_only_stocks(self):
        report = reconcile(b"CL\nBZ\nQQQ\n", NASDAQ, OTHER, tradfi.BASE_INSTRUMENTS,
                           captured_at="2026-12-15T00:00:00Z", expected_rows=3)
        self.assertEqual(report["counts"], {"stock": 2, "etf": 1})
        self.assertEqual(report["review"], {})
        self.assertEqual([(row[0], row[1]) for row in report["rows"]], [("BZ", "BZ"), ("CL", "CL"), ("QQQ", "QQQ")])
        with TemporaryDirectory() as directory:
            path = Path(directory, "snapshot.json")
            path.write_text(json.dumps(report), encoding="utf-8")
            loaded = roster.load_roster(path)
            self.assertEqual(set(loaded), {"BZ", "CL", "QQQ"})
            for forged in (["BZ", "BZ", "Wrong Company Common Stock", "NASDAQ", False],
                           ["BZ", "BZ", report["rows"][0][2], "NYSE", False],
                           ["BZ", "BZ", report["rows"][0][2], "NASDAQ", True]):
                changed = {**report, "rows": [forged, *report["rows"][1:]]}
                path.write_text(json.dumps(changed), encoding="utf-8")
                _, allowed = roster.apply_roster(tradfi.BASE_INSTRUMENTS, roster.load_roster(path))
                self.assertEqual(allowed, {"XNYS.CL", "QQQ"})
            changed = {**report, "rows": [["XNAS.BZ", "XNAS.BZ", *report["rows"][0][2:]], *report["rows"][1:]]}
            path.write_text(json.dumps(changed), encoding="utf-8")
            self.assertIsNone(roster.load_roster(path))

        combined, allowed = roster.apply_roster(tradfi.BASE_INSTRUMENTS, loaded)
        self.assertEqual(allowed, {"XNAS.BZ", "XNYS.CL", "QQQ"})
        work = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(DATA_ROOT=Path(work), DEBUG=True))
        self.enterContext(patch.object(tradfi, "US_ROSTER_CODES", allowed))
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", combined))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        self.enterContext(patch.object(finance, "local_finance_preview", return_value=True))
        upstream = self.enterContext(patch.object(finance_latest.requests, "get"))
        with closing(sqlite3.connect(tradfi.archive_path())) as db, db:
            for sql in tradfi.TABLES:
                db.execute(sql)
            importer = Importer(Path(work), db)
            for code, value in (("BZ", 72), ("CL", 69)):
                importer.add(code, [("2025-12-01", None, None, None, value, None)], "FRED",
                             "https://fred.stlouisfed.org/", "油价参考价", kind="reference", unit="USD/桶")
            # An unsafe import with the new key (even marked as stock OHLCV)
            # must not be consumed or make the list price non-empty.
            db.execute("INSERT INTO series VALUES (?,?,?)", ("XNAS.BZ", "1d", json.dumps({
                "coverage": {"kind": "ohlcv", "unit": "USD", "url": "https://www.dolthub.com/",
                             "priceType": "exchange_trade", "first": dated("2025-12-01")},
                "ticker": {"price": "650", "time": dated("2025-12-01")}})))
        api = "/finance/api/v1/market/tradfi/"
        scoped = self.client.get("/finance/api/v1/markets/", {"market": "tradfi", "region": "us", "type": "stock",
                                 "directory": "1"}).json()
        self.assertEqual(set(scoped["catalog"]["data"]), {"XNAS.BZ", "XNYS.CL"})
        self.assertEqual(scoped["ticker"]["data"], {})
        self.assertEqual(scoped["directory"]["aliases"], {})
        for code, full, value in (("BZ", "XNAS.BZ", "72"), ("CL", "XNYS.CL", "69")):
            pair = scoped["catalog"]["data"][full]
            self.assertEqual((pair["base"], pair["symbol"], pair["assetType"]), (code, full, "stock"))
            self.assertTrue(pair["catalogOnly"])
            self.assertFalse(finance_alpaca.supports(full, combined[full]))
            self.assertEqual(self.client.get(api + full + "/", {"part": "latest"}).json(), {"state": "unsupported"})
            chart = self.client.get(api + full + "/", {"part": "chart"}).json()
            self.assertEqual(chart["candles"], {"state": "unavailable", "data": None})
            self.assertIsNone(chart["ticker"]["data"])
            history = "/finance/api/v1/history/tradfi/"
            self.assertEqual(self.client.get(history + full + "/", {"before": dated("2025-12-02")}).status_code, 404)
            snapshot = self.client.get(api + code + "/").json()
            self.assertEqual(snapshot["pair"]["group"], "商品")
            self.assertEqual(snapshot["ticker"]["data"]["price"], value)
            self.assertEqual(snapshot["candles"]["kind"], "reference")
            alias = self.client.get(f"/finance/market/tradfi/{code}USDT/")
            self.assertRedirects(alias, f"/finance/market/tradfi/{code}/", fetch_redirect_response=False)
            page = self.client.get(f"/finance/market/tradfi/{full}/")
            self.assertContains(page, f'data-symbol="{full}"')
            self.assertContains(page, f'data-pair-title>{code}</span>')
        upstream.assert_not_called()
