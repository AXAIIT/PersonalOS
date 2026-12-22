"""Read-only, source-reviewed issuer data with field-level observation dates."""

import json
from decimal import Decimal
from pathlib import Path


DISCLOSURES = json.loads(
    Path(__file__).with_name("finance_tradfi_issuer_disclosures.json").read_text(encoding="utf-8")
)


def issuer_profile(symbol, instrument):
    entry = DISCLOSURES.get(symbol)
    if not entry:
        return None
    names, venue, currency = entry["identity"]
    if (instrument.get("name") not in names or instrument.get("venue") != venue
            or instrument.get("currency") != currency):
        return None
    outstanding = entry["outstanding"]
    market_cap = entry.get("market_cap")
    close = entry.get("valuation_close")
    if close and close["date"] == outstanding["as_of"]:
        market_cap = {
            **outstanding,
            "value": outstanding["value"] * Decimal(close["price"]),
            "approximate": True,
            "price_source": close["source"],
            "note": f'当日收盘 {close["price"]} {currency} × 已发行股数',
        }
    public_float = entry.get("public_float")
    nonaffiliate = entry.get("nonaffiliate_value")
    float_close = entry.get("nonaffiliate_close")
    float_estimate = None
    if nonaffiliate and float_close and float_close["date"] == nonaffiliate["as_of"]:
        estimate = (Decimal(nonaffiliate["value"]) / Decimal(float_close["price"])).quantize(
            Decimal(float_close["round_to"])
        )
        float_estimate = {
            **nonaffiliate,
            "value": estimate,
            "approximate": True,
            "price_source": float_close["source"],
            "note": f'10-K 非关联方持股市值 ÷ 当日收盘 {float_close["price"]} {currency}，采用 SEC 非关联方口径',
        }
    holdings = [
        {**holder, "shares_text": f'{holder["shares"]:,}' if "shares" in holder else "—"}
        for holder in entry.get("holdings", ())
    ]
    return {
        "intro": entry["intro"], "intro_source": entry["intro_source"],
        "outstanding": format_fact(outstanding),
        "market_cap": format_fact(market_cap, scale=100_000_000),
        "public_float": format_fact(public_float),
        "float_threshold": entry.get("float_threshold"),
        "float_estimate": format_fact(float_estimate),
        "holdings": holdings,
    }


def format_fact(fact, *, scale=1):
    if fact is not None:
        return {**fact, "display": f'{Decimal(fact["value"]) / scale:,.0f}'}
