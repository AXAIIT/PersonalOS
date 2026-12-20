import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, SimpleTestCase

from . import finance
from . import finance_tradfi as tradfi


class TradfiLegacyLogoRestoreTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.enterContext(self.settings(PROFILE="local", HTTPS_HOST=""))
        self.owner = self.enterContext(patch.object(finance, "is_owner", return_value=False))

    def request(self, **meta):
        request = self.factory.get("/finance/", HTTP_HOST="127.0.0.1", **meta)
        request.user = AnonymousUser()
        return request

    def test_restores_exact_existing_tradfi_codes(self):
        logos = finance.tradfi_legacy_logos()
        self.assertEqual(logos["AAPL"], "tradfi-aapl.svg")
        self.assertEqual(logos["QQQ"], "tradfi-qqq.svg")
        self.assertEqual(logos["SQQQ"], "tradfi-sqqq.svg")
        self.assertEqual(logos["TQQQ"], "tradfi-tqqq.svg")
        self.assertNotIn("AAPLUSDT", logos)
        self.assertNotIn("AAPLB", logos)
        self.assertNotIn("BTC", logos)
        self.assertNotIn("BTCUSDT", logos)
        self.assertTrue(all(asset.startswith("tradfi-") for asset in logos.values()))

    def test_catalog_logo_is_bound_to_instrument_identity_and_full_name(self):
        original = {"venue": "NYSE", "group": "美股", "currency": "USD"}
        logo = {**original, "fullName": "Example Incorporated Common Stock", "file": "example.svg"}
        request = self.request()
        with (patch.object(finance, "CATALOG_LOGOS", {"EXAMPLE": logo}),
              patch.dict(tradfi.INSTRUMENTS, {"EXAMPLE": original}),
              patch.object(tradfi, "instrument_names", return_value={"fullName": logo["fullName"]}) as names):
            self.assertEqual(finance.tradfi_asset_logos(request)["EXAMPLE"],
                             {"file": "example.svg", "issuer": True})
            names.return_value = {"fullName": "A different company"}
            self.assertNotIn("EXAMPLE", finance.tradfi_asset_logos(request))
            names.return_value = {"fullName": logo["fullName"]}
            with patch.dict(original, {"currency": "HKD"}):
                self.assertNotIn("EXAMPLE", finance.tradfi_asset_logos(request))

    def test_hong_kong_logo_stops_when_directory_name_changes(self):
        row = {"venue": "HKEX", "group": "港股", "currency": "HKD", "name": "EXAMPLE"}
        logo = {**row, "fullName": row["name"], "file": "example.svg"}
        with (patch.object(finance, "CATALOG_LOGOS", {"0005": logo}),
              patch.dict(tradfi.INSTRUMENTS, {"0005": row}),
              patch.object(tradfi, "instrument_names", return_value={})):
            self.assertIn("0005", finance.tradfi_asset_logos(self.request()))
            with patch.dict(row, {"name": "ANOTHER COMPANY"}):
                self.assertNotIn("0005", finance.tradfi_asset_logos(self.request()))

    def test_each_original_identity_field_must_match_the_base_security(self):
        original = tradfi.BASE_INSTRUMENTS["AAPL"]
        for key, invalid in (("venue", "NYSE"), ("group", "ETF"), ("currency", "HKD")):
            registry = {**tradfi.INSTRUMENTS, "AAPL": {**original, key: invalid}}
            with self.subTest(field=key), patch.object(tradfi, "INSTRUMENTS", registry):
                self.assertNotIn("AAPL", finance.tradfi_legacy_logos())
                self.assertEqual(finance.tradfi_legacy_logos()["QQQ"], "tradfi-qqq.svg")
        with patch.object(tradfi, "INSTRUMENTS", {**tradfi.INSTRUMENTS, "AAPL": {**original, "name": "Apple Inc."}}):
            self.assertEqual(finance.tradfi_legacy_logos()["AAPL"], "tradfi-aapl.svg")

    def test_icons_remain_scoped_and_never_follow_display_aliases_or_spot(self):
        registry = {**tradfi.INSTRUMENTS, "XNAS.BZ": {**tradfi.BASE_INSTRUMENTS["AAPL"],
                                     "displaySymbol": "BZ", "binanceSymbol": "BZ", "catalogOnly": True},
                    "XNYS.CL": {**tradfi.BASE_INSTRUMENTS["AAPL"], "venue": "NYSE",
                                 "displaySymbol": "CL", "binanceSymbol": "CL", "catalogOnly": True}}
        with patch.object(tradfi, "INSTRUMENTS", registry):
            subset = {code: registry[code] for code in ("AAPL", "A", "XNAS.BZ", "XNYS.CL")}
            scoped = finance.tradfi_scope_metadata(self.request(), subset)
            self.assertEqual(scoped["logos"]["AAPL"], {"file": "tradfi-aapl.svg", "legacy": True})
            self.assertNotIn("XNAS.BZ", scoped["logos"])
            self.assertNotIn("XNYS.CL", scoped["logos"])
            self.assertTrue(set(scoped["logos"]).issubset(subset))
            with self.settings(DEBUG=True), patch("portal.public.modules", return_value=[]):
                response = finance.market_template(self.request(), "spot", "BTCUSDT")
            raw = re.search(r'<script id="finance-asset-logos" type="application/json">(.*?)</script>',
                            response.content.decode(), re.S)[1]
            spot = json.loads(raw)
            self.assertEqual(spot["BTC"], "spot-btc.png")
            self.assertEqual(spot["A"], "spot-a.png")
            self.assertEqual(spot["AAPLB"], "spot-aaplb.png")
            self.assertNotIn("AAPL", spot)
            self.assertNotIn("QQQ", spot)

    def test_owner_local_original_then_public_approved_take_precedence_over_legacy(self):
        # Treat the return value of the private store as already verified;
        # its file/hash and authorization security are covered separately.
        owner_original = {"file": "tradfi-qqq-original.svg"}
        with (patch.object(finance, "TRADFI_OFFICIAL_LOGOS", {"QQQ": "qqq-approved.svg"}),
              patch.object(finance.finance_logo_store, "local_manifest", return_value={"QQQ": owner_original}) as store):
            guest = finance.tradfi_asset_logos(self.request())
            self.assertEqual(guest["QQQ"], "qqq-approved.svg")
            self.assertEqual(guest["AAPL"], {"file": "tradfi-aapl.svg", "legacy": True})
            store.assert_not_called()
            self.owner.return_value = True
            owner = finance.tradfi_asset_logos(self.request())
            self.assertEqual(owner["QQQ"], {"url": "/finance/assets/tradfi/QQQ/", "svg": True})
            self.assertEqual(owner["AAPL"], {"file": "tradfi-aapl.svg", "legacy": True})
            forwarded = finance.tradfi_asset_logos(self.request(HTTP_X_FORWARDED_FOR="192.0.2.9"))
            self.assertEqual(forwarded["QQQ"], "qqq-approved.svg")
            store.assert_called_once_with(tradfi.INSTRUMENTS)

    def test_both_profiles_read_exact_roster_paths_from_original_checkout_data(self):
        with TemporaryDirectory() as directory:
            data = Path(directory) / "checkout" / "data"
            data.mkdir(parents=True)
            appdata = Path(directory) / "profile-data"
            appdata.mkdir()
            # An older copy beside the per-profile DBs must not shadow the
            # explicitly chosen <original checkout>/data snapshots.
            (appdata / "finance_binance_hk_roster.json").touch()
            (appdata / "finance_binance_us_roster.json").touch()
            hk_file = data / "finance_binance_hk_roster.json"
            us_file = data / "finance_binance_us_roster.json"
            hk_file.touch()
            us_file.touch()
            with (patch.object(tradfi.finance_hk_roster, "load_roster", return_value={"0700": "hk"}) as hk,
                  patch.object(tradfi.finance_us_roster, "load_roster", return_value={"AAPL": "us"}) as us):
                options = dict(project_data=data, https_host="", authorized=False)
                for profile in ("local", "test"):
                    with self.subTest(profile=profile):
                        local = options | {"profile": profile, "data_root": appdata / profile}
                        self.assertEqual(tradfi.local_rosters(**local), ({"0700": "hk"}, {"AAPL": "us"}))
                        hk.assert_called_with(hk_file)
                        us.assert_called_with(us_file)
                        self.assertEqual(tradfi.local_rosters(**(local | {"https_host": "example.test"})), ({}, None))
                for profile in ("peer-test", "peer-local"):
                    self.assertEqual(tradfi.local_rosters(**(options | {
                        "profile": profile, "data_root": appdata / profile})), ({}, None))
                self.assertEqual((hk.call_count, us.call_count), (2, 2))
