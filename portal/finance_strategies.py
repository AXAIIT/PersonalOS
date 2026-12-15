"""Built-in strategy articles and their editable copy."""

import json
from functools import lru_cache
from html import unescape
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from bs4 import BeautifulSoup, Comment
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.utils.html import strip_tags

from .content import references, rich_html, version_rich_body
from .models import Record
from .strategy_settings import clean_settings, configured_component, fields_for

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

# The selector identifies the trusted fragment in the shipped article template.
COMPONENTS = {
    "dollar-cost-averaging": {
        "dca-terms": ("定投术语", "#dca-start .dca-glossary"),
        "dca-cost": ("六笔定投成本图", "[data-dca-cost]"),
        "dca-history": ("历史路径回放", "[data-dca-history]"),
        "dca-win-terms": ("胜率口径说明", "#dca-rolling .dca-glossary"),
        "dca-rolling": ("七指数滚动回测", "[data-dca-rolling]"),
        "dca-dilution": ("新增投入占比图", "[data-dca-dilution]"),
        "dca-exits": ("三种退出规则对比", "[data-dca-exits]"),
        "dca-checklist": ("投资前检查清单", "#dca-method .dca-glossary"),
        "dca-sources": ("定投参考资料及数据下载", "#dca-sources .strategy-sources"),
    },
    "financial-independence": {
        "fi-converter": ("名义收益与实际回报换算", "[data-fi-converter]"),
        "fi-real-equation": ("实际回报公式", "#fi-formula .fi-equation"),
        "fi-multiplier": ("支出与本金速算", "[data-fi-multiplier]"),
        "fi-budget-grid": ("家庭预算项目", "#fi-budget .fi-budget-grid"),
        "fi-budget-equation": ("家庭预算公式", "#fi-budget .fi-equation"),
        "fi-calculator": ("家庭财富自由试算器", "[data-fi-calculator]"),
        "fi-reverse": ("按已有本金反算支出", "[data-fi-reverse]"),
        "fi-sequence": ("回报顺序对提款的影响", "[data-fi-sequence]"),
        "fi-sources": ("财富自由参考资料", "#fi-sources .strategy-sources"),
    },
}


def builtin_strategy_records():
    return Record.objects.filter(kind="strategies").in_bulk(STRATEGY_KEYS.values())


def strategy_articles():
    return Record.objects.filter(kind="strategies", deleted=False).exclude(pk__in=STRATEGY_KEYS.values())


def builtin_strategy_draft(slug):
    return {**strategy_text(slug), "strategy_blocks": {}}


def strategy_text(slug, data=None):
    defaults = dict(STRATEGIES[slug], intro=COPY_DEFAULTS[slug]["intro"])
    return {key: (data or {}).get(key, defaults[key]) for key in STRATEGY_TEXT_LIMITS}


def clean_strategy_html(value, limit=BLOCK_LIMIT, *, strategy_components=None):
    if not isinstance(value, str) or len(value) > limit:
        raise ValidationError("正文格式无效或过长。")
    cleaned = rich_html(value, strategy_components=strategy_components).strip()
    if references({"body": cleaned}):
        raise ValidationError("投资策略正文支持文字和网址链接。")
    return cleaned


def clean_strategy_article(value, slug=None):
    cleaned = clean_strategy_html(value, ARTICLE_LIMIT, strategy_components=COMPONENTS.get(slug))
    markers = []
    if slug:
        soup = BeautifulSoup(cleaned, "html.parser")
        markers = soup.select("[data-strategy-component]")
        if len(markers) != len({marker["data-strategy-component"] for marker in markers}):
            raise ValidationError("每个内置图表或资料组件只能插入一次。")
        for marker in markers:
            if "data-strategy-settings" not in marker.attrs:
                continue
            key = marker["data-strategy-component"]
            settings = clean_settings(marker.attrs.pop("data-strategy-settings"), component_fields(slug)[key])
            if settings:
                marker["data-strategy-settings"] = json.dumps(settings, ensure_ascii=False, separators=(",", ":"))
        cleaned = str(soup)
        if len(cleaned) > ARTICLE_LIMIT:
            raise ValidationError("正文及组件属性过长。")
    if not markers and not unescape(strip_tags(cleaned)).strip():
        raise ValidationError("请输入策略正文。")
    return cleaned


def validate_strategy(key, item):
    slug = STRATEGY_SLUGS.get(key)
    body_fields = {"strategy_blocks", "strategy_document"} if slug else {"strategy_body"}
    allowed = [{*STRATEGY_TEXT_LIMITS, field} for field in body_fields]
    if slug and isinstance(item, dict) and type(item.get("strategy_component_version")) is int and item["strategy_component_version"] == 1:
        allowed.append({*STRATEGY_TEXT_LIMITS, "strategy_document", "strategy_component_version"})
    if isinstance(item, dict) and "rich_body_version" in item:
        version_rich_body(item)  # Reject unsupported versions before validating fields.
        allowed += [fields | {"rich_body_version"} for fields in allowed if "strategy_blocks" not in fields]
    if not isinstance(item, dict) or set(item) not in allowed:
        raise ValidationError("投资策略稿件格式无效。")
    for name, limit in STRATEGY_TEXT_LIMITS.items():
        value = item[name]
        if not isinstance(value, str) or (name == "title" and not value.strip()) or len(value) > limit:
            raise ValidationError("投资策略的标题、摘要或导语无效。")
    if not slug:
        item["strategy_body"] = clean_strategy_article(item["strategy_body"])
        return
    if "strategy_document" in item:
        item["strategy_document"] = clean_strategy_article(item["strategy_document"], slug)
        # Older peers reject unknown top-level fields instead of silently stripping
        # the component attributes while validating the HTML of a synced record.
        if has_component_settings(item["strategy_document"]):
            item["strategy_component_version"] = 1
        return
    blocks = item["strategy_blocks"]
    if not isinstance(blocks, dict) or set(blocks) - COPY_DEFAULTS[slug]["blocks"].keys():
        raise ValidationError("投资策略章节不匹配，请升级到兼容版本。")
    item["strategy_blocks"] = {name: clean_strategy_html(html) for name, html in blocks.items()}


def legacy_blocks(slug, data):
    blocks = {name: meta["html"] for name, meta in COPY_DEFAULTS[slug]["blocks"].items()}
    blocks.update({name: rich_html(html, render=True) for name, html in (data or {}).get("strategy_blocks", {}).items()
                   if name in blocks})
    return blocks


def builtin_markup(slug, data=None):
    template = STRATEGIES[slug]["template"].removesuffix(".html") + "_body.html"
    html = render_to_string(template, {"strategy_entry": STRATEGIES[slug], "strategy_blocks": legacy_blocks(slug, data)})
    source = BeautifulSoup(html, "html.parser")
    components = {key: source.select_one(selector) for key, (_, selector) in COMPONENTS[slug].items()}
    return source, components


@lru_cache(maxsize=2)
def component_fields(slug):
    _, components = builtin_markup(slug)
    return {key: fields_for(key, node) for key, node in components.items()}


def has_component_settings(body):
    return "data-strategy-settings" in body and bool(BeautifulSoup(body, "html.parser").select_one("[data-strategy-settings]"))


def builtin_editor_body(slug, data):
    if "strategy_document" in data:
        return data["strategy_document"]
    source, components = builtin_markup(slug, data)
    component_ids = {id(node): key for key, node in components.items()}
    result = []
    for section in source.select(".strategy-section"):
        heading = section.find("h3", recursive=False)
        title = source.new_tag("h2", attrs={"data-strategy-anchor": section["id"]})
        title.string = heading.get_text(" ", strip=True)
        result.append(str(title))
        for node in list(section.children):
            if node is heading or isinstance(node, Comment):
                continue
            if not node.name:
                if str(node).strip():
                    paragraph = source.new_tag("p")
                    paragraph.string = str(node).strip()
                    result.append(str(paragraph))
                continue
            key = component_ids.get(id(node))
            if key:
                result.append(str(source.new_tag("div", attrs={"data-strategy-component": key})))
                continue
            for subheading in ([node] if node.name == "h4" else []) + node.find_all(["h4", "summary"]):
                subheading.name = "h3"
            result.append(str(node))
    return clean_strategy_article("\n".join(result), slug)


def render_strategy_document(slug, body):
    _, components = builtin_markup(slug)
    source = BeautifulSoup(clean_strategy_article(body, slug), "html.parser")
    output = BeautifulSoup("", "html.parser")
    headings = []
    current = output
    used = set()
    calculator_anchor = None
    for node in list(source.children):
        if node.name == "h2":
            anchor = node.attrs.pop("data-strategy-anchor", None)
            if not anchor or anchor in used:
                anchor = f"article-section-{len(headings) + 1}"
                while anchor in used:
                    anchor += "-next"
            used.add(anchor)
            label_id = f"{anchor}-title"
            current = output.new_tag("section", id=anchor, attrs={"class": "strategy-section", "aria-labelledby": label_id})
            output.append(current)
            node.name = "h3"
            node["id"] = label_id
            headings.append((anchor, node.get_text(" ", strip=True) or "正文"))
        elif node.name == "h3":
            node.name = "h4"
        key = node.get("data-strategy-component") if node.name == "div" else None
        if key == "fi-calculator":
            calculator_anchor = "fi-calculator-tool"
            components[key]["id"] = calculator_anchor
        if current is output and (node.name or str(node).strip()):
            current = output.new_tag("section", attrs={"class": "strategy-section"})
            output.append(current)
        fragment = components[key] if key else node
        if key and node.has_attr("data-strategy-settings"):
            fragment = configured_component(output, key, fragment, json.loads(node["data-strategy-settings"]))
        current.append(fragment)
    return str(output), headings, calculator_anchor


def strategy_page(key, data=None):
    context = {"active": "finance", "finance_page": "strategy"}
    slug = STRATEGY_SLUGS.get(key)
    if not slug:
        context["strategy_entry"] = data
        context["strategy_body"] = rich_html(data["strategy_body"], render=True)
        return "portal/finance_strategies/article.html", context

    context["strategy_entry"] = {**STRATEGIES[slug], **strategy_text(slug, data)}
    if "strategy_document" in (data or {}):
        body, headings, calculator_anchor = render_strategy_document(slug, data["strategy_document"])
        context.update(strategy_document_html=body, strategy_headings=headings, calculator_anchor=calculator_anchor)
    else:
        context["strategy_blocks"] = legacy_blocks(slug, data)
        context["calculator_anchor"] = "fi-calculator"
    return STRATEGIES[slug]["template"], context
