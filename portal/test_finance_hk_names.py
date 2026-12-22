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
}
SOURCE_FILES = {
    "en": "market-reference/hkex/ListOfSecurities_en-2026-12-22.xlsx",
    "zh": "market-reference/hkex/ListOfSecurities_zh-HK_2026-12-22.xlsx",
}
ROSTER = {
    "0005": {"name": "HSBC HOLDINGS", "group": "港股", "venue": "HKEX", "currency": "HKD",
             "timezone": "Asia/Hong_Kong", "exchangeCode": "00005"},
}


class HongKongNameTests(SimpleTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.project_data = self.root / "PersonalOS" / "data"
        self.files = {"en": b"official English HKEX list fixture", "zh": "官方中文名单测试".encode()}
        for language, content in self.files.items():
            path = self.root / "PersonalOS" / SOURCE_FILES[language]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        payload = {
            "schema": 1,
            "sources": {language: {"url": SOURCE_URLS[language], "file": SOURCE_FILES[language],
                                   "sha256": sha256(content).hexdigest()}
                        for language, content in self.files.items()},
            "updatedAsOf": "2026-12-22",
            "workbookRowsRead": {"en": 17101, "zh": 17101},
            "join": "Exact five-digit HKEX code; English/Chinese ISINs cross-checked when both present; no fuzzy matching.",
            "displayConversion": "Traditional to Simplified using OpenCC t2s; exact HKEX Traditional source name retained.",
            "entries": {"00005": {"fullName": "HSBC HOLDINGS", "chineseName": "汇丰控股",
                                   "sourceChineseName": "匯豐控股", "group": "港股", "isin": "GB0005405286"}},
            "unmatched": [],
        }
        self.labels_file = self.project_data / finance_hk_names.LABEL_FILE
        self.labels_file.parent.mkdir(parents=True, exist_ok=True)
        self.labels_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.enterContext(self.settings(PROFILE="test", HTTPS_HOST="", TRADFI_PROJECT_DATA=self.project_data))

    def test_verified_hkex_name_maps_by_exact_listing_code_and_keeps_full_name_for_detail(self):
        labels = finance_hk_names.load_labels()
        self.assertEqual(set(labels), {"00005"})
        detail = finance_hk_names.metadata("0005", ROSTER["0005"], roster=ROSTER, labels=labels)
        self.assertEqual(detail["fullName"], "HSBC HOLDINGS")
        self.assertEqual(detail["shortName"], "HSBC HOLDINGS")
        self.assertEqual(detail["chineseName"], "汇丰控股")
        self.assertEqual(detail["sourceChineseName"], "匯豐控股")
        self.assertEqual(detail["displayName"], "汇丰控股")
        self.assertEqual(detail["chineseNameSourceUrl"], SOURCE_URLS["zh"])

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
        self.assertEqual(row["fullName"], "HSBC HOLDINGS")
        self.assertEqual(row["chineseName"], "汇丰控股")

    def test_wrong_code_or_security_identity_never_borrows_a_chinese_name(self):
        labels = finance_hk_names.load_labels()
        wrong_code = dict(ROSTER["0005"], exchangeCode="00006")
        self.assertEqual(finance_hk_names.metadata("0005", wrong_code, roster=ROSTER, labels=labels)["displayName"], "")
        wrong_market = dict(ROSTER["0005"], currency="USD")
        self.assertEqual(finance_hk_names.metadata("0005", wrong_market, roster=ROSTER, labels=labels), {})
        self.assertEqual(finance_hk_names.metadata("0005", ROSTER["0005"], roster={}, labels=labels)["displayName"], "")

    def test_missing_chinese_name_falls_back_to_code_without_inventing_a_translation(self):
        labels = {"00005": {**finance_hk_names.load_labels()["00005"], "chineseName": ""}}
        result = finance_hk_names.metadata("0005", ROSTER["0005"], roster=ROSTER, labels=labels)
        self.assertEqual(result["displayName"], "")
        self.assertEqual(result["fullName"], "HSBC HOLDINGS")
        self.assertNotIn("chineseNameType", result)

    def test_snapshot_requires_both_pinned_hkex_source_files(self):
        self.assertIn("00005", finance_hk_names.load_labels())
        (self.root / "PersonalOS" / SOURCE_FILES["zh"]).write_bytes(b"changed source")
        self.assertEqual(finance_hk_names.load_labels(), {})

    def test_source_loader_is_disabled_for_sync_profiles_and_public_https(self):
        with self.settings(PROFILE="peer-test"):
            self.assertEqual(finance_hk_names.load_labels(), {})
        with self.settings(HTTPS_HOST="example.org"):
            self.assertEqual(finance_hk_names.load_labels(), {})
