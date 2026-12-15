from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from . import finance, finance_tradfi as tradfi, finance_us_roster as roster
from scripts.reconcile_binance_us_parameters import reconcile


NASDAQ = b"""Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares
QQQ|Invesco QQQ ETF|Q|N|N|100|Y|N
ABCD|Example Inc Common Stock|Q|N|N|100|N|N
RISK|Review Company Ordinary Shares|S|N|D|100|N|N
WARR|Example Warrant|Q|N|N|100|N|N
File Creation Time: 1215202607:00|||||||
"""
OTHER = b"""ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
BRK-B|Berkshire Hathaway Inc Common Stock|N|BRK.B|N|100|N|BRK-B
CL|Colgate-Palmolive Common Stock|N|CL|N|100|N|CL
File Creation Time: 1215202607:00||||||
"""


class USRosterTests(SimpleTestCase):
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
            import json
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
