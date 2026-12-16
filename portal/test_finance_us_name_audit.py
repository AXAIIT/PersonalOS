from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from . import finance_tradfi as tradfi


@override_settings(PROFILE="test", HTTPS_HOST="")
class USNameAuditTests(SimpleTestCase):
    def setUp(self):
        us = {"timezone": "America/New_York", "currency": "USD", "venue": "NASDAQ", "group": "美股"}
        self.catalog = {
            "AAOI": us,
            "XNAS.BZ": {**us, "displaySymbol": "BZ"},
            "QQQ": {**us, "group": "ETF"},
            "XYZ": {**us, "group": "ETF"},
            "2800": {**us, "group": "ETF", "currency": "HKD", "timezone": "Asia/Hong_Kong", "venue": "HKEX"},
        }
        self.names = {
            "AAOI": {"chineseName": "应用光电", "displayName": "应用光电"},
            "XNAS.BZ": {"chineseName": "", "displayName": "", "fullName": "KANZHUN LIMITED - American Depository Shares"},
            "QQQ": {"chineseName": "示例译名", "displayName": "示例译名", "chineseNameType": "译名"},
            "XYZ": {"chineseName": "English", "displayName": "English", "fullName": "Example ETF"},
        }

    def run_audit(self, *args, roster=True):
        def names(symbol, entry, *, local_preview, local_labels):
            self.assertTrue(local_preview)
            self.assertIs(local_labels, snapshot)
            return self.names[symbol]

        out = StringIO()
        snapshot = ({}, {})
        with (patch("portal.finance_us_labels.owner_labels", return_value=snapshot),
              patch.object(tradfi, "visible_catalog", return_value=self.catalog),
              patch.object(tradfi, "US_ROSTER_CODES", set(self.catalog) if roster else None),
              patch.object(tradfi, "instrument_names", side_effect=names),
              patch.object(tradfi, "preview_series", side_effect=AssertionError("unexpected price lookup")),
              patch("requests.sessions.Session.request", side_effect=AssertionError("unexpected network"))):
            call_command("audit_tradfi_us_names", *args, stdout=out)
        return out.getvalue()

    def test_counts_only_the_active_us_list_and_prints_no_private_rows(self):
        with patch.object(Path, "open", side_effect=AssertionError("unexpected file access")):
            output = self.run_audit(roster=False)
        self.assertIn("内置目录", output)
        self.assertIn("美股股票：总数 2 · 收录中文名 1 · 参考译名 0 · 缺失 1", output)
        self.assertIn("美股 ETF：总数 2 · 收录中文名 0 · 参考译名 1 · 缺失 1", output)
        self.assertNotIn("KANZHUN", output)

    def test_explicit_export_retains_identity_and_excludes_priced_or_private_fields(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "audit.json"
            output = self.run_audit("--output", path)
            self.assertIn("本机美股目录", output)
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(report["usesLocalRoster"])
            self.assertEqual(report["summary"]["etf"], {"total": 2, "curated": 0, "translated": 1, "missing": 1})
            self.assertEqual(report["missing"], [
                {"type": "stock", "symbol": "XNAS.BZ", "displaySymbol": "BZ", "venue": "NASDAQ",
                 "fullName": "KANZHUN LIMITED - American Depository Shares"},
                {"type": "etf", "symbol": "XYZ", "displaySymbol": "XYZ", "venue": "NASDAQ", "fullName": "Example ETF"},
            ])
            before = path.read_bytes()
            with self.assertRaises(CommandError):
                self.run_audit("--output", path)
            self.assertEqual(path.read_bytes(), before)

    def test_never_writes_to_reserved_roster_paths_or_runs_in_public_profiles(self):
        with TemporaryDirectory() as root:
            for name in ("finance_binance_us_roster.json", "wrong.txt"):
                with self.assertRaises(CommandError):
                    self.run_audit("--output", Path(root) / name)
            for options in ({"PROFILE": "peer-local"}, {"HTTPS_HOST": "example.test"}):
                with self.settings(**options), self.assertRaises(CommandError):
                    self.run_audit("--output", Path(root) / "report.json")
            self.assertFalse(list(Path(root).iterdir()))
