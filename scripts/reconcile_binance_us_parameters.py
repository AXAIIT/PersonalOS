"""Build a reviewed US roster from ticker rows captured by Binance's public page and exchange directories.

No request is sent by this script. Save one visible ticker per line (including repeats)
and verify all pages were captured before supplying --expected-rows. Review exclusions
before installing the output. A stock appearing in parameters is not proof of live or
account-specific permission.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import io
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portal import finance_catalog_audit as ref  # noqa: E402
from portal.finance_admission import admitted_instruments  # noqa: E402
from portal.finance_us_roster import SOURCE, qualified_collision  # noqa: E402


def reconcile(raw, nasdaq, other, archived, *, captured_at, expected_rows, prior_evidence=None):
    if (not datetime.fromisoformat(captured_at).tzinfo
            or type(expected_rows) is not int or not 1 <= expected_rows <= 30000):
        raise ValueError("Supply the verified total number of captured rows and a timezone-aware date.")
    symbols = [line.strip() for line in raw.decode("utf-8-sig").splitlines()]
    if (len(symbols) != expected_rows or any(not code or len(code) > 40 or
            any(ch.isspace() for ch in code) for code in symbols)):
        raise ValueError("Capture has missing/extra rows or invalid ticker lines.")
    by_code = Counter(symbols)
    reviewed_equities = {(row["venue"], code) for code, row in
                         admitted_instruments(archived, prior_evidence, now=datetime.fromisoformat(captured_at)).items()
                         if row["timezone"] == "America/New_York" and row["group"] == "美股"}
    directory = ref.listing_directory(nasdaq, other, reviewed_equities=reviewed_equities)
    abnormal = {r["Symbol"] for r in csv.DictReader(io.StringIO(nasdaq.decode("utf-8-sig")), delimiter="|")
                if r.get("Test Issue") == "N" and r.get("Financial Status") not in {"N", None}}
    review, discovered = defaultdict(list), defaultdict(list)
    protected = {alias: code for code, entry in archived.items() for alias in entry.get("legacy", [])}
    for raw_code in sorted(by_code):
        candidates = list(directory.get(raw_code, {}).values())
        if not candidates and raw_code == "BRK-B":
            candidates = list(directory.get("BRK.B", {}).values())
        if len(candidates) != 1:
            review["missing_or_ambiguous_exchange_identity"].append(raw_code)
            continue
        item = candidates[0]
        code = item["symbol"]
        old = archived.get(code)
        if raw_code != code and (raw_code, code) != ("BRK-B", "BRK.B"):
            review["alternate_ticker_requires_review"].append(raw_code)
        elif (old and any(old.get(k) != item[k] for k in ref.IDENTITY_FIELDS)
              and not qualified_collision(code, old, item)):
            review["existing_identity_collision"].append(raw_code)
        elif code in protected and protected[code] != code:
            review["existing_legacy_alias_collision"].append(raw_code)
        elif item["venue"] == "NASDAQ" and code in abnormal:
            review["nasdaq_financial_status_review"].append(raw_code)
        elif item["group"] == "ETF" and re.search(r"\bETNs?\b|exchange[- ]traded notes?", item["name"], re.I) and not re.search(r"\bETF\s*$", item["name"], re.I):
            # Nasdaq Trader's ETF flag includes ETNs. Do not mislabel debt
            # securities (ETN as the underlying in a named ETF is separate).
            review["exchange_traded_note_requires_review"].append(raw_code)
        else:
            discovered[code].append([code, raw_code, item["name"], item["venue"], item["group"] == "ETF"])
    out = []
    for code, entries in sorted(discovered.items()):
        if len(entries) == 1:
            out.append(entries[0])
            continue
        exact = [row for row in entries if row[1] == code]
        if len(exact) != 1:
            review["multiple_binance_aliases_require_review"].extend(row[1] for row in entries)
        else:
            out.append(exact[0])
            review["duplicate_exchange_identity_alias"].extend(row[1] for row in entries if row[1] != code)
    return {
        "schema": 1, "source": SOURCE, "capturedAt": captured_at, "completeCapture": True,
        "currentTradabilityVerified": False,
        "capturedRowCount": len(symbols), "uniqueCodeCount": len(by_code),
        "repeatedCodes": {code: n for code, n in sorted(by_code.items()) if n > 1},
        "capturedCodeFileSha256": ref.digest(raw),
        "reference": {key: {"source": url, "sha256": ref.digest(body),
                            "fileCreated": ref.directory_timestamp(body)}
                      for key, url, body in (("nasdaq", ref.NASDAQ_URL, nasdaq), ("other", ref.OTHER_URL, other))},
        "counts": {"stock": sum(not row[4] for row in out), "etf": sum(row[4] for row in out)},
        "columns": ["canonical", "binanceSymbol", "securityName", "venue", "isETF"],
        "rows": out, "review": {key: sorted(values) for key, values in sorted(review.items())},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binance-codes", "nasdaq", "other", "archive", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--prior-evidence", type=Path, help="Existing reviewed direct evidence, not an exchange master allowlist.")
    parser.add_argument("--captured-at", required=True)
    parser.add_argument("--expected-rows", type=int, required=True)
    args = parser.parse_args()
    doc = reconcile(args.binance_codes.read_bytes(), args.nasdaq.read_bytes(), args.other.read_bytes(),
                    json.loads(args.archive.read_text(encoding="utf-8")),
                    captured_at=args.captured_at, expected_rows=args.expected_rows,
                    prior_evidence=json.loads(args.prior_evidence.read_text(encoding="utf-8")) if args.prior_evidence else None)
    # One security per line is reviewable and compact at several thousand rows.
    rows = doc.pop("rows")
    prefix = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    result = prefix[:-1] + ',\n"rows":[\n' + ',\n'.join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n]}\n"
    args.output.write_text(result, encoding="utf-8")
    print(json.dumps({"matched": doc["counts"], "review": {k: len(v) for k, v in doc["review"].items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
