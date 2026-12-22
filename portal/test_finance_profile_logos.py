from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command, CommandError
from django.test import TestCase
from PIL import Image

from . import finance
from scripts import import_tradfi_logos as logos


IMAGE = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path d="M1 1h8v8z" fill="#fff"/></svg>'
URL = "/finance/assets/tradfi/QQQ/"
ENTRY = {
    "issuer": "Synthetic fixture (not an issuer logo)", "kind": "issuer",
    "issuerUrl": "https://www.invesco.com/fixture/synthetic",
    "sourceUrl": "https://www.invesco.com/fixture/test.svg",
    "rightsUrl": "https://www.invesco.com/fixture/permission",
    "sha256": sha256(IMAGE).hexdigest(), "file": "tradfi-qqq-original.svg", "venue": "NASDAQ",
    "group": "ETF", "currency": "USD",
}


class ProfileLogoAccessTests(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(DATA_ROOT=directory, PROFILE="test", HTTPS_HOST=""))
        self.owner = self.enterContext(patch.object(finance, "is_owner", return_value=True))
        directory = directory / "tradfi-official-logos"
        directory.mkdir()
        self.approved = directory / "approved.json"
        self.approved.write_text(json.dumps({"QQQ": ENTRY}), encoding="utf-8")
        self.file = directory / ENTRY["file"]
        self.file.write_bytes(IMAGE)

    def request(self, **options):
        return self.client.get(URL, HTTP_HOST="127.0.0.1", **options)

    def test_only_verified_unmodified_local_bytes_are_served(self):
        result = self.request()
        self.assertEqual((result.status_code, result.content), (200, IMAGE))
        self.assertEqual(result["Content-Type"], "image/svg+xml")
        self.assertEqual(result["Cache-Control"], "private, no-store")
        self.assertIn("sandbox", result["Content-Security-Policy"])
        self.file.write_bytes(IMAGE + b" ")
        self.assertEqual(self.request().status_code, 404)

    def test_local_static_gif_uses_gif_content_type(self):
        image = BytesIO()
        Image.new("RGB", (12, 12), "white").save(image, format="GIF")
        content = image.getvalue()
        entry = {key: value for key, value in ENTRY.items() if key != "rightsUrl"}
        entry.update(kind="user-approved-local", file="tradfi-qqq-local.gif",
                 sourceUrl="https://www.invesco.com/fixture/icon.gif",
                 verificationUrl="https://www.invesco.com/fixture/identity",
                 approvalBasis=logos.LOCAL_APPROVAL_BASIS, classification="issuer-site-icon",
                 sha256=sha256(content).hexdigest())
        (self.approved.parent / "approved.json").write_text(json.dumps({"QQQ": entry}), encoding="utf-8")
        (self.approved.parent / entry["file"]).write_bytes(content)
        result = self.request()
        self.assertEqual((result.status_code, result.content), (200, content))
        self.assertEqual(result["Content-Type"], "image/gif")

    def test_logo_is_not_exposed_remotely_anonymously_or_on_peer(self):
        self.assertEqual(self.request(HTTP_X_FORWARDED_FOR="192.0.2.9").status_code, 404)
        self.assertEqual(self.request(HTTP_SEC_FETCH_SITE="same-site").status_code, 404)
        with self.settings(PROFILE="peer-test"):
            self.assertEqual(self.request().status_code, 404)
        self.owner.return_value = False
        self.assertEqual(self.request().status_code, 404)

    def test_page_only_receives_label_from_profile_when_authorized(self):
        self.enterContext(self.settings(DEBUG=True))
        with patch.object(finance, "enabled", return_value=True):
            stocks = self.client.get("/finance/?market=tradfi&type=stock", HTTP_HOST="127.0.0.1")
            self.assertNotIn("QQQ", stocks.context["asset_logos"])
            ok = self.client.get("/finance/?market=tradfi&type=etf", HTTP_HOST="127.0.0.1")
            self.assertEqual(ok.context["asset_logos"]["QQQ"], {"url": URL, "svg": True})
            self.assertEqual(ok["Cache-Control"], "private, no-store")
            self.owner.return_value = False
            anon = self.client.get("/finance/?market=tradfi&type=etf", HTTP_HOST="127.0.0.1")
            self.assertEqual(anon.context["asset_logos"]["QQQ"], {"file": "tradfi-qqq.svg", "legacy": True})

    def test_scope_change_metadata_only_returns_allowed_assets_and_is_private(self):
        url = "/finance/api/v1/markets/?market=tradfi&region=us&directory=1&type="
        etf = self.client.get(url + "etf", HTTP_HOST="127.0.0.1")
        self.assertEqual(etf["Cache-Control"], "private, no-store")
        data = etf.json()
        self.assertIn(data["directory"]["symbol"], data["catalog"]["data"])
        self.assertEqual(data["directory"]["logos"]["QQQ"], {"url": URL, "svg": True})
        stocks = self.client.get(url + "stock", HTTP_HOST="127.0.0.1").json()
        self.assertNotIn("QQQ", stocks["directory"]["logos"])
        self.owner.return_value = False
        guest = self.client.get(url + "etf", HTTP_HOST="127.0.0.1").json()
        self.assertEqual(guest["directory"]["logos"]["QQQ"], {"file": "tradfi-qqq.svg", "legacy": True})
        public = self.client.get("/finance/api/v1/markets/?market=tradfi&region=us&type=etf").json()
        self.assertNotIn("directory", public)


HK_IMAGE = IMAGE.replace(b"#fff", b"#000")
HK_ENTRY = {
    "issuer": "Synthetic HK issuer fixture",
    "issuerUrl": "https://issuer.example.org/about/",
    "sourceUrl": "https://upload.wikimedia.org/wikipedia/commons/a/ae/Example.svg",
    "rightsUrl": "https://commons.wikimedia.org/wiki/File:Example.svg",
    "kind": "commons", "sha256": sha256(HK_IMAGE).hexdigest(), "file": "tradfi-0388-original.svg",
    "venue": "HKEX", "group": "港股", "currency": "HKD",
}
HK_IDENTITY = {key: HK_ENTRY[key] for key in ("venue", "group", "currency")} | {
    "timezone": "Asia/Hong_Kong", "exchangeCode": "00388", "name": "Synthetic HK issuer fixture",
}


class OfflineLogoImportTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(DATA_ROOT=root, PROFILE="test", HTTPS_HOST=""))
        self.stage = root / "staged"
        self.stage.mkdir()
        self.approved = root / "tradfi-official-logos" / "approved.json"
        self.input = root / "input.json"
        self.enterContext(patch.object(logos, "COMMONS", {"0388": HK_ENTRY}))
        self.registry = {**finance.tradfi.BASE_INSTRUMENTS, "0388": HK_IDENTITY}
        self.enterContext(patch.object(finance.tradfi, "INSTRUMENTS", self.registry))

    def run_import(self, entries, image="default"):
        self.input.write_text(json.dumps(entries), encoding="utf-8")
        if image is not None:
            for row in entries.values():
                (self.stage / row["file"]).write_bytes((HK_IMAGE if row == HK_ENTRY else IMAGE) if image == "default" else image)
        out = StringIO()
        call_command("import_tradfi_logos", manifest=self.input, source_dir=self.stage, stdout=out)
        return out.getvalue()

    def test_new_local_registry_row_imports_without_network_and_preserves_existing_assets(self):
        self.assertNotIn("0388", finance.tradfi.BASE_INSTRUMENTS)
        with patch.object(logos, "download") as get:
            self.run_import({"QQQ": ENTRY})
            self.assertIn("新登记 1 个标的，写入 1 个本地图片文件", self.run_import({"0388": HK_ENTRY}))
            final = self.approved.stat().st_mtime_ns
            self.assertEqual(json.loads(self.approved.read_text()), {"0388": HK_ENTRY, "QQQ": ENTRY})
            self.assertEqual((self.approved.parent / HK_ENTRY["file"]).read_bytes(), HK_IMAGE)
            self.assertIn("新登记 0 个标的，写入 0 个本地图片文件", self.run_import({"0388": HK_ENTRY}, image=None))
            self.assertEqual(self.approved.stat().st_mtime_ns, final)
            get.assert_not_called()

    def test_rejects_import_on_peer_and_https(self):
        for options in ({"PROFILE": "peer-test"}, {"PROFILE": "peer-local"}, {"HTTPS_HOST": "finance.example.org"}):
            with self.subTest(options=options), self.settings(**options), self.assertRaisesRegex(CommandError, "仅限"):
                self.run_import({"0388": HK_ENTRY})
        self.assertFalse(self.approved.exists())

    def test_changed_bytes_and_conflicting_approval_do_not_replace_existing_logo(self):
        self.run_import({"QQQ": ENTRY})
        before = self.approved.read_bytes()
        with self.assertRaisesRegex(CommandError, "没有替换"):
            self.run_import({"0388": HK_ENTRY}, image=IMAGE + b" ")
        with self.assertRaisesRegex(CommandError, "不会覆盖"):
            self.run_import({"QQQ": {**ENTRY, "rightsUrl": "https://rights.example.org/other"}})
        self.assertEqual(self.approved.read_bytes(), before)
        self.assertEqual(sorted(path.name for path in self.approved.parent.iterdir()), ["approved.json", ENTRY["file"]])

    def test_hk_scope_and_logo_route_require_loopback_owner_even_with_loaded_approval(self):
        self.run_import({"0388": HK_ENTRY})
        origin = "/finance/?market=tradfi&region=hk&type=stock"
        api = "/finance/api/v1/markets/?market=tradfi&region=hk&type=stock&directory=1"
        image = "/finance/assets/tradfi/0388/"
        with (self.settings(DEBUG=True), patch.object(finance.tradfi, "HK_ROSTER", {"0388": HK_IDENTITY}),
              patch.object(finance, "enabled", return_value=True), patch.object(finance, "is_owner") as owner):
            owner.return_value = True
            self.assertIn("0388", self.client.get(origin, HTTP_HOST="127.0.0.1").context["asset_logos"])
            self.assertEqual(self.client.get(image, HTTP_HOST="127.0.0.1").content, HK_IMAGE)
            self.assertIn("0388", self.client.get(api, HTTP_HOST="127.0.0.1").json()["directory"]["logos"])
            for profile, is_owner in (("test", False), ("peer-test", True), ("peer-local", True)):
                owner.return_value = is_owner
                with self.subTest(profile=profile, owner=is_owner), self.settings(PROFILE=profile):
                    self.assertNotIn("0388", self.client.get(origin, HTTP_HOST="127.0.0.1").context["asset_logos"])
                    self.assertNotIn("0388", self.client.get(api, HTTP_HOST="127.0.0.1").json()["directory"]["logos"])
                    self.assertEqual(self.client.get(image, HTTP_HOST="127.0.0.1").status_code, 404)

    def test_does_not_import_duplicate_issuer_bytes_for_different_security(self):
        self.run_import({"QQQ": ENTRY})
        before = self.approved.read_bytes()
        impostor = {**HK_ENTRY, "sha256": ENTRY["sha256"]}
        with (patch.object(logos, "COMMONS", {"0388": impostor}),
              self.assertRaisesRegex(CommandError, "图片字节相同")):
            self.run_import({"0388": impostor}, image=IMAGE)
        self.assertEqual(self.approved.read_bytes(), before)

    def test_reviewed_download_uses_only_pinned_issuer_url_and_preserves_existing(self):
        from .management.commands import import_tradfi_logos as cmd
        with (patch.object(cmd, "REVIEWED_LOCAL", {"0388": HK_ENTRY}),
              patch.object(finance.tradfi, "visible_catalog", return_value={"0388": HK_IDENTITY}),
              patch.object(cmd, "download", return_value=HK_IMAGE) as fetch):
            for _ in range(2):
                call_command("import_tradfi_logos", reviewed=True, stdout=StringIO())
            fetch.assert_called_once_with(HK_ENTRY["sourceUrl"])
        self.assertEqual((self.approved.parent / HK_ENTRY["file"]).read_bytes(), HK_IMAGE)

    def test_bad_reviewed_bytes_are_not_installed(self):
        from .management.commands import import_tradfi_logos as cmd
        with (patch.object(cmd, "REVIEWED_LOCAL", {"0388": HK_ENTRY}),
              patch.object(finance.tradfi, "visible_catalog", return_value={"0388": HK_IDENTITY}),
              patch.object(cmd, "download", return_value=b"bad"),
              self.assertRaisesRegex(CommandError, "0388")):
            call_command("import_tradfi_logos", reviewed=True, stderr=StringIO(), stdout=StringIO())
        self.assertFalse(self.approved.exists())

    def test_figma_bundle_reads_only_verified_member_without_extraction(self):
        from zipfile import ZipFile
        pack = BytesIO()
        with ZipFile(pack, "w") as bundle:
            bundle.writestr("../../not-an-asset.svg", b"ignored")
            bundle.writestr(logos.FIGMA_MEMBER, IMAGE)
        archive = pack.getvalue()
        with patch.object(logos, "FIGMA_ARCHIVE_SHA256", sha256(archive).hexdigest()):
            self.assertEqual(logos.figma_image(archive), IMAGE)
            with self.assertRaisesRegex(ValueError, "changed"):
                logos.figma_image(archive + b"x")
