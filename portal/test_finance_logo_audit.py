import csv
import json
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from . import finance, finance_tradfi as tradfi
from .management.commands import audit_tradfi_logos as audit
from scripts import import_tradfi_logos as logos


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path d="M1 1h8v8z" fill="#fff"/></svg>'


class TradfiLogoAuditTests(SimpleTestCase):
    @staticmethod
    def item(name, *, hk=False, group=None):
        return {"name": name, "venue": "HKEX" if hk else "NASDAQ", "currency": "HKD" if hk else "USD",
                "timezone": "Asia/Hong_Kong" if hk else "America/New_York", "group": group or ("港股" if hk else "美股")}

    def setUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(PROFILE="test", HTTPS_HOST="", DATA_ROOT=tmp))
        self.root = tmp / "tradfi-official-logos"
        self.root.mkdir()
        self.bundled = tmp / "bundled"
        self.bundled.mkdir()
        self.catalog = {
            "SUS": self.item("Synthetic US"), "EUS": self.item("Synthetic US ETF", group="ETF"),
            "0111": self.item("Synthetic HK", hk=True), "0222": self.item("Synthetic HK ETF", hk=True, group="ETF"),
            "0333": self.item("Invalid checksum", hk=True), "0444": self.item("Invalid format", hk=True),
            "0555": self.item("No file", hk=True), "0666": self.item("Not a stock", hk=True, group="REIT"),
            "0777": self.item("No classification", hk=True, group="香港证券"),
            "KURO": self.item("Wrong region") | {"timezone": "Asia/Seoul", "venue": "KRX", "currency": "KRW"},
            "XNAS.BZ": self.item("=synthetic\tstock\nname") | {"displaySymbol": "BZ"},
        }
        self.enterContext(patch.object(tradfi, "visible_catalog", return_value=self.catalog))
        self.enterContext(patch.object(audit, "BUILTIN_ROOT", self.bundled))
        self.enterContext(patch.object(logos, "MANIFEST", self.bundled / "official.json"))
        self.bundled_mapping = self.enterContext(patch.object(finance, "TRADFI_OFFICIAL_LOGOS", {}))
        self.network = self.enterContext(patch.object(logos, "download", side_effect=AssertionError("Unexpected network")))

    def row(self, symbol, data=SVG, *, root=None, save=True):
        item = self.catalog[symbol]
        entry = {key: item[key] for key in ("venue", "group", "currency")}
        entry.update(issuer="Synthetic QA provenance", kind="binance",
                     issuerUrl="https://www.binance.com/fixture/identity", rightsUrl="https://www.binance.com/fixture/rights",
                     sourceUrl="https://bin.bnbstatic.com/fixture/file.svg",
                     sha256=sha256(data).hexdigest(), file=f"tradfi-{symbol.lower()}-original.svg")
        if save:
            ((root or self.root) / entry["file"]).write_bytes(data)
        return entry

    def run_audit(self, mode="text"):
        out = StringIO()
        call_command("audit_tradfi_logos", "--format", mode, stdout=out)
        return out.getvalue()

    def set_manifest(self, entries):
        (self.root / "approved.json").write_text(json.dumps(entries), encoding="utf-8")

    def test_scoped_counts_and_byte_identical_assets_are_not_verified(self):
        data = {"SUS": self.row("SUS"), "EUS": self.row("EUS"), "0111": self.row("0111", SVG + b" "),
                "0333": self.row("0333", SVG + b"  ") | {"sha256": "0" * 64},
                "0444": self.row("0444", b"not an image"), "0555": self.row("0555", save=False),
                "0666": self.row("0666"), "0777": self.row("0777"), "KURO": self.row("KURO")}
        self.set_manifest(data)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.iterdir()}
        text = self.run_audit()
        self.assertIn("美股 股票：目录 2 · 已核验 0 · 缺少 1 · 无效 0 · 重复 1", text)
        self.assertIn("美股 ETF：目录 1 · 已核验 0 · 缺少 0 · 无效 0 · 重复 1", text)
        self.assertIn("港股 股票：目录 4 · 已核验 1 · 缺少 1 · 无效 2 · 重复 0", text)
        self.assertIn("港股 ETF：目录 1 · 已核验 0 · 缺少 1 · 无效 0 · 重复 0", text)
        tsv = self.run_audit("tsv")
        rows = {r["symbol"]: r for r in csv.DictReader(StringIO(tsv), dialect="excel-tab")}
        self.assertEqual(set(rows), {"SUS", "EUS", "0222", "0333", "0444", "0555", "XNAS.BZ"})
        self.assertEqual(rows["SUS"]["status"], "duplicate")
        self.assertEqual(rows["EUS"]["reason"], "duplicate_sha256")
        self.assertEqual(rows["0333"]["reason"], "checksum_or_format_invalid")
        self.assertEqual(rows["0444"]["status"], "invalid")
        self.assertEqual(rows["0555"]["status"], "missing")
        self.assertEqual(rows["0555"]["reason"], "approved_file_missing")
        self.assertEqual(rows["XNAS.BZ"]["display_symbol"], "BZ")
        self.assertEqual(rows["XNAS.BZ"]["name"], "'=synthetic stock name")
        self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.iterdir()})
        self.network.assert_not_called()

    def test_market_identity_wrong_type_and_unsafe_filename_never_count(self):
        entry = self.row("EUS")
        for changed in ({"group": "美股"}, {"currency": "HKD"}, {"file": "../outside.svg"}):
            self.set_manifest({"EUS": entry | changed})
            self.assertIn("EUS\tEUS\tSynthetic US ETF\tinvalid\tapproval_or_identity_invalid", self.run_audit("tsv"))
        self.network.assert_not_called()

    def test_allowed_bundled_asset_requires_verified_bytes_and_same_sha_is_global(self):
        packaged = self.row("SUS", root=self.bundled)
        self.bundled_mapping["SUS"] = packaged["file"]
        logos.MANIFEST.write_text(json.dumps({"SUS": packaged}), encoding="utf-8")
        self.assertIn("美股 股票：目录 2 · 已核验 1", self.run_audit())
        self.set_manifest({"0111": self.row("0111")})
        machine = self.run_audit("tsv")
        self.assertIn("us\tstock\tSUS\tSUS\tSynthetic US\tduplicate\tduplicate_sha256", machine)
        self.assertIn("hk\tstock\t0111\t0111\tSynthetic HK\tduplicate\tduplicate_sha256", machine)
        (self.bundled / packaged["file"]).write_bytes(SVG + b" ")
        self.assertIn("SUS\tSUS\tSynthetic US\tinvalid\tchecksum_or_format_invalid", self.run_audit("tsv"))
        self.network.assert_not_called()

    def test_peer_https_and_malformed_manifest_abort_without_changes(self):
        for opts in ({"PROFILE": "peer-test"}, {"PROFILE": "peer-local"}, {"HTTPS_HOST": "finance.example.org"}):
            with self.subTest(opts=opts), self.settings(**opts), self.assertRaisesRegex(CommandError, "仅限"):
                self.run_audit()
        approved = self.root / "approved.json"
        broken = b'{"SUS": {}, "SUS": {}}'
        approved.write_bytes(broken)
        with self.assertRaisesRegex(CommandError, "approved.json"):
            self.run_audit()
        self.assertEqual(approved.read_bytes(), broken)
        self.network.assert_not_called()
