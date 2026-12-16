from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from . import finance, finance_tradfi as tradfi
from .finance_us_names import LIST_WIDTH, compact_name, metadata, short_name


def us_entry(name, group="美股", venue="NASDAQ"):
    return {"name": name, "group": group, "venue": venue, "currency": "USD", "timezone": "America/New_York"}


AACI_FULL = "Armada Acquisition Corp. III - Class A Ordinary Share"


class USSecurityNameUnitTests(SimpleTestCase):
    def test_stock_name_only_removes_known_suffixes(self):
        self.assertEqual(short_name(AACI_FULL, False), "Armada Acquisition III")
        self.assertEqual(short_name("CAVA Group, Inc. Common Stock", False), "CAVA Group")
        self.assertEqual(
            short_name("Two Words, Inc. - American Depositary Shares, each representing one share", False),
            "Two Words",
        )
        self.assertEqual(short_name("First Bancorp", False), "First Bancorp")
        self.assertEqual(short_name("Issuer Class A Preferred Stock", False), "Issuer Class A Preferred Stock")

    def test_etf_short_name_preserves_series_and_investment_direction(self):
        self.assertEqual(short_name("Invesco QQQ Trust, Series 1", True), "Invesco QQQ")
        self.assertEqual(
            short_name("Example Daily Semiconductor Bear 3X Exchange-Traded Fund", True),
            "Example Daily Semiconductor Bear 3X ETF",
        )
        self.assertEqual(
            short_name("Issuer S&P 500 Equal Weight ETF", True), "Issuer S&P 500 Equal Weight ETF"
        )
        self.assertEqual(
            short_name("Issuer Short-Term Inflation-Protected Securities Index Fund ETF Shares", True),
            "Issuer Short-Term Inflation-Protected Securities Index Fund ETF",
        )

    def test_long_display_names_are_bounded_but_details_are_not_clipped(self):
        long_name = "Direxion Daily Robotics, Artificial Intelligence & Automation Index Bull 2X ETF"
        name = metadata("UBOT", us_entry(long_name, "ETF"))
        self.assertIn("…", name["displayName"])
        self.assertLessEqual(len(name["displayName"]), LIST_WIDTH)
        self.assertEqual(name["fullName"], long_name)
        self.assertEqual(name["shortName"], long_name)
        self.assertEqual(compact_name("应用光电"), "应用光电")
        self.assertLessEqual(len(compact_name("长" * 60)), LIST_WIDTH // 2 + 1)

    def test_shared_etf_names_keep_the_underlying_and_direction(self):
        for underlying, suffix in (("AVGO", "2X Long AVGO ETF"), ("HIMS", "2X Long HIMS ETF"),
                                   ("HOOD", "2X Short HOOD ETF")):
            full = "Defiance Daily Target " + suffix
            name = metadata(underlying, us_entry(full, "ETF"))
            self.assertTrue(name["displayName"].startswith("Defiance "))
            self.assertLessEqual(len(name["displayName"]), LIST_WIDTH)
            self.assertTrue(name["displayName"].endswith(suffix.removesuffix(" ETF")))
            self.assertEqual(name["shortName"], full)
            self.assertEqual(name["fullName"], full)
        label = compact_name("Vanguard Short-Term Inflation-Protected Securities Index Fund ETF", True)
        self.assertTrue(label.startswith("Vanguard … "))
        self.assertTrue(label.endswith("Index Fund"))
        self.assertLessEqual(len(label), LIST_WIDTH)

    def test_offline_bundled_aliases_do_not_become_fake_full_names(self):
        aaoi = tradfi.BASE_INSTRUMENTS["AAOI"]
        self.assertEqual(metadata("AAOI", aaoi, bundled=aaoi), {
            "fullName": "Applied Optoelectronics, Inc. - Common Stock",
            "shortName": "Applied Optoelectronics",
            "chineseName": "应用光电",
            "displayName": "应用光电",
        })
        local_alias = us_entry("示例公司")
        self.assertEqual(metadata("ABC", local_alias, bundled=local_alias), {
            "fullName": "", "shortName": "", "chineseName": "示例公司", "displayName": "示例公司",
        })

    def test_different_market_rows_and_ticker_collisions_do_not_supply_names(self):
        old_commodity = tradfi.BASE_INSTRUMENTS["CL"]
        merged_stock = {**us_entry("Colgate-Palmolive Company Common Stock", venue="NYSE"),
                        "displaySymbol": "CL"}
        self.assertEqual(metadata("CL", old_commodity, bundled=old_commodity, roster={"CL": merged_stock}), {})
        self.assertEqual(metadata("XNYS.CL", merged_stock, bundled=old_commodity,
                                  roster={"CL": merged_stock})["chineseName"], "")
        same_code_other_venue = us_entry("Unrelated Issuer", venue="NYSE")
        self.assertEqual(metadata("AACI", us_entry(AACI_FULL), roster={"AACI": same_code_other_venue})["fullName"],
                         AACI_FULL)
        self.assertEqual(metadata("0700", tradfi.BASE_INSTRUMENTS["0700"]), {})
        self.assertEqual(metadata("005930", tradfi.BASE_INSTRUMENTS["005930"]), {})


class USSecurityNameIntegrationTests(TestCase):
    def setUp(self):
        self.enterContext(self.settings(DEBUG=True))
        self.enterContext(patch.object(finance, "enabled", return_value=True))
        records = {
            "AACI": us_entry(AACI_FULL),
            "AAOI": tradfi.BASE_INSTRUMENTS["AAOI"],
            "QQQ": tradfi.BASE_INSTRUMENTS["QQQ"],
            "RSP": us_entry("Invesco S&P 500 Equal Weight ETF", "ETF", "NYSE Arca"),
            "0700": tradfi.BASE_INSTRUMENTS["0700"],
        }
        self.enterContext(patch.object(tradfi, "INSTRUMENTS", records))
        self.enterContext(patch.object(tradfi, "visible_catalog", return_value=records))
        self.enterContext(patch.object(tradfi, "series_rows", return_value={}))
        self.enterContext(patch.object(tradfi, "_US_INPUT", {
            "AACI": records["AACI"],
            "AAOI": us_entry("Applied Optoelectronics, Inc. - Common Stock"),
            "QQQ": us_entry("Invesco QQQ Trust, Series 1", "ETF"),
            "RSP": records["RSP"],
        }))

    def test_list_and_chart_keep_full_short_and_chinese_names_without_changing_identity(self):
        for security, code, compact, short, chinese in (
            ("stock", "AACI", "Armada Acquisition III", "Armada Acquisition III", ""),
            ("stock", "AAOI", "应用光电", "Applied Optoelectronics", "应用光电"),
            ("etf", "QQQ", "纳斯达克 100 ETF", "Invesco QQQ", "纳斯达克 100 ETF"),
            ("etf", "RSP", "Invesco S&P 500 Equal Weight ETF", "Invesco S&P 500 Equal Weight ETF", ""),
        ):
            with self.subTest(code=code):
                listing = self.client.get("/finance/api/v1/markets/",
                    {"market": "tradfi", "region": "us", "type": security, "catalog": "1"}).json()
                row = listing["catalog"]["data"][code]
                pair = self.client.get(f"/finance/api/v1/market/tradfi/{code}/?part=chart").json()["pair"]
                self.assertEqual(row, pair)
                self.assertEqual(row["symbol"], code)
                self.assertEqual(row["base"], code)
                self.assertEqual(row["name"], tradfi.INSTRUMENTS[code]["name"])
                self.assertEqual((row["displayName"], row["shortName"], row["chineseName"]), (compact, short, chinese))
                self.assertTrue(row["fullName"])

    def test_details_render_name_fields_without_requiring_quote_or_js(self):
        detail = self.client.get("/finance/market/tradfi/AACI/")
        for text in ("原始全名", "简称", "中文名", AACI_FULL, "Armada Acquisition III", "暂无可靠来源"):
            self.assertContains(detail, text)
        etf = self.client.get("/finance/market/tradfi/QQQ/")
        for text in ("原始全名", "简称", "中文名", "Invesco QQQ Trust, Series 1", "Invesco QQQ", "纳斯达克 100 ETF"):
            self.assertContains(etf, text)
        for target in ("/finance/?market=tradfi", "/finance/market/tradfi/0700/", "/finance/market/spot/BTCUSDT/"):
            self.assertNotContains(self.client.get(target), "data-instrument-names")

    def test_hong_kong_catalog_keeps_its_prior_name_payload(self):
        pair = self.client.get("/finance/api/v1/markets/",
            {"market": "tradfi", "region": "hk", "type": "stock", "catalog": "1"}).json()["catalog"]["data"]["0700"]
        self.assertEqual(pair["name"], tradfi.BASE_INSTRUMENTS["0700"]["name"])
        self.assertNotIn("displayName", pair)
        self.assertNotIn("fullName", pair)
