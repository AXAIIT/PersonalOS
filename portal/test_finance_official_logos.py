import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts import import_tradfi_logos as logos


EXAMPLE = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M0 0H10V10Z"/></svg>'
CATALOG = {"QQQ": {"venue": "NASDAQ", "group": "ETF", "currency": "USD"}}
ROW = {"venue": "NASDAQ", "group": "ETF", "currency": "USD", "issuer": "Invesco QQQ ETF", "kind": "issuer",
       "issuerUrl": "https://www.invesco.com/qqq-etf/en/home.html",
       "sourceUrl": "https://www.invesco.com/content/dam/invesco/qqq-etf/en/logo/QQQ.svg",
       "rightsUrl": "https://rights.example.org/synthetic", "file": "tradfi-qqq-original.svg", "sha256": hashlib.sha256(EXAMPLE).hexdigest()}


class OfficialLogoTest(TestCase):
    def test_bundled_originals_are_untouched_and_bound_to_reviewed_identity(self):
        catalog = json.loads(logos.CATALOG.read_text(encoding="utf-8"))
        manifest = json.loads(logos.MANIFEST.read_text(encoding="utf-8"))
        logos.stage(manifest, catalog)
        directory = logos.ROOT / "portal/static/portal/asset-logos"
        for symbol, row in manifest.items():
            with self.subTest(symbol=symbol):
                content = (directory / row["file"]).read_bytes()
                self.assertEqual(hashlib.sha256(content).hexdigest(), row["sha256"])
                self.assertEqual("." + logos.inspect_image(content), Path(row["file"]).suffix)

    def test_candidate_files_cannot_be_used_as_an_approved_manifest(self):
        catalog = json.loads(logos.CATALOG.read_text(encoding="utf-8"))
        candidates = json.loads(logos.CANDIDATES.read_text(encoding="utf-8"))
        self.assertEqual(sorted(candidates), ["005930", "009150", "AAPL", "NVDA", "QQQ"])
        with patch.object(logos, "download") as get:
            with self.assertRaisesRegex(ValueError, "Invalid logo manifest"):
                logos.stage(candidates, catalog)
            get.assert_not_called()

    def test_stages_byte_exact_svg_and_reports_unresolved_without_changing_mapping(self):
        catalog = {**CATALOG, "SPY": CATALOG["QQQ"]}
        with TemporaryDirectory() as folder, patch.object(logos, "download", return_value=EXAMPLE) as get:
            report = logos.stage({"QQQ": ROW}, catalog, Path(folder))
            self.assertEqual(report["unresolved"], ["SPY"])
            self.assertEqual(report["mapping"], {"QQQ": ROW["file"]})
            self.assertEqual((Path(folder) / ROW["file"]).read_bytes(), EXAMPLE)
            get.assert_called_once_with(ROW["sourceUrl"])
        with patch.object(logos, "download") as get:
            self.assertEqual(logos.stage({"QQQ": ROW}, catalog)["reviewed"], ["QQQ"])
            get.assert_not_called()

    def test_fails_before_network_for_wrong_venue_or_lookalike_hosts(self):
        for update in ({"venue": "NYSE"}, {"kind": "aggregator"}, {"file": "../bad.svg"},
                       {"sourceUrl": "https://invesco.example.org/qqq.svg"},
                       {"sourceUrl": "https://www.invesco.com:443/qqq.svg"},
                       {"sourceUrl": "https://www.invesco.com@evil.test/qqq.svg"}):
            with self.subTest(update=update), patch.object(logos, "download") as get:
                with self.assertRaises(ValueError):
                    logos.official_entry("QQQ", {**ROW, **update}, CATALOG)
                get.assert_not_called()

    def test_changed_bytes_are_not_copied(self):
        with TemporaryDirectory() as folder, patch.object(logos, "download", return_value=EXAMPLE + b" "):
            report = logos.stage({"QQQ": ROW}, CATALOG, Path(folder))
            self.assertEqual(report["mapping"], {})
            self.assertIn("bytes changed", report["failed"][0]["reason"])
            self.assertFalse(any(Path(folder).iterdir()))

    def test_rejects_active_svg_and_data_not_image(self):
        for thing in (
            b"<script>alert(1)</script>", b'<image href="https://example.org/img.png"/>',
            b'<use href="data:image/svg+xml,content"/>', b'<path onload="alert(1)"/>',
            b"<style>@import 'https://example.org/style';</style>",
            b'<path style="fill:url(https://example.org/fill.svg)"/>',
            b'<path id="p" fill="url(https://example.org/image.svg)"/>',
            b'<?xml-stylesheet href="https://example.org/x.css"?>',
        ):
            with self.subTest(thing=thing), self.assertRaises(ValueError):
                logos.inspect_image(EXAMPLE.replace(b"</svg>", thing + b"</svg>"))
        with self.assertRaises(ValueError):
            logos.inspect_image(b"<html>403</html>")
