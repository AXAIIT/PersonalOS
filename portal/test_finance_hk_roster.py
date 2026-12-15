from copy import deepcopy
from datetime import UTC, datetime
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
            ("currentTradabilityVerified", True), ("review", {"00700": "duplicate"}), ("schema", 2),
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

    def test_local_rosters_require_explicit_authorization_and_local_profile(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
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
        page = self.client.get("/finance/?market=tradfi")
        self.assertEqual(page.status_code, 200)
        self.assertTrue({"港股", "ETF", "REIT", "杠杆与反向 ETP", "投资公司", "存托凭证"}
                        <= set(page.context["asset_groups"]))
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
