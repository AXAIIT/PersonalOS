"""Build the local Hong Kong name snapshot from pinned HKEX workbooks.

Build-time helper dependencies: openpyxl and opencc-python-reimplemented.
Source workbooks, evidence and generated JSON stay under data/PersonalOS/.
"""

import json
from hashlib import sha256
from pathlib import Path

from opencc import OpenCC
from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "PersonalOS"
SNAPSHOT = DATA / "data" / "finance_hk_labels.json"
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
MANUAL_ISSUER_SOURCES = {
    "01821": ("01821", "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1030/2026103000207.pdf",
              "market-reference/hkex/issuer-name-evidence/01821-ctg-hkm-listing-document.pdf",
              "CTG Hongkong and Macao Culture and Tourism Holding Limited", "中旅港澳文旅控股有限公司"),
    "02953": ("01351", "https://www.hkex.com.hk/chi/market/sec_tradinfo/tradarng/tradarng_news/premonth/c2953i_261112.htm",
              "market-reference/hkex/issuer-name-evidence/02953-bright-future-rights-zh-HK.htm", None, None),
    "02956": ("01351", "https://www.hkex.com.hk/chi/market/sec_tradinfo/tradarng/tradarng_news/currentmonth/c2956p_261202.htm",
              "market-reference/hkex/issuer-name-evidence/02956-bright-future-old-shares-zh-HK.htm", None, None),
    "02963": ("01440", "https://www.hkex.com.hk/chi/market/sec_tradinfo/tradarng/tradarng_news/currentmonth/c2963i_261203.htm",
              "market-reference/hkex/issuer-name-evidence/02963-star-shine-old-shares-zh-HK.htm", None, None),
    "06880": ("06880", "https://www.csrc.gov.cn/csrc/c105984/c7487642/content.shtml",
              "market-reference/hkex/issuer-name-evidence/06880-momenta-issuer-zh.html", None, "梦腾智驾环球有限公司"),
}
TEMPORARY_SECURITIES = {
    "02953": {"fullName": "BRIGHT FUT RTS", "chineseName": "辉煌明天股权",
              "sourceChineseName": "輝煌明天股權", "group": "港股", "isin": ""},
    "02956": {"fullName": "BRIGHT FUT-OLD", "chineseName": "辉煌明天（旧）",
              "sourceChineseName": "輝煌明天（舊）", "group": "港股", "isin": ""},
}


def digest(path):
    result = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def code(value):
    value = str(value or "").strip()
    if value.endswith(".0"):
        value = value[:-2]
    if not value.isdigit() or len(value) > 5:
        return ""
    return value.zfill(5)


def issuer_rows(path, convert):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["Director List"]
        sheet.reset_dimensions()
        records = {}
        for index, row in enumerate(sheet.iter_rows(values_only=True), 1):
            if index == 1 or not row or len(row) < 5 or row[4] != "Current":
                continue
            stock_code = code(row[0])
            english, traditional = str(row[1] or "").strip(), str(row[2] or "").strip()
            if not stock_code or not english:
                continue
            if not any("\u3400" <= char <= "\u9fff" for char in traditional):
                traditional = ""
            record = (english, traditional, convert.convert(traditional) if traditional else "")
            if stock_code in records and records[stock_code] != record:
                raise ValueError(f"Conflicting current issuer names for HKEX code {stock_code}")
            records[stock_code] = record
        return records
    finally:
        workbook.close()


def manual_source(code_value):
    issuer_code, url, relative, _, _ = MANUAL_ISSUER_SOURCES[code_value]
    path = DATA / Path(relative)
    if not path.is_file():
        raise FileNotFoundError(path)
    return issuer_code, url, relative, digest(path)


def main():
    payload = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    source_info = {}
    for key, relative in SOURCE_FILES.items():
        path = DATA / Path(relative)
        if not path.is_file():
            raise FileNotFoundError(path)
        source_info[key] = {"url": SOURCE_URLS[key], "file": relative, "sha256": digest(path)}
    convert = OpenCC("t2s")
    issuers = issuer_rows(DATA / Path(SOURCE_FILES["issuers"]), convert)

    for code_value, row in payload["entries"].items():
        issuer_code, issuer_url, issuer_file = code_value, SOURCE_URLS["issuers"], SOURCE_FILES["issuers"]
        issuer_override = MANUAL_ISSUER_SOURCES.get(code_value)
        if issuer_override:
            issuer_code, issuer_url, issuer_file, manual_english, manual_traditional = issuer_override
            if manual_english:
                record = (manual_english, manual_traditional, convert.convert(manual_traditional))
            else:
                record = issuers.get(issuer_code)
                if record and manual_traditional:
                    record = (record[0], manual_traditional, convert.convert(manual_traditional))
        else:
            record = issuers.get(issuer_code)

        if record:
            issuer_english, issuer_traditional, issuer_chinese = record
            if code_value == "01821":
                if not issuer_override or issuer_english != issuer_override[3] or issuer_traditional != issuer_override[4]:
                    raise ValueError("01821 does not match its pinned HKEX listing document")
            issuer_file_hash = digest(DATA / Path(issuer_file))
        else:
            issuer_english = issuer_traditional = issuer_chinese = issuer_file_hash = ""
            issuer_code = issuer_url = issuer_file = ""

        row.update({
            "issuerFullName": issuer_english,
            "issuerChineseName": issuer_chinese,
            "sourceIssuerChineseName": issuer_traditional,
            "issuerCode": issuer_code,
            "issuerSourceUrl": issuer_url,
            "issuerSourceFile": issuer_file,
            "issuerSourceSha256": issuer_file_hash,
        })

    for code_value, market_row in TEMPORARY_SECURITIES.items():
        issuer_code, issuer_url, issuer_file, issuer_english, issuer_traditional = MANUAL_ISSUER_SOURCES[code_value]
        if issuer_english:
            record = (issuer_english, issuer_traditional, convert.convert(issuer_traditional))
        else:
            record = issuers.get(issuer_code)
        if not record:
            raise ValueError(f"No exact current issuer name for temporary code {code_value}")
        english, traditional, chinese = record
        payload["entries"][code_value] = market_row | {
            "issuerFullName": english,
            "issuerChineseName": chinese,
            "sourceIssuerChineseName": traditional,
            "issuerCode": issuer_code,
            "issuerSourceUrl": issuer_url,
            "issuerSourceFile": issuer_file,
            "issuerSourceSha256": digest(DATA / Path(issuer_file)),
        }

    payload["sources"] = source_info
    payload["unmatched"] = [row for row in payload["unmatched"] if row["exchangeCode"] not in TEMPORARY_SECURITIES]
    temporary_unmatched = [row for row in payload["unmatched"] if row["exchangeCode"] == "02911"]
    if len(temporary_unmatched) != 1:
        raise ValueError("Expected exactly one HKEX unmatched instrument: 02911")
    SNAPSHOT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    has_company_names = sum(bool(row["issuerFullName"]) for row in payload["entries"].values())
    print(f"Wrote {len(payload['entries'])} exact or HKEX-verified entries; "
          f"{has_company_names} include verified issuer legal names; 02911 remains unmatched.")


if __name__ == "__main__":
    main()
