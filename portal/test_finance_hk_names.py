from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from . import finance_hk_names, finance_tradfi as tradfi


SOURCE_URLS = {
    "en": "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx",
    "zh": "https://www.hkex.com.hk/chi/services/trading/securities/securitieslists/ListOfSecurities_c.xlsx",
    "issuers": "https://www3.hkexnews.hk/reports/dirsearch/dirlist/Documents/Director_List.xlsx",
}
SOURCE_FILES = {
    "en": "market-reference/hkex/ListOfSecurities_en-2026-12-22.xlsx",
    "zh": "market-reference/hkex/ListOfSecurities_zh-HK_2026-12-22.xlsx",
    "issuers": "market-reference/hkex/Director_List-2026-12-22.xlsx",
}
ROSTER = {
    "0005": {"name": "HSBC HOLDINGS", "group": "港股", "venue": "HKEX", "currency": "HKD",
             "timezone": "Asia/Hong_Kong", "exchangeCode": "00005"},
}
TEMP_ROSTER = {
    "2956": {"name": "BRIGHT FUTURE", "group": "港股", "venue": "HKEX", "currency": "HKD",
             "timezone": "Asia/Hong_Kong", "exchangeCode": "02956"},
}


class HongKongNameTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.project_data = self.root / "PersonalOS" / "data"
        self.files = {"en": b"official English HKEX list fixture", "zh": "官方中文名单测试".encode(),
                      "issuers": b"official HKEX current issuer names fixture"}
        for language, content in self.files.items():
            path = self.root / "PersonalOS" / SOURCE_FILES[language]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        temporary_evidence = finance_hk_names.MANUAL_ISSUER_SOURCES["02956"]
        self.temporary_file = self.root / "PersonalOS" / temporary_evidence["file"]
        self.temporary_file.parent.mkdir(parents=True, exist_ok=True)
        self.temporary_file.write_bytes(b"official HKEX parallel trading cessation notice fixture")
        payload = {
            "schema": 1,
            "sources": {language: {"url": SOURCE_URLS[language], "file": SOURCE_FILES[language],
                                   "sha256": sha256(content).hexdigest()}
                        for language, content in self.files.items()},
            "updatedAsOf": "2026-12-22",
            "workbookRowsRead": {"en": 17101, "zh": 17101},
            "join": "Exact five-digit HKEX code; English/Chinese ISINs cross-checked when both present; no fuzzy matching.",
            "displayConversion": "Traditional to Simplified using OpenCC t2s; exact HKEX Traditional source name retained.",
            "entries": {
                "00005": {"fullName": "HSBC HOLDINGS", "chineseName": "汇丰控股",
                          "sourceChineseName": "匯豐控股", "group": "港股", "isin": "GB0005405286",
                          "issuerFullName": "HSBC Holdings plc", "issuerChineseName": "汇丰控股有限公司",
                          "sourceIssuerChineseName": "滙豐控股有限公司", "issuerCode": "00005",
                          "issuerSourceUrl": SOURCE_URLS["issuers"],
                          "issuerSourceFile": SOURCE_FILES["issuers"],
                          "issuerSourceSha256": sha256(self.files["issuers"]).hexdigest()},
                "02956": {"fullName": "BRIGHT FUT-OLD", "chineseName": "辉煌明天（旧）",
                          "sourceChineseName": "輝煌明天（舊）", "group": "港股", "isin": "",
                          "issuerFullName": "Bright Future Technology Holdings Limited",
                          "issuerChineseName": "辉煌明天科技控股有限公司",
                          "sourceIssuerChineseName": "輝煌明天科技控股有限公司", "issuerCode": "01351",
                          "issuerSourceUrl": temporary_evidence["url"],
                          "issuerSourceFile": temporary_evidence["file"],
                          "issuerSourceSha256": sha256(self.temporary_file.read_bytes()).hexdigest()},
            },
            "unmatched": [],
        }
        self.labels_file = self.project_data / finance_hk_names.LABEL_FILE
        self.labels_file.parent.mkdir(parents=True, exist_ok=True)
        self.labels_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.enterContext(self.settings(PROFILE="test", HTTPS_HOST="", TRADFI_PROJECT_DATA=self.project_data))

    def test_verified_hkex_name_maps_by_exact_listing_code_and_keeps_full_name_for_detail(self):
        labels = finance_hk_names.load_labels()
        self.assertEqual(set(labels), {"00005", "02956"})
        detail = finance_hk_names.metadata("0005", ROSTER["0005"], roster=ROSTER, labels=labels)
        self.assertEqual(detail["fullName"], "HSBC Holdings plc")
        self.assertEqual(detail["shortName"], "HSBC HOLDINGS")
        self.assertEqual(detail["chineseName"], "汇丰控股有限公司")
        self.assertEqual(detail["sourceChineseName"], "匯豐控股")
        self.assertEqual(detail["displayName"], "汇丰控股")
        self.assertEqual(detail["fullNameLabel"], "上市公司英文全称")
        self.assertEqual(detail["chineseNameLabel"], "公司中文全称")
        self.assertEqual(detail["chineseNameSourceUrl"], SOURCE_URLS["issuers"])

    def test_market_catalog_returns_code_and_chinese_name_for_hong_kong_rows(self):
        labels = finance_hk_names.load_labels()
        with (patch.object(tradfi, "HK_ROSTER", ROSTER),
              patch.object(tradfi, "INSTRUMENTS", ROSTER),
              patch.object(tradfi, "visible_catalog", return_value=ROSTER),
              patch.object(tradfi, "preview_series", return_value={}),
              patch.object(tradfi, "directory_order", return_value={"0005": {"rank": 1}}),
              patch.object(tradfi.finance_hk_names, "load_labels", return_value=labels),
              patch.object(tradfi.finance_us_labels, "release_labels", return_value={})):
            response = tradfi.market_data(catalog_only=True, release_preview=True)

        row = response["catalog"]["data"]["0005"]
        self.assertEqual(row["displayName"], "汇丰控股")
        self.assertEqual(row["fullName"], "HSBC Holdings plc")
        self.assertEqual(row["shortName"], "HSBC HOLDINGS")
        self.assertEqual(row["chineseName"], "汇丰控股有限公司")

    def test_temporary_counter_uses_verified_issuer_and_keeps_its_own_security_name(self):
        labels = finance_hk_names.load_labels()
        result = finance_hk_names.metadata("2956", TEMP_ROSTER["2956"], roster=TEMP_ROSTER, labels=labels)
        self.assertEqual(result["fullName"], "Bright Future Technology Holdings Limited")
        self.assertEqual(result["shortName"], "BRIGHT FUT-OLD")
        self.assertEqual(result["chineseName"], "辉煌明天科技控股有限公司")
        self.assertEqual(result["displayName"], "辉煌明天（旧）")
        self.assertEqual(result["fullNameLabel"], "上市公司英文全称")

    def test_wrong_code_or_security_identity_never_borrows_a_chinese_name(self):
        labels = finance_hk_names.load_labels()
        wrong_code = dict(ROSTER["0005"], exchangeCode="00006")
        self.assertEqual(finance_hk_names.metadata("0005", wrong_code, roster=ROSTER, labels=labels)["displayName"], "")
        wrong_market = dict(ROSTER["0005"], currency="USD")
        self.assertEqual(finance_hk_names.metadata("0005", wrong_market, roster=ROSTER, labels=labels), {})
        self.assertEqual(finance_hk_names.metadata("0005", ROSTER["0005"], roster={}, labels=labels)["displayName"], "")

    def test_missing_legal_chinese_name_uses_only_the_official_hkex_security_name(self):
        labels = {"00005": {**finance_hk_names.load_labels()["00005"],
                            "issuerChineseName": "", "sourceIssuerChineseName": ""}}
        result = finance_hk_names.metadata("0005", ROSTER["0005"], roster=ROSTER, labels=labels)
        self.assertEqual(result["displayName"], "汇丰控股")
        self.assertEqual(result["fullName"], "HSBC Holdings plc")
        self.assertEqual(result["chineseName"], "汇丰控股")
        self.assertEqual(result["chineseNameLabel"], "港交所中文证券名")
        self.assertEqual(result["chineseNameType"], "中文名")

    def test_english_only_official_hkex_security_name_is_used_without_a_fake_translation(self):
        source = finance_hk_names.load_labels()["00005"]
        labels = {"00005": {**source, "chineseName": "", "sourceChineseName": ""}}
        result = finance_hk_names.metadata("0005", ROSTER["0005"], roster=ROSTER, labels=labels)
        self.assertEqual(result["displayName"], "汇丰控股有限公司")
        self.assertEqual(result["displayNameType"], "中文名")
        english_only = {"00005": {**source, "chineseName": "", "sourceChineseName": "",
                                  "issuerChineseName": "", "sourceIssuerChineseName": ""}}
        result = finance_hk_names.metadata("0005", ROSTER["0005"], roster=ROSTER, labels=english_only)
        self.assertEqual(result["displayName"], "HSBC HOLDINGS")
        self.assertEqual(result["displayNameType"], "港交所英文证券名")

    def test_snapshot_requires_both_pinned_hkex_source_files(self):
        self.assertIn("00005", finance_hk_names.load_labels())
        (self.root / "PersonalOS" / SOURCE_FILES["zh"]).write_bytes(b"changed source")
        self.assertEqual(finance_hk_names.load_labels(), {})

    def test_snapshot_requires_the_pinned_issuer_name_source(self):
        self.assertIn("00005", finance_hk_names.load_labels())
        (self.root / "PersonalOS" / SOURCE_FILES["issuers"]).write_bytes(b"changed source")
        self.assertEqual(finance_hk_names.load_labels(), {})

    def test_source_loader_is_disabled_for_sync_profiles_and_public_https(self):
        with self.settings(PROFILE="peer-test"):
            self.assertEqual(finance_hk_names.load_labels(), {})
        with self.settings(HTTPS_HOST="example.org"):
            self.assertEqual(finance_hk_names.load_labels(), {})
