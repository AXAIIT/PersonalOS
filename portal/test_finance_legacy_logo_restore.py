import json
import re
from hashlib import sha256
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

    def test_new_hong_kong_logos_are_hash_pinned_and_bound_to_current_names(self):
        expected = {
            "2249": "NEXCHIP",
            "2261": "NASN TECH",
            "2335": "MICOT PHARMA-B",
            "2797": "QIYUNSHAN FOOD",
            "3223": "INGENIC",
            "3231": "EXCELLAND ROBOT",
            "3310": "VIEWTRIX TECH",
            "6106": "SEER TECH",
            "9971": "BASICSEMI",
        }
        asset_root = Path(__file__).parent / "static" / "portal" / "asset-logos"
        for code, name in expected.items():
            with self.subTest(code=code):
                logo = finance.CATALOG_LOGOS[code]
                row = {"venue": "HKEX", "group": "港股", "currency": "HKD", "name": name}
                with (patch.object(tradfi, "INSTRUMENTS", {code: row}),
                      patch.object(tradfi, "instrument_names", return_value={})):
                    self.assertEqual(finance.tradfi_asset_logos(self.request())[code],
                                     {"file": logo["file"], "issuer": True})
                self.assertEqual(logo["fullName"], name)
                self.assertEqual(logo["venue"], "HKEX")
                self.assertEqual(logo["group"], "港股")
                self.assertEqual(logo["currency"], "HKD")
                path = asset_root / logo["file"]
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), logo["sha256"])

    def test_additional_us_and_hk_logos_are_hash_pinned_and_bound_to_current_names(self):
        expected = {
            "TIC": ("TIC Solutions, Inc. Common Stock", "NYSE", "美股", "USD"),
            "WGS": ("GeneDx Holdings Corp. - Class A Common Stock", "NASDAQ", "美股", "USD"),
            "EFOR": ("Everforth, Inc. Common Stock", "NYSE", "美股", "USD"),
            "CLYM": ("Climb Bio, Inc. - Common Stock", "NASDAQ", "美股", "USD"),
            "AHRT": ("AH Realty Trust, Inc. Common Stock", "NYSE", "美股", "USD"),
            "6132": ("HJ SCIENCE-B", "HKEX", "港股", "HKD"),
            "6228": ("MERDEKAGOLD-DRS", "HKEX", "港股", "HKD"),
            "7656": ("RECONOVA", "HKEX", "港股", "HKD"),
            "7687": ("EACON", "HKEX", "港股", "HKD"),
        }
        asset_root = Path(__file__).parent / "static" / "portal" / "asset-logos"
        for code, (name, venue, group, currency) in expected.items():
            with self.subTest(code=code):
                logo = finance.CATALOG_LOGOS[code]
                row = {"venue": venue, "group": group, "currency": currency, "name": name,
                       "assetType": "stock"}
                with (patch.object(tradfi, "INSTRUMENTS", {code: row}),
                      patch.object(tradfi, "instrument_names", return_value={})):
                    self.assertEqual(finance.tradfi_asset_logos(self.request())[code],
                                     {"file": logo["file"], "issuer": True})
                self.assertEqual(logo["fullName"], name)
                self.assertEqual(logo["venue"], venue)
                self.assertEqual(logo["group"], group)
                self.assertEqual(logo["currency"], currency)
                path = asset_root / logo["file"]
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), logo["sha256"])

        eulerpool_codes = "PRSU BCAL NUAI IRD VCX ADAM KRAQ XMAX SRTA SVAQ CMRC VRXA BLRK HTT SLBT LIEN DGXX OPTU WHWK SUPX RDNW GMTL MF NBP TONX CNTN CCAQ BSIN EMPD GRDX AGIG MLCI FRMM FLNA SUIG ODYS LONA CIRC LITS RYM FFR ACCS FLD TAOX HIND BNKK PDC TWAV QCLS DFSC SBC 6658 6675 6745 9611 6951 9929 1821".split()
        for code in eulerpool_codes:
            with self.subTest(code=code):
                logo = finance.CATALOG_LOGOS[code]
                region = "港股" if code.isdigit() else "美股"
                currency = "HKD" if region == "港股" else "USD"
                row = {"venue": logo["venue"], "group": region, "currency": currency,
                       "name": logo["fullName"], "assetType": "stock"}
                with (patch.object(tradfi, "INSTRUMENTS", {code: row}),
                      patch.object(tradfi, "instrument_names", return_value={})):
                    self.assertEqual(finance.tradfi_asset_logos(self.request())[code],
                                     {"file": logo["file"], "issuer": True})
                self.assertEqual(logo["group"], region)
                self.assertEqual(logo["currency"], currency)
                self.assertEqual(logo["providerSha256"], logo["sha256"])
                self.assertIn(code, logo["source"])
                path = asset_root / logo["file"]
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), logo["sha256"])

    def test_new_company_domain_and_official_favicon_logos_are_hash_pinned(self):
        expected = {
            "CVSA": ("Covista Inc. Common Shares", "NYSE", "美股", "USD"),
            "PSQL": ("Pasqal Holding SA - Ordinary Shares", "NASDAQ", "美股", "USD"),
            "NANO": ("Forge Nano Holdings Inc. - Common stock", "NASDAQ", "美股", "USD"),
            "ONT": ("Onterris, Inc. Common Stock", "NYSE", "美股", "USD"),
            "BIRD": ("Smartbird, Inc. - Class A Common Stock", "NASDAQ", "美股", "USD"),
            "CNVS": ("Cineverse Corp. - Class A Common Stock", "NASDAQ", "美股", "USD"),
            "LUCK": ("Lucky Strike Entertainment Corporation Class A Common Stock", "NYSE", "美股", "USD"),
            "LAR": ("Lithium Argentina AG Common Shares", "NYSE", "美股", "USD"),
            "NAGE": ("Niagen Bioscience, Inc. - Common Stock", "NASDAQ", "美股", "USD"),
            "PAMT": ("PAMT CORP - Common Stock", "NASDAQ", "美股", "USD"),
            "AMBR": ("Amber International Holding Limited - American Depositary Shares", "NASDAQ", "美股", "USD"),
            "DRK": ("DarkHorse Technologies Inc. - Common Shares", "NASDAQ", "美股", "USD"),
            "FGC": ("FG Communities Holdings Inc. - Common Stock", "NASDAQ", "美股", "USD"),
            "GOW": ("GOWell Energy Technology - Ordinary shares", "NASDAQ", "美股", "USD"),
            "NSTR": ("NorthStar Earth & Space Enterprises, Inc. Common Shares", "NYSE American", "美股", "USD"),
            "PICS": ("PicS N.V. - Class A Common Shares", "NASDAQ", "美股", "USD"),
            "WQEY": ("WISeQey Corp - Ordinary Shares", "NASDAQ", "美股", "USD"),
            "SEGG": ("Sports Entertainment Gaming Global Corporation  - Common Stock", "NASDAQ", "美股", "USD"),
            "SVIA": ("Silvia, Inc. - Common Stock", "NASDAQ", "美股", "USD"),
            "6727": ("TRANSWARP", "HKEX", "港股", "HKD"),
            "6731": ("DIRECT DRIVE", "HKEX", "港股", "HKD"),
            "9637": ("ALEBUND-B", "HKEX", "港股", "HKD"),
            "9856": ("LIGENT", "HKEX", "港股", "HKD"),
        }
        asset_root = Path(__file__).parent / "static" / "portal" / "asset-logos"
        for code, (name, venue, group, currency) in expected.items():
            with self.subTest(code=code):
                logo = finance.CATALOG_LOGOS[code]
                row = {"venue": venue, "group": group, "currency": currency, "name": name,
                       "assetType": "stock"}
                with (patch.object(tradfi, "INSTRUMENTS", {code: row}),
                      patch.object(tradfi, "instrument_names", return_value={})):
                    self.assertEqual(finance.tradfi_asset_logos(self.request())[code],
                                     {"file": logo["file"], "issuer": True})
                self.assertEqual(logo["fullName"], name)
                self.assertEqual(logo["venue"], venue)
                self.assertEqual(logo["group"], group)
                self.assertEqual(logo["currency"], currency)
                self.assertEqual(logo["providerSha256"], logo["sha256"])
                self.assertTrue(logo["source"].startswith("https://"))
                path = asset_root / logo["file"]
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), logo["sha256"])

    def test_hong_kong_temporary_counters_reuse_the_verified_issuer_logo(self):
        expected = {"2953": ("BRIGHT FUT RTS", "1351"), "2956": ("BRIGHT FUTURE", "1351"),
                    "2963": ("STAR SHINE HLDG", "1440")}
        for code, (name, issuer) in expected.items():
            with self.subTest(code=code):
                logo = finance.CATALOG_LOGOS[code]
                self.assertEqual(logo["logoOf"], issuer)
                self.assertEqual(logo["file"], finance.CATALOG_LOGOS[issuer]["file"])
                self.assertEqual(logo["fullName"], name)
                self.assertEqual(logo["venue"], "HKEX")
                self.assertEqual(logo["group"], "港股")
                self.assertEqual(logo["currency"], "HKD")
                self.assertEqual(sha256((Path(__file__).parent / "static" / "portal" / "asset-logos" /
                                         logo["file"]).read_bytes()).hexdigest(), logo["sha256"])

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
