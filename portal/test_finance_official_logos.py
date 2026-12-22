import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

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

    def test_commons_requires_the_complete_exact_local_approval_and_registry_identity(self):
        row = {**ROW, "kind": "commons", "issuer": "Synthetic ETF issuer",
               "sourceUrl": "https://upload.wikimedia.org/wikipedia/commons/a/ae/Example.svg",
               "rightsUrl": "https://commons.wikimedia.org/wiki/File:Example.svg"}
        with patch.object(logos, "COMMONS", {"QQQ": row}), patch.object(logos, "download") as get:
            logos.official_entry("QQQ", row, CATALOG, profile_local=True)
            with self.assertRaisesRegex(ValueError, "Unknown official source"):
                logos.stage({"QQQ": row}, CATALOG)
            with self.assertRaisesRegex(ValueError, "Logo and listing identity"):
                logos.official_entry("QQQ", row, {"QQQ": {**CATALOG["QQQ"], "currency": "HKD"}}, profile_local=True)
            for delta in ({"issuer": "Wrong issuer"}, {"rightsUrl": row["rightsUrl"] + "?foo=1"},
                          {"rightsUrl": "https://commons.wikimedia.org/wiki/Category:ETF"},
                          {"issuerUrl": "https://www.invesco.com/other-fund/"},
                          {"sourceUrl": row["sourceUrl"].replace("Example", "Same-host-Other-File")},
                          {"sha256": "1" * 64}):
                with self.subTest(delta=delta), self.assertRaisesRegex(ValueError, "Commons approval"):
                    logos.official_entry("QQQ", {**row, **delta}, CATALOG, profile_local=True)
            get.assert_not_called()

    def test_manifest_file_limits_and_duplicate_keys(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "approved.json"
            path.write_text(json.dumps({"QQQ": ROW}) + " " * logos.MAX_BYTES, encoding="utf-8")
            self.assertEqual(logos.read_manifest(path), {"QQQ": ROW})
            path.write_text('{"QQQ": {}, "QQQ": {}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate key"):
                logos.read_manifest(path)
            path.write_bytes(b" " * (logos.MAX_MANIFEST_BYTES + 1))
            with self.assertRaisesRegex(ValueError, "Input exceeds size limit"):
                logos.read_manifest(path)

    def test_commons_approval_must_link_to_the_original_file_and_its_description(self):
        row = {**ROW, "kind": "commons",
               "sourceUrl": "https://upload.wikimedia.org/wikipedia/commons/a/ae/Original.svg",
               "rightsUrl": "https://commons.wikimedia.org/wiki/File:Different.svg"}
        with patch.object(logos, "COMMONS", {"QQQ": row}), self.assertRaisesRegex(ValueError, "Commons approval"):
            logos.official_entry("QQQ", row, CATALOG, profile_local=True)

    def test_exact_tencent_approval_is_local_only(self):
        catalog = json.loads(logos.CATALOG.read_text(encoding="utf-8"))
        logos.official_entry("0700", logos.TENCENT_LOCAL, catalog, profile_local=True)
        with self.assertRaisesRegex(ValueError, "local personal-use approval"):
            logos.official_entry("0700", logos.TENCENT_LOCAL, catalog)
        for changed in ({"sha256": "a" * 64}, {"issuer": "Unrelated issuer"},
                        {"sourceUrl": "https://www.tencent.com/wp-content/uploads/2022/12/Other.png"},
                        {"rightsUrl": "https://www.tencent.com/"}):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "local personal-use approval"):
                logos.official_entry("0700", {**logos.TENCENT_LOCAL, **changed}, catalog, profile_local=True)

    def test_owner_approved_display_entry_is_exactly_classified_and_profile_local(self):
        row = {key: value for key, value in ROW.items() if key != "rightsUrl"}
        row.update(kind="user-approved-local", file="tradfi-qqq-local.svg",
               verificationUrl="https://www.invesco.com/qqq-etf/en/home.html",
               approvalBasis=logos.LOCAL_APPROVAL_BASIS,
               classification="provider-ticker-mark")
        logos.official_entry("QQQ", row, CATALOG, profile_local=True)
        with self.assertRaisesRegex(ValueError, "owner approval"):
            logos.official_entry("QQQ", row, CATALOG)
        with self.assertRaisesRegex(ValueError, "owner approval"):
            logos.official_entry("QQQ", {**row, "approvalBasis": "redistribution-rights"}, CATALOG, profile_local=True)
        with self.assertRaisesRegex(ValueError, "classification"):
            logos.official_entry("QQQ", {**row, "classification": "official-issuer-logo"}, CATALOG, profile_local=True)
        with self.assertRaisesRegex(ValueError, "identity"):
            logos.official_entry("QQQ", row, {"QQQ": {**CATALOG["QQQ"], "currency": "HKD"}}, profile_local=True)
        with self.assertRaises(ValueError):
            logos.stage({"QQQ": row}, CATALOG)

    def test_static_gif_and_inert_text_svg_are_supported_but_animation_is_not(self):
        gif = BytesIO()
        Image.new("RGB", (16, 12), "white").save(gif, format="GIF")
        self.assertEqual(logos.inspect_image(gif.getvalue()), "gif")
        animated = BytesIO()
        Image.new("RGB", (16, 12), "white").save(animated, format="GIF", save_all=True,
                                                       append_images=[Image.new("RGB", (16, 12), "black")], duration=100)
        with self.assertRaisesRegex(ValueError, "raster"):
            logos.inspect_image(animated.getvalue())
        text_svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30"><text x="2" y="20" font-family="Arial" font-size="16" font-weight="700">Stock</text></svg>'
        self.assertEqual(logos.inspect_image(text_svg), "svg")
        unsafe_text_svg = text_svg.replace(b'font-family="Arial"', b'font-family="url(https://evil.test/font)"')
        with self.assertRaisesRegex(ValueError, "attribute"):
            logos.inspect_image(unsafe_text_svg)
        inline_fill = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path style="fill:#fff;stroke:#000" d="M0 0H10V10Z"/></svg>'
        self.assertEqual(logos.inspect_image(inline_fill), "svg")
        inline_external = inline_fill.replace(b"fill:#fff", b"fill:url(https://evil.test/fill.svg)")
        with self.assertRaisesRegex(ValueError, "attribute"):
            logos.inspect_image(inline_external)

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
