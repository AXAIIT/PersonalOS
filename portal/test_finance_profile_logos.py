from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import TestCase

from . import finance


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
        (directory / "approved.json").write_text(json.dumps({"QQQ": ENTRY}), encoding="utf-8")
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
            self.assertEqual(ok.context["asset_logos"], {"QQQ": {"url": URL, "svg": True}})
            self.owner.return_value = False
            anon = self.client.get("/finance/?market=tradfi&type=etf", HTTP_HOST="127.0.0.1")
            self.assertEqual(anon.context["asset_logos"], {})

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
        self.assertNotIn("QQQ", guest["directory"]["logos"])
        public = self.client.get("/finance/api/v1/markets/?market=tradfi&region=us&type=etf").json()
        self.assertNotIn("directory", public)
