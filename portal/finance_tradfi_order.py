"""Offline projection of Binance's public zh-CN default order onto admitted rows.

Order never admits a security, provides a quote, or implies trading permission.
The evidence stores observed leading codes and checked index permutations, not an exchange master.
"""

import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path


SCOPES = {("USD", "美股"): "us-stock", ("USD", "ETF"): "us-etf",
          ("HKD", "港股"): "hk-stock", ("HKD", "ETF"): "hk-etf"}
EVIDENCE = json.loads(Path(__file__).with_name("finance_tradfi_order.json").read_text(encoding="utf-8"))


def _codes_sha256(codes):
    return sha256(("\n".join(codes) + "\n").encode("ascii")).hexdigest()


def observed_order(codes, evidence):
    """Use a full capture only against its exact, checked set of local rows."""
    prefix = evidence.get("prefix", ())
    capture = evidence.get("fullCapture")
    if not capture:
        return prefix
    members = sorted(codes)  # Index space only; not the display order.
    offsets = capture.get("permutation")
    if (not isinstance(offsets, list) or not 0 < len(offsets) <= len(members)
            or len(offsets) != capture.get("projectedCount", len(members))
            or any(type(i) is not int or not 0 <= i < len(members) for i in offsets)
            or len(set(offsets)) != len(offsets)
            or _codes_sha256(members) != capture.get("membersSha256")):
        return prefix
    ordered = [members[i] for i in offsets]
    # Public display may include excluded securities, and a local member
    # may not appear in the capture. Keep both kinds of mismatch distinct.
    admitted = set(members)
    projected_prefix = [code for code in prefix if code in admitted]
    if (_codes_sha256(ordered) != capture.get("orderedSha256")
            or ordered[:len(projected_prefix)] != projected_prefix):
        return prefix
    return ordered


def ranked_symbols(catalog, us_roster=None):
    """Map admitted registry keys to stable, 1-based ranks within each tab."""
    groups = defaultdict(dict)
    for symbol, entry in catalog.items():
        scope = SCOPES.get((entry["currency"], entry["group"]))
        # Only approved collision keys use displaySymbol; BRK.B stays BRK.B.
        code = (entry.get("exchangeCode", symbol.zfill(5)) if entry["venue"] == "HKEX"
                else entry.get("displaySymbol", symbol))
        groups[scope][symbol] = code

    us_positions = {code: i for i, code in enumerate(us_roster or {})}
    result = {}
    for scope, rows in groups.items():
        codes = set(rows.values())
        # Never resolve ambiguous display identities by accident.
        observed = observed_order(codes, EVIDENCE.get(scope, {})) if len(codes) == len(rows) else ()
        positions = {code: i for i, code in enumerate(observed)}
        # The registry overlay preserves older identities but moves them before
        # newer ones. Unobserved US codes go back to their input order. HK
        # overlays already follow the input order; ties retain insertion order.
        fallback = us_positions if scope in ("us-stock", "us-etf") else {}

        def sort_key(symbol):
            code = rows[symbol]
            if code in positions:
                return (0, positions[code])
            return (1, fallback.get(code, len(fallback)))

        for rank, symbol in enumerate(sorted(rows, key=sort_key), start=1):
            source = "binance_snapshot" if rows[symbol] in positions else "local_catalog"
            result[symbol] = {"defaultRank": rank, "defaultRankSource": source}
    return result
