"""Built-in strategy articles and their editable copy."""

import json
from html import unescape
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from django.core.exceptions import ValidationError
from django.utils.html import strip_tags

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
ARTICLE_LIMIT = 128000


def builtin_strategy_records():
    return Record.objects.filter(kind="strategies").in_bulk(STRATEGY_KEYS.values())


def strategy_articles():
    return Record.objects.filter(kind="strategies", deleted=False).exclude(pk__in=STRATEGY_KEYS.values())


def builtin_strategy_draft(slug):
    return {**strategy_text(slug), "strategy_blocks": {}}


def strategy_text(slug, data=None):
    defaults = dict(STRATEGIES[slug], intro=COPY_DEFAULTS[slug]["intro"])
    return {key: (data or {}).get(key, defaults[key]) for key in STRATEGY_TEXT_LIMITS}


def clean_strategy_html(value, limit=BLOCK_LIMIT):
    if not isinstance(value, str) or len(value) > limit:
        raise ValidationError("正文格式无效或过长。")
    cleaned = rich_html(value).strip()
    if references({"body": cleaned}):
        raise ValidationError("投资策略正文支持文字和网址链接。")
    return cleaned


def clean_strategy_article(value):
    cleaned = clean_strategy_html(value, ARTICLE_LIMIT)
    if not unescape(strip_tags(cleaned)).strip():
        raise ValidationError("请输入策略正文。")
    return cleaned


def validate_strategy(key, item):
    slug = STRATEGY_SLUGS.get(key)
    body_field = "strategy_blocks" if slug else "strategy_body"
    if not isinstance(item, dict) or set(item) != {*STRATEGY_TEXT_LIMITS, body_field}:
        raise ValidationError("投资策略稿件格式无效。")
    for name, limit in STRATEGY_TEXT_LIMITS.items():
        value = item[name]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValidationError("投资策略的标题、摘要或导语无效。")
    if not slug:
        item["strategy_body"] = clean_strategy_article(item["strategy_body"])
        return
    blocks = item["strategy_blocks"]
    if not isinstance(blocks, dict) or set(blocks) - COPY_DEFAULTS[slug]["blocks"].keys():
        raise ValidationError("投资策略章节不匹配，请升级到兼容版本。")
    item["strategy_blocks"] = {name: clean_strategy_html(html) for name, html in blocks.items()}


def strategy_page(key, data=None):
    context = {"active": "finance", "finance_page": "strategy"}
    slug = STRATEGY_SLUGS.get(key)
    if not slug:
        context["strategy_entry"] = data
        context["strategy_body"] = rich_html(data["strategy_body"], render=True)
        return "portal/finance_strategies/article.html", context

    blocks = {name: meta["html"] for name, meta in COPY_DEFAULTS[slug]["blocks"].items()}
    blocks.update({name: rich_html(html, render=True) for name, html in (data or {}).get("strategy_blocks", {}).items()
                   if name in blocks})
    context.update(strategy_entry={**STRATEGIES[slug], **strategy_text(slug, data)}, strategy_blocks=blocks)
    return STRATEGIES[slug]["template"], context
