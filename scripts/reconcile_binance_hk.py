"""Build the HK roster from a captured public Binance parameter table and HKEX files.

Run as python -m scripts.reconcile_binance_hk from the repository root.
This offline maintainer tool needs openpyxl (and xlrd for the optional .xls).
It fetches no data, makes no trades and does not change the application archive.
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from portal import finance_hk_roster as hk


# Official corporate action notices prove these were temporary counters.
COUNTER_NOTES = {
    "02956": ("ended_temporary_counter", "https://www.hkex.com.hk/-/media/HKEX-Market/Services/Circulars-and-Notices/"
              "Participant-and-Members-Circulars/SEHK/2026/SMD2026176_e.pdf"),
    "02963": ("temporary_parallel_counter", "https://www.hkex.com.hk/eng/market/sec_tradinfo/"
              "tradarng/tradarng_news/currentmonth/e2963i_261203.htm"),
    "03489": ("same_counter_after_rename", "https://www.hkexnews.hk/listedco/listconews/"
              "sehk/2026/1116/2026111601096_c.pdf#page=1"),
    "06063": ("same_counter_after_rename", "https://www.hkex.com.hk/eng/market/sec_tradinfo/"
              "tradarng/tradarng_news/currentmonth/e6063a_261209.htm"),
}


def clean(value):
    return "" if value is None else str(value).strip()


def lot(value):
    raw = clean(value).replace(",", "")
    return int(raw) if re.fullmatch(r"[0-9]+", raw) and int(raw) > 0 else None


def metadata(path, source):
    return {"url": source, "sha256": sha256(path.read_bytes()).hexdigest()}


def read_hkex(path):
    import openpyxl

    fields = ("Stock Code", "Name of Securities", "Category", "Sub-Category",
              "Board Lot", "ISIN", "Trading Currency")
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    items = {}
    try:
        sheet = book["ListOfSecurities"]
        # Some HKEX workbook revisions declare a smaller range than exists in XML.
        sheet.reset_dimensions()
        records = iter(sheet.values)
        if clean(next(records)[0]) != "List of Securities":
            raise ValueError("Unexpected HKEX worksheet")
        stamp = re.fullmatch(r"Updated as at (\d{2}/\d{2}/\d{4})", clean(next(records)[0]))
        if not stamp:
            raise ValueError("No HKEX snapshot date")
        header = [clean(field) for field in next(records)]
        if any(header.count(field) != 1 for field in fields):
            raise ValueError("Invalid HKEX XLSX headers")
        columns = [header.index(field) for field in fields]
        for record in records:
            if not clean(record[0]):
                continue
            code, name, cat, subcat, board_lot, isin, currency = [
                clean(record[i]) if i < len(record) else "" for i in columns]
            if not hk.canonical_code(code) or code in items:
                raise ValueError(f"Invalid or duplicate HKEX code: {code}")
            items[code] = {"hkexCode": code, "name": name, "category": cat, "subcategory": subcat,
                           "hkexBoardLot": lot(board_lot), "hkexCurrency": currency, "isin": isin or None}
        if len(items) < 2000:
            raise ValueError("Unexpectedly truncated HKEX XLSX")
    finally:
        book.close()
    return {**metadata(path, hk.HKEX_SOURCE), "rows": len(items), "asOfHongKong":
            datetime.strptime(stamp[1], "%d/%m/%Y").date().isoformat()}, items


def read_supplement(path):
    import xlrd

    sheet = xlrd.open_workbook(path).sheet_by_name("ISIN")
    title = clean(sheet.cell_value(2, 0))
    if (title != "ISINs assigned by Other Numbering Agencies"
            or [clean(v) for v in sheet.row_values(18)[:4]] != ["Stocks", "ISIN Code", "HK Stock Code", "Type"]):
        raise ValueError("Invalid official HKEX supplemental ISIN worksheet")
    stamp = re.fullmatch(r"Update Date: (\d{1,2} [A-Za-z]+ \d{4}) \(update on weekly basis\)",
                         clean(sheet.cell_value(6, 0)))
    if not stamp:
        raise ValueError("No HKEX supplemental snapshot date")
    counts = Counter()
    ordinary = set()
    for i in range(19, sheet.nrows):
        name, isin, code, kind = sheet.row_values(i)[:4]
        code = str(int(code)) if isinstance(code, float) and code.is_integer() else clean(code)
        code = code.zfill(5)
        if hk.canonical_code(code):
            counts[code] += 1
            if clean(name) and clean(isin) == "Not Available" and clean(kind) == "ORD SH":
                ordinary.add(code)
    return {**metadata(path, hk.HKEX_SUPPLEMENT),
            "asOfHongKong": datetime.strptime(stamp[1], "%d %B %Y").date().isoformat()}, {
                code for code in ordinary if counts[code] == 1}


def read_parameters(path):
    header = ("page", "row", "code", "name", "Min. Order Size", "Lot Size",
              "Min. Price Movement", "Max. Number of Open Orders")
    result = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if tuple(reader.fieldnames or ()) != header:
            raise ValueError("Expected an exact snapshot of the public Binance HK tab")
        for index, row in enumerate(reader):
            if (set(row) != set(header) or str(index // 20 + 1) != row["page"]
                    or str(index % 20 + 1) != row["row"] or not clean(row["name"])):
                raise ValueError("Missing row or non-contiguous Binance HK page capture")
            quote = re.fullmatch(r"[0-9.,]+ ([A-Z]{3})", clean(row["Min. Order Size"]))
            shares = re.fullmatch(r"([0-9,]+) Shares?", clean(row["Lot Size"]))
            if not quote or not shares or not lot(shares[1]):
                raise ValueError("Binance lot size or order currency format changed")
            result.append({"code": row["code"], "binanceName": clean(row["name"]), "currency": quote[1],
                           "boardLot": lot(shares[1])})
    return result


def build(binance_path, captured_at_utc, hkex_path, supplement_path):
    source = read_parameters(binance_path)
    hkex, exchange = read_hkex(hkex_path)
    result = {"schema": 1, "scope": hk.SCOPE, "product": "stocks", "venue": "HKEX",
              "currency": "HKD", "currentTradabilityVerified": False,
              "binance": {**metadata(binance_path, hk.BINANCE_SOURCE),
                          "digestOf": "captured_public_trading_parameters_tsv",
                          "capturedAtUtc": captured_at_utc, "rows": len(source)},
              "hkex": hkex}
    supplemental = set()
    if supplement_path:
        result["hkexSupplement"], supplemental = read_supplement(supplement_path)
    admitted, review, by_type = {}, {}, Counter()
    for row in source:
        code = row["code"]
        if not hk.canonical_code(code) or code in admitted or code in review:
            raise ValueError(f"Invalid or duplicate Binance counter: {code}")
        candidate = {key: value for key, value in row.items() if key != "code"}
        record = exchange.get(code)
        note = COUNTER_NOTES.get(code)
        if note:
            candidate["identityNote"] = {"kind": note[0], "url": note[1]}
        if not record:
            review[code] = {"reason": "hkex_code_unmatched", **candidate}
            continue
        candidate.update(record)
        if note and note[0] == "temporary_parallel_counter" and record["name"].endswith("-OLD"):
            review[code] = {"reason": "temporary_parallel_counter", **candidate}
            continue
        if candidate["isin"] is None and code in supplemental:
            candidate["supplementalOrdinaryShare"] = True
        entry, reason = hk._match(code, candidate, supplemental_verified=True)
        if reason:
            review[code] = {"reason": reason, **candidate}
        else:
            admitted[code] = candidate
            by_type[hk.HK_ASSET_TYPES[entry["group"]]] += 1
    result["summary"] = {"admitted": len(admitted), "byAssetType": dict(sorted(by_type.items())),
                         "excluded": dict(sorted(Counter(r["reason"] for r in review.values()).items()))}
    result["rows"], result["review"] = admitted, review
    if not admitted or len(hk.verified_roster(result)) != len(admitted):
        raise ValueError("The generated snapshot does not pass runtime validation")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binance", type=Path, required=True, help="Documented TSV capture of the official HK tab")
    parser.add_argument("--captured-at-utc", required=True, help="UTC capture timestamp, with Z suffix")
    parser.add_argument("--hkex", type=Path, required=True, help="Official HKEX ListOfSecurities.xlsx")
    parser.add_argument("--hkex-supplement", type=Path, help="Official HKEX supplemental isino.xls")
    parser.add_argument("--expected-rows", type=int, required=True, help="Verified full-page capture row count")
    parser.add_argument("--output", type=Path, required=True, help="Output UTF-8 file outside the Git repository")
    ns = parser.parse_args()
    result = build(ns.binance, ns.captured_at_utc, ns.hkex, ns.hkex_supplement)
    if result["binance"]["rows"] != ns.expected_rows:
        raise ValueError("The capture row count does not match the reviewed public table.")
    # Keep each row on one line so additions and changes are reviewable.
    output = ["{"]
    for key, value in result.items():
        if key in {"rows", "review"}:
            lines = [f"    {json.dumps(code)}: {json.dumps(row, ensure_ascii=False, separators=(',', ':'))}"
                     for code, row in sorted(value.items())]
            output.append(f'  "{key}": {{\n' + ",\n".join(lines) + "\n  }" + ("," if key == "rows" else ""))
        else:
            output.append(f"  {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)},")
    ns.output.write_text("\n".join([*output, "}", ""]), encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, KeyError, ValueError, TypeError) as exc:
        sys.exit(str(exc))
