"""Built-in strategy articles and their editable copy."""

import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from django.core.exceptions import ValidationError

from .content import references, rich_html
from .models import Record

STRATEGIES = {
    "dollar-cost-averaging": {
        "title": "定投真的能穿越牛熊吗？",
        "summary": "用七个指数的历史，看看每月买一点和一次买满，遇到下跌时各要多久能回本。",
        "template": "portal/finance_strategies/dollar_cost_averaging.html",
        "cover": "portal/strategy-covers/dollar-cost-averaging.webp",
        "legacy_anchor": "dca",
    },
    "financial-independence": {
        "title": "你需要多少钱，才能财富自由？",
        "summary": "填入每月开支和固定收入，算算要攒多少钱，才能不靠工资过日子。",
        "template": "portal/finance_strategies/financial_independence.html",
        "cover": "portal/strategy-covers/financial-independence.webp",
        "worked_examples": (
            {"spending": 7000, "child_cost": 300, "children": 0, "health": 32, "major": 130, "total": 498},
            {"spending": 80000, "child_cost": 350, "children": 4, "health": 320, "major": 2500, "total": 8060},
            {"spending": 3000, "child_cost": 0, "children": 0, "health": 20, "major": 0, "total": 164},
            {"spending": 35000, "child_cost": 80, "children": 1, "health": 55, "major": 450, "total": 2265},
            {"spending": 5000, "child_cost": 30, "children": 2, "health": 15, "major": 10, "total": 325},
            {"spending": 7000, "child_cost": 40, "children": 3, "health": 25, "major": 80, "total": 561},
            {"spending": 15000, "child_cost": 80, "children": 2, "health": 35, "major": 0, "total": 915},
            {"spending": 10000, "child_cost": 50, "children": 1, "health": 40, "major": 300, "total": 870},
        ),
    },
}


COPY_DEFAULTS = json.loads((Path(__file__).parent / "data" / "strategy_editor_defaults.json").read_text(encoding="utf-8"))
STRATEGY_KEYS = {slug: uuid5(NAMESPACE_URL, f"personalos:strategy:{slug}") for slug in STRATEGIES}
STRATEGY_SLUGS = {key: slug for slug, key in STRATEGY_KEYS.items()}
STRATEGY_TEXT_LIMITS = {"title": 240, "summary": 1000, "intro": 3000}
BLOCK_LIMIT = 16000


def strategy_records():
    return Record.objects.filter(kind="strategies", deleted=False).in_bulk(STRATEGY_KEYS.values())


def strategy_text(slug, data=None):
    defaults = dict(STRATEGIES[slug], intro=COPY_DEFAULTS[slug]["intro"])
    return {key: (data or {}).get(key, defaults[key]) for key in STRATEGY_TEXT_LIMITS}


def clean_strategy_html(value):
    if not isinstance(value, str) or len(value) > BLOCK_LIMIT:
        raise ValidationError("正文段落格式无效或过长。")
    cleaned = rich_html(value).strip()
    if references({"body": cleaned}):
        raise ValidationError("投资策略正文支持文字和网址链接。")
    return cleaned


def validate_strategy(key, item):
    slug = STRATEGY_SLUGS.get(key)
    if slug is None or not isinstance(item, dict) or set(item) != {*STRATEGY_TEXT_LIMITS, "strategy_blocks"}:
        raise ValidationError("投资策略稿件格式无效。")
    for name, limit in STRATEGY_TEXT_LIMITS.items():
        value = item[name]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValidationError("投资策略的标题、摘要或导语无效。")
    blocks = item["strategy_blocks"]
    if not isinstance(blocks, dict) or set(blocks) - COPY_DEFAULTS[slug]["blocks"].keys():
        raise ValidationError("投资策略章节不匹配，请升级到兼容版本。")
    item["strategy_blocks"] = {name: clean_strategy_html(html) for name, html in blocks.items()}


def strategy_context(slug, data=None):
    blocks = {name: meta["html"] for name, meta in COPY_DEFAULTS[slug]["blocks"].items()}
    blocks.update({name: rich_html(html, render=True) for name, html in (data or {}).get("strategy_blocks", {}).items()
                   if name in blocks})
    return {
        "active": "finance", "finance_page": "strategy",
        "strategy_entry": {**STRATEGIES[slug], **strategy_text(slug, data)},
        "strategy_blocks": blocks,
    }
