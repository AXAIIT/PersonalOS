import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from . import finance, finance_hk_roster as hk, finance_latest, finance_tradfi as tradfi


NOW = datetime(2026, 12, 16, tzinfo=UTC)


def fixture(code="00700"):
    return {
        "schema": 1, "product": "stocks", "scope": hk.SCOPE, "venue": "HKEX", "currency": "HKD",
        "currentTradabilityVerified": False,
        "binance": {"url": hk.BINANCE_SOURCE, "sha256": "a" * 64,
                    "capturedAtUtc": "2026-12-15T11:50:00Z", "rows": 1},
        "hkex": {"url": hk.HKEX_SOURCE, "sha256": "b" * 64, "asOfHongKong": "2026-12-15"},
        "rows": {code: {"hkexCode": code, "name": "TEST", "category": "Equity",
                        "subcategory": "Equity Securities (Main Board)", "currency": "HKD",
                        "hkexCurrency": "HKD", "isin": "HK0700030003", "boardLot": 100, "hkexBoardLot": 100}},
        "review": {},
    }


class HKRosterTests(SimpleTestCase):
    def test_requires_exact_official_source_scope_and_as_of(self):
        example = fixture()
        self.assertEqual(set(hk.verified_roster(example, now=NOW)), {"0700"})
        for key, value in (
            ("scope", "perpetual"), ("product", "bStocks"), ("venue", "XNAS"), ("currency", "USD"),
            ("currentTradabilityVerified", True), ("review", {"00700": "duplicate"}), ("schema", 3),
        ):
            with self.subTest(key=key):
                self.assertEqual(hk.verified_roster({**example, key: value}, now=NOW), {})
        for key, field, value in (
            ("binance", "url", "https://www.binance.com.evil.example/en/trade-parameters?biz=hkstocks"),
            ("binance", "url", "https://www.binance.com/en/trade-parameters?biz=us"),
            ("binance", "url", "https://www.binance.com/en/markets/tradfi-US-Stocks"),
            ("binance", "url", "http://www.binance.com/en/trade-parameters?biz=hkstocks"),
            ("binance", "capturedAtUtc", "2027-01-01T00:00:00Z"),
            ("binance", "capturedAtUtc", "2026-12-15T12:00:00"),
            ("binance", "rows", 2),
            ("hkex", "asOfHongKong", "2026-12-17"),
            ("hkex", "url", "https://www.hkex.com.hk.evil.example/list.xlsx"),
            ("hkex", "sha256", "invalid"),
        ):
            with self.subTest(key=key, field=field, value=value):
                malformed = deepcopy(example)
                malformed[key][field] = value
                self.assertEqual(hk.verified_roster(malformed, now=NOW), {})

    def test_requires_exact_counter_hkd_lot_and_direct_asset_type(self):
        for field, value in (
            ("hkexCode", "80700"), ("hkexCode", "0700"), ("hkexCurrency", "CNY"),
            ("currency", "USD"), ("boardLot", 111), ("hkexBoardLot", None),
            ("category", []), ("category", "Derivative Warrants"), ("subcategory", "Trading Only Securities"),
            ("tradability", "SELL"), ("tradability", "SUSPENDED"), ("isin", "invented"), ("isin", None),
        ):
            with self.subTest(field=field, value=value):
                example = fixture()
                example["rows"]["00700"][field] = value
                self.assertEqual(hk.verified_roster(example, now=NOW), {})
        # Leading zeroes are never stripped beyond HKEX's one prefix zero;
        # a valid actual five-digit HKD counter remains intact.
        self.assertEqual(hk.verified_roster(fixture("10001"), now=NOW)["10001"]["exchangeCode"], "10001")
        self.assertEqual(hk.verified_roster(fixture("00001"), now=NOW)["0001"]["exchangeCode"], "00001")
        for code in ("700", "0700", "00000", "０７００", 700):
            self.assertEqual(hk.verified_roster(fixture(code), now=NOW), {})

    def test_isin_explicitly_unavailable_requires_the_official_supplement(self):
        example = fixture()
        example["rows"]["00700"].update(isin=None, supplementalOrdinaryShare=True)
        self.assertEqual(hk.verified_roster(example, now=NOW), {})
        example["hkexSupplement"] = {"url": hk.HKEX_SUPPLEMENT, "sha256": "c" * 64}
        self.assertEqual(set(hk.verified_roster(example, now=NOW)), {"0700"})
        example["hkexSupplement"]["url"] = hk.HKEX_SOURCE
        self.assertEqual(hk.verified_roster(example, now=NOW), {})

    def test_overlay_never_remaps_an_existing_non_hk_counter(self):
        entry = hk.verified_roster(fixture(), now=NOW)["0700"]
        wrong = {"venue": "KRX", "currency": "KRW", "timezone": "Asia/Seoul",
                 "name": "KEPT", "group": "韩国股票", "legacy": ["KEPTUSDT"]}
        registry, admitted = hk.overlay_registry({"0700": wrong}, {"0700": entry})
        self.assertEqual(registry, {"0700": wrong})
        self.assertEqual(admitted, {})
        original = tradfi.BASE_INSTRUMENTS["0700"]
        registry, admitted = hk.overlay_registry({"0700": original}, {"0700": entry})
        self.assertEqual(admitted["0700"]["legacy"], original["legacy"])
        self.assertEqual(admitted["0700"]["name"], original["name"])
        self.assertEqual(admitted["0700"]["exchangeCode"], "00700")

    def test_new_roster_does_not_enable_upstream_pricing(self):
        fixtures = {}
        for raw in ("00001", "00823", "07200"):
            fixtures.update(hk.verified_roster(fixture(raw), now=NOW))
        registry = {**tradfi.BASE_INSTRUMENTS, **fixtures}
        with patch.object(tradfi, "INSTRUMENTS", registry), \
                patch.object(finance_latest, "provider_snapshot") as provider:
            for symbol in fixtures:
                with self.subTest(symbol=symbol):
                    self.assertEqual(finance_latest.latest_data(symbol, "1d"), {"state": "unsupported"})
            provider.assert_not_called()

    def test_local_and_test_load_shared_root_without_flag_but_never_peer(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            name = "finance_binance_hk_roster.json"
            (root / name).write_text(json.dumps(binance_fixture("00700")), encoding="utf-8")
            for profile in ("local", "test", "peer-local", "peer-test"):
                with self.subTest(profile=profile):
                    options = dict(data_root=root / profile, profile=profile, https_host="", authorized=False)
                    roster, us = tradfi.local_rosters(**options)
                    self.assertEqual(set(roster), {"0700"} if profile in {"local", "test"} else set())
                    self.assertIsNone(us)
                    self.assertEqual(tradfi.local_rosters(**(options | {"https_host": "example.test"})),
                                     ({}, None))

    def test_checkout_data_root_wins_without_copying_profile_data(self):
        with TemporaryDirectory() as work:
            project = Path(work) / "checkout" / "data"
            root = Path(work) / "app" / "data"
            project.mkdir(parents=True)
            root.mkdir(parents=True)
            filename = "finance_binance_hk_roster.json"
            (project / filename).write_text(json.dumps(binance_fixture("00700")), encoding="utf-8")
            (root / filename).write_text(json.dumps(binance_fixture("00992")), encoding="utf-8")
            for profile in ("test", "local", "peer-test", "peer-local"):
                with self.subTest(profile=profile):
                    profile_dir = root / profile
                    options = dict(profile=profile, https_host="", project_data=project,
                                   data_root=profile_dir, authorized=False)
                    roster, _ = tradfi.local_rosters(**options)
                    self.assertEqual(set(roster), {"0700"} if profile in {"local", "test"} else set())
                    self.assertFalse(profile_dir.exists())

    def test_local_rosters_require_explicit_authorization_and_local_profile(self):
        with TemporaryDirectory() as work:
            options = {"data_root": Path(work), "authorized": True, "profile": "test", "https_host": ""}
            with patch.object(hk, "load_roster", return_value={"0700": "test"}) as loader, \
                    patch("portal.finance_us_roster.load_roster", return_value={"ABCD": "test"}) as us_loader:
                for rejected in ({"authorized": False}, {"profile": "peer-test"}, {"profile": "peer-local"},
                                 {"https_host": "example.test"}):
                    self.assertEqual(tradfi.local_rosters(**(options | rejected)), ({}, None))
                loader.assert_not_called()
                us_loader.assert_not_called()
                self.assertEqual(tradfi.local_rosters(**options), ({"0700": "test"}, {"ABCD": "test"}))
                loader.assert_called_once_with(Path(work, "finance_binance_hk_roster.json"))
                us_loader.assert_called_once_with(Path(work, "finance_binance_us_roster.json"))


def binance_fixture(*codes):
    payload = fixture()
    del payload["hkex"], payload["review"]
    payload["schema"] = 2
    payload["binance"]["rows"] = len(codes)
    payload["rows"] = {code: {"name": "Listing " + code, "currency": "HKD"} for code in codes}
    return payload


class BinanceOnlyHKRosterTests(SimpleTestCase):
    def test_keeps_exact_codes_without_exchange_cross_match_or_guessed_types(self):
        raw = ("00001", "00700", "02956", "02963", "07799", "10001")
        result = hk.verified_roster(binance_fixture(*raw), now=NOW)
        self.assertEqual(set(result), {"0001", "0700", "2956", "2963", "7799", "10001"})
        self.assertEqual({entry["exchangeCode"] for entry in result.values()}, set(raw))
        self.assertTrue(all(entry["group"] == "香港证券" for entry in result.values()))
        self.assertEqual(result["7799"]["name"], "Listing 07799")

    def test_typed_binance_snapshot_requires_locations_types_and_exact_counts(self):
        doc = binance_fixture("00700", "02800")
        doc.update(schema=3, scope=hk.DIRECTORY_SCOPE)
        doc["binance"].update(url=hk.MARKET_DIRECTORY, etfsUrl=hk.MARKET_ETFS,
                             counts={"stock": 1, "etf": 1})
        doc["rows"]["00700"]["type"] = "stock"
        doc["rows"]["02800"]["type"] = "etf"
        result = hk.verified_roster(doc, now=NOW)
        self.assertEqual(set(result), {"0700", "2800"})
        self.assertEqual([result[code]["group"] for code in ("0700", "2800")], ["港股", "ETF"])
        _, overlay = hk.overlay_registry(tradfi.BASE_INSTRUMENTS, result)
        self.assertEqual(overlay["0700"]["name"], "Listing 00700")
        self.assertNotIn("_classifiedSnapshot", overlay["0700"])
        for update in ({"etfsUrl": hk.MARKET_DIRECTORY}, {"counts": {"stock": 0, "etf": 2}},
                       {"counts": {"stock": True, "etf": 1}}):
            malformed = deepcopy(doc)
            malformed["binance"].update(update)
            self.assertEqual(hk.verified_roster(malformed, now=NOW), {})
        for kind in ("spot", "option", [], None):
            malformed = deepcopy(doc)
            malformed["rows"]["00700"]["type"] = kind
            self.assertEqual(hk.verified_roster(malformed, now=NOW), {})

    def test_one_bad_row_rejects_the_whole_binance_only_snapshot(self):
        cases = (
            ("currency", "CNY"), ("currency", None), ("name", " "), ("name", None),
            ("name", "TEST\u0001"), ("code", "80700"),
        )
        for key, value in cases:
            with self.subTest(key=key, value=value):
                document = binance_fixture("00001", "00700")
                document["rows"]["00700"][key] = value
                self.assertEqual(hk.verified_roster(document, now=NOW), {})
        for code in ("0700", "ＯＯ７００", "00000"):
            self.assertEqual(hk.verified_roster(binance_fixture("00001", code), now=NOW), {})
        document = binance_fixture("00001", "00700")
        self.assertEqual(hk.verified_roster({**document, "review": {"02956": "excluded"}}, now=NOW), {})
        document["binance"]["rows"] = 3
        self.assertEqual(hk.verified_roster(document, now=NOW), {})

    def test_file_reader_rejects_duplicate_json_keys_even_when_declared_count_matches(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "finance_binance_hk_roster.json"
            text = json.dumps(binance_fixture("00001"))
            path.write_text(text, encoding="utf-8")
            self.assertEqual(set(hk.load_roster(path)), {"0001"})
            path.write_text(text.replace('"00001": {', '"00001": {}, "00001": {'), encoding="utf-8")
            self.assertEqual(hk.load_roster(path), {})

    def test_known_types_bookmarks_and_cross_market_collision_are_preserved(self):
        codes = ("00700", "02800", "00001")
        source = hk.verified_roster(binance_fixture(*codes), now=NOW)
        their = {"name": "Other identity", "venue": "KRX", "currency": "KRW",
                 "timezone": "Asia/Seoul", "group": "韩国股票", "legacy": ["KEEP"]}
        base = {**tradfi.BASE_INSTRUMENTS, "0001": their}
        registry, admitted = hk.overlay_registry(base, source)
        self.assertEqual(set(admitted), {"0700", "2800"})
        self.assertIs(registry["0001"], their)
        self.assertEqual(admitted["0700"]["group"], "港股")
        self.assertEqual(admitted["2800"]["group"], "ETF")
        self.assertEqual(admitted["0700"]["legacy"], base["0700"]["legacy"])
        self.assertEqual(admitted["0700"]["name"], "Listing 00700")
        self.assertEqual(admitted["0700"]["exchangeCode"], "00700")


class HKDiscoveryTests(TestCase):
    def test_new_symbols_show_on_normal_market_route_without_assuming_chart_coverage(self):
        self.enterContext(self.settings(DEBUG=True))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        rows = {}
        for raw, (category, subcategory) in zip(("00001", "08162", "02800", "00823", "07200", "00133", "06228"),
                                               hk.HK_TYPES):
            document = fixture(raw)
            document["rows"][raw].update(category=category, subcategory=subcategory)
            rows.update(hk.verified_roster(document, now=NOW))
        rows.update(hk.verified_roster(fixture(), now=NOW))
        registry, confirmed = hk.overlay_registry(tradfi.BASE_INSTRUMENTS, rows)
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", registry))
        self.enterContext(patch.object(tradfi, "HK_ROSTER", confirmed))
        self.enterContext(patch.object(tradfi, "US_ROSTER_CODES", None))
        self.enterContext(patch.object(tradfi, "ALIASES", tradfi.ALIASES | {
            row["exchangeCode"]: code for code, row in confirmed.items() if row["exchangeCode"] != code
        }))
        page = self.client.get("/finance/?market=tradfi&region=hk&type=stock")
        self.assertEqual(page.status_code, 200)
        self.assertEqual([label for label, _, _ in page.context["directory_types"]], ["股票", "ETF"])
        self.assertNotContains(page, "币安已上架")
        self.assertEqual(page.context["original_aliases"]["00700"], "0700")
        self.assertEqual(page.context["original_aliases"]["HK0700USDT"], "0700")
        self.assertRedirects(self.client.get("/finance/market/tradfi/00001/"),
                             "/finance/market/tradfi/0001/", fetch_redirect_response=False)
        with patch.object(tradfi, "series_rows", return_value={}), patch.object(finance, "upstream_get") as fetch:
            result = self.client.get("/finance/api/v1/markets/?market=tradfi").json()
            catalog = result["catalog"]["data"]
            for symbol, type_ in (("0001", "stock"), ("8162", "stock"), ("2800", "etf"),
                                  ("0823", "reit"), ("7200", "leveraged_inverse_etp"),
                                  ("0133", "investment_company"), ("6228", "depositary_receipt")):
                self.assertEqual(catalog[symbol]["assetType"], type_)
                self.assertEqual(catalog[symbol]["exchangeCode"], symbol.zfill(5))
                self.assertIsNone(catalog[symbol]["coverage"])
            for code in ("2956", "005930", "00001", "83988", "TENCENTUSDT"):
                self.assertNotIn(code, catalog)
            payload = self.client.get("/finance/api/v1/market/tradfi/0001/?part=chart").json()
            self.assertEqual(payload["candles"]["state"], "unavailable")
            self.assertIsNone(payload["ticker"]["data"])
            fetch.assert_not_called()


    def test_binance_only_snapshot_drives_hk_discovery_at_normal_entry_without_prices(self):
        self.enterContext(self.settings(DEBUG=True))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        codes = ("00001", "00700", "02800", "02956", "02963", "07799")
        raw = hk.verified_roster(binance_fixture(*codes), now=NOW)
        registry, roster = hk.overlay_registry(tradfi.BASE_INSTRUMENTS, raw)
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", registry))
        self.enterContext(patch.object(tradfi, "HK_ROSTER", roster))
        self.enterContext(patch.object(tradfi, "US_ROSTER_CODES", None))
        self.enterContext(patch.object(tradfi, "ALIASES", tradfi.ALIASES | {
            row["exchangeCode"]: code for code, row in roster.items() if row["exchangeCode"] != code
        }))

        page = self.client.get("/finance/?market=tradfi&region=hk&type=stock")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["directory_region"], "hk")
        self.assertNotContains(page, "币安已上架")
        self.assertEqual(page.context["original_aliases"]["00700"], "0700")
        self.assertRedirects(self.client.get("/finance/market/tradfi/02956/"),
                             "/finance/market/tradfi/2956/", fetch_redirect_response=False)
        # Existing archive details stay available if Binance does not list them in this snapshot.
        self.assertEqual(self.client.get("/finance/market/tradfi/3033/").status_code, 200)
        with patch.object(tradfi, "series_rows", return_value={}), \
                patch.object(finance_latest, "provider_snapshot") as provider:
            result = self.client.get("/finance/api/v1/markets/?market=tradfi").json()
            catalog = result["catalog"]["data"]
            self.assertEqual({code for code, row in catalog.items() if row["venue"] == "HKEX"}, set(roster))
            self.assertIn("AAPL", catalog)
            self.assertEqual(catalog["2800"]["assetType"], "etf")
            self.assertEqual(catalog["0001"]["assetType"], "hk_security")
            self.assertEqual(result["catalog"]["coverage"], "hk_parameters")
            self.assertFalse(result["catalog"]["currentTradabilityVerified"])
            self.assertEqual(result["ticker"]["data"], {})
            self.assertFalse(tradfi.accepts_series("0001", {"kind": "reference", "unit": "HKD"}))
            chart = self.client.get("/finance/api/v1/market/tradfi/0001/?part=chart").json()
            self.assertEqual(chart["candles"]["state"], "unavailable")
            self.assertIsNone(chart["ticker"]["data"])
            latest = self.client.get("/finance/api/v1/market/tradfi/0001/?part=latest").json()
            self.assertEqual(latest, {"state": "unsupported"})
            provider.assert_not_called()
