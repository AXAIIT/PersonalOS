import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from . import finance, finance_tradfi as tradfi, finance_us_labels as labels
from .finance_us_names import metadata, short_name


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

    def test_english_only_stock_and_etf_names_are_searchable_but_not_display_names(self):
        for code, full, short, group in (
            ("EXAMPLE", "Example Inc. - Common Stock", "Example", "美股"),
            ("TESTETF", "Example Daily Semiconductor Bear 3X Exchange-Traded Fund",
             "Example Daily Semiconductor Bear 3X ETF", "ETF"),
        ):
            with self.subTest(code=code):
                self.assertEqual(metadata(code, us_entry(full, group)), {
                    "fullName": full, "shortName": short, "chineseName": "", "displayName": "",
                })

    def test_reviewed_labels_require_the_exact_security_not_just_its_code(self):
        self.assertIn("AACI", labels.REVIEWED)
        for name in (AACI_FULL, AACI_FULL.upper(), AACI_FULL.replace(" ", "   ")):
            result = metadata("AACI", us_entry(name))
            self.assertEqual(result["displayName"], "阿马达收购三期A类")
            self.assertEqual(result["chineseNameType"], "译名")
            self.assertEqual(result["fullName"], name)
        for symbol, row in (
            ("OTHER", us_entry(AACI_FULL)), ("AACI", us_entry(AACI_FULL, venue="NYSE")),
            ("AACI", us_entry(AACI_FULL, group="ETF")), ("AACI", us_entry("New Issuer Common Stock")),
            ("AACI", us_entry(AACI_FULL.replace("III", "II"))), ("AACI", us_entry(AACI_FULL.replace("Class A", "Class B"))),
        ):
            self.assertEqual(metadata(symbol, row)["displayName"], "")
        self.assertEqual(metadata("AACI", dict(us_entry(AACI_FULL), currency="HKD")), {})

    def test_known_bundled_alias_does_not_follow_recycled_code_within_the_same_venue(self):
        old = tradfi.BASE_INSTRUMENTS["AAPL"]
        updated = us_entry("Different Company - Common Stock")
        result = metadata("AAPL", old, bundled=old, roster={"AAPL": updated})
        self.assertEqual(result["name"], updated["name"])
        self.assertEqual(result["displayName"], "")
        self.assertEqual(metadata("AAPL", old, bundled=old)["displayName"], "苹果")
        self.assertEqual(old["name"], "苹果")

    def test_old_english_brand_cannot_become_the_new_issuers_short_name(self):
        old = tradfi.BASE_INSTRUMENTS["SPCX"]
        current = dict(old, name="Space Exploration Technologies Corp. - Class A Common Stock")
        self.assertEqual(metadata("SPCX", old, bundled=old, roster={"SPCX": current})["shortName"], "SpaceX")
        changed = dict(old, name="Another Issuer Common Stock")
        names = metadata("SPCX", old, bundled=old, roster={"SPCX": changed})
        self.assertEqual(names["shortName"], "Another Issuer")
        self.assertEqual(names["name"], changed["name"])
        self.assertEqual(names["chineseName"], "")

    def test_malformed_document_is_ignored_in_full(self):
        valid = ["AACI", "NASDAQ", "美股", AACI_FULL, "本机名称", "中文名", "https://example.org/abc"]
        self.assertEqual(set(labels.index_labels([valid])), {"AACI"})
        for position, replacement in (
            (0, "aaci"), (1, "HKEX"), (2, "商品"), (3, ""), (4, "English only"), (4, "中<文>"),
            (4, "不\n可"), (4, "中" * 65), (5, "未知"), (6, "javascript:void(0)"),
            (6, "http://example.org"), (6, "https://user:pass@example.org"), (6, "https://[invalid"),
        ):
            changed = valid.copy()
            changed[position] = replacement
            self.assertEqual(labels.index_labels([changed]), {})
        for rows in ([valid, valid], [valid, valid[:6]], None, {}, ["not a row"], [[None] * 7]):
            self.assertEqual(labels.index_labels(rows), {})
        with TemporaryDirectory() as root:
            file = Path(root, labels.LABEL_FILE)
            self.assertEqual(labels.load_labels(file), {})
            file.write_text("not json")
            self.assertEqual(labels.load_labels(file), {})

    def test_display_keeps_the_whole_existing_chinese_name(self):
        chinese = "测试基金超长中文名但不会裁剪" * 5
        source = us_entry("Example Fund ETF", "ETF")
        bundled = us_entry(chinese, "ETF")
        names = metadata("TESTETF", bundled, bundled=bundled, roster={"TESTETF": source})
        self.assertEqual(names["chineseName"], chinese)
        self.assertEqual(names["displayName"], chinese)
        self.assertEqual(names["fullName"], source["name"])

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
        with patch.object(labels, "REVIEWED", labels.index_labels([
            ["CL", "NYSE", "美股", merged_stock["name"], "高露洁棕榄", "中文名", "https://example.org/CL"]
        ])):
            result = metadata("XNYS.CL", merged_stock, bundled=old_commodity, roster={"CL": merged_stock})
            self.assertEqual(result["chineseName"], "高露洁棕榄")
            self.assertEqual(metadata("CL", old_commodity, bundled=old_commodity), {})
        same_code_other_venue = us_entry("Unrelated Issuer", venue="NYSE")
        self.assertEqual(metadata("AACI", us_entry(AACI_FULL), roster={"AACI": same_code_other_venue})["fullName"],
                         AACI_FULL)
        self.assertEqual(metadata("0700", tradfi.BASE_INSTRUMENTS["0700"]), {})
        self.assertEqual(metadata("005930", tradfi.BASE_INSTRUMENTS["005930"]), {})


class USSecurityNameIntegrationTests(TestCase):
    def assert_same_instrument(self, row, pair):
        # Default order ranks belong to the directory, not the instrument.
        listing = dict(row)
        self.assertGreater(listing.pop("defaultRank"), 0)
        self.assertIn(listing.pop("defaultRankSource"), ("binance_snapshot", "local_catalog"))
        self.assertEqual(listing, pair)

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
        for security, code, display, short, chinese in (
            ("stock", "AACI", "阿马达收购三期A类", "Armada Acquisition III", "阿马达收购三期A类"),
            ("stock", "AAOI", "应用光电", "Applied Optoelectronics", "应用光电"),
            ("etf", "QQQ", "纳斯达克 100 ETF", "Invesco QQQ", "纳斯达克 100 ETF"),
            ("etf", "RSP", "景顺标普500等权ETF", "Invesco S&P 500 Equal Weight ETF", "景顺标普500等权ETF"),
        ):
            with self.subTest(code=code):
                listing = self.client.get("/finance/api/v1/markets/",
                    {"market": "tradfi", "region": "us", "type": security, "catalog": "1"}).json()
                row = listing["catalog"]["data"][code]
                pair = self.client.get(f"/finance/api/v1/market/tradfi/{code}/?part=chart").json()["pair"]
                self.assert_same_instrument(row, pair)
                self.assertEqual(row["symbol"], code)
                self.assertEqual(row["base"], code)
                self.assertEqual(row["name"], tradfi.INSTRUMENTS[code]["name"])
                self.assertEqual((row["displayName"], row["shortName"], row["chineseName"]), (display, short, chinese))
                self.assertTrue(row["fullName"])

    def test_details_render_name_fields_without_requiring_quote_or_js(self):
        detail = self.client.get("/finance/market/tradfi/AACI/")
        for text in ("原始全名", "简称", "中文参考译名", AACI_FULL, "Armada Acquisition III", "阿马达收购三期A类"):
            self.assertContains(detail, text)
        self.assertNotContains(detail, "原文依据")
        etf = self.client.get("/finance/market/tradfi/QQQ/")
        for text in ("原始全名", "简称", "中文名", "Invesco QQQ Trust, Series 1", "Invesco QQQ", "纳斯达克 100 ETF"):
            self.assertContains(etf, text)
        for target in ("/finance/?market=tradfi", "/finance/market/spot/BTCUSDT/"):
            self.assertNotContains(self.client.get(target), "data-instrument-names")
        hong_kong = self.client.get("/finance/market/tradfi/0700/")
        self.assertContains(hong_kong, "data-instrument-names")
        self.assertContains(hong_kong, "原始全名")

    def test_hong_kong_detail_renders_verified_full_issuer_names_separately_from_security_name(self):
        names = {
            "fullName": "Tencent Holdings Limited", "shortName": "TENCENT",
            "chineseName": "腾讯控股有限公司", "displayName": "腾讯控股",
            "fullNameLabel": "上市公司英文全称", "chineseNameLabel": "公司中文全称",
        }
        with patch.object(tradfi, "instrument_names", return_value=names):
            response = self.client.get("/finance/market/tradfi/0700/")
        for text in ("上市公司英文全称", "Tencent Holdings Limited", "简称", "TENCENT", "公司中文全称", "腾讯控股有限公司"):
            self.assertContains(response, text)
        self.assertNotContains(response, "腾讯控股（腾讯控股）")

    def test_optional_labels_are_loopback_owner_only_in_list_chart_and_details(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(self.settings(PROFILE="test", HTTPS_HOST="", TRADFI_PROJECT_DATA=root, DATA_ROOT=root))
        private = [["AACI", "NASDAQ", "美股", AACI_FULL, "本机测试别名", "中文名", "https://example.org/private"]]
        (root / labels.LABEL_FILE).write_text(json.dumps(private), encoding="utf-8")
        paths = ("/finance/api/v1/markets/?market=tradfi&region=us&type=stock&catalog=1",
                 "/finance/api/v1/market/tradfi/AACI/?part=chart", "/finance/market/tradfi/AACI/")

        def check(allowed, **kwargs):
            listing, chart, page = [self.client.get(path, HTTP_HOST="localhost", **kwargs) for path in paths]
            row = listing.json()["catalog"]["data"]["AACI"]
            self.assert_same_instrument(row, chart.json()["pair"])
            self.assertEqual(row["displayName"], "本机测试别名" if allowed else "阿马达收购三期A类")
            self.assertEqual(row["chineseNameSource"], "本机补录" if allowed else "项目收录")
            self.assertContains(page, row["displayName"])
            for response in listing, chart, page:
                self.assertIn("no-store", response["Cache-Control"])
            for response in listing, chart:
                self.assertEqual(b"https://example.org/private" in response.content, allowed)
            self.assertNotContains(page, "https://example.org/private")

        check(False)
        self.client.force_login(get_user_model().objects.create_superuser("local-reader"))
        check(True)
        check(False, HTTP_X_FORWARDED_FOR="127.0.0.1")
        check(False, REMOTE_ADDR="192.0.2.10")
        with self.settings(PROFILE="peer-test"):
            check(False)
        with self.settings(HTTPS_HOST="example.org"):
            check(False)
        self.client.logout()
        check(False)

    def test_hong_kong_catalog_without_local_hkex_snapshot_has_no_invented_chinese_name(self):
        pair = self.client.get("/finance/api/v1/markets/",
            {"market": "tradfi", "region": "hk", "type": "stock", "catalog": "1"}).json()["catalog"]["data"]["0700"]
        self.assertEqual(pair["name"], tradfi.BASE_INSTRUMENTS["0700"]["name"])
        self.assertEqual(pair["displayName"], "")
        self.assertEqual(pair["chineseName"], "")
        self.assertEqual(pair["fullName"], "")
