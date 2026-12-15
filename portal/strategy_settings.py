"""Editable values for the trusted widgets shipped with strategy articles."""

import json
import re
from decimal import Decimal
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator


# Only controls with a stable, article-defined meaning are editable. Read their
# bounds, steps, choices and initial values from the very same trusted markup.
CONTROLS = {
    "dca-cost": [("month", "买入日期（第几笔）", "[data-cost-month]")],
    "dca-history": [("view", "图表", "[data-history-view]")],
    "dca-rolling": [("years", "持有年数", "[data-rolling-years]"), ("metric", "比较指标", "[data-rolling-metric]")],
    "dca-dilution": [("month", "第几次投入", "[data-dilution-time]")],
    "dca-exits": [("index", "起点", "[data-exit-index]"), ("metric", "收益口径", "[data-exit-metric]")],
    "fi-converter": [("nominal", "年收益率（%）", "[data-fi-nominal]"), ("inflation", "物价年涨幅（%）", "[data-fi-inflation]")],
    "fi-multiplier": [("gap", "每月还差（元）", "[data-fi-monthly-gap]")],
    "fi-calculator": [(name, label, f'input[name="{name}"]') for name, label in [
        ("spending", "每月生活费（元）"), ("income", "每月固定收入（元）"), ("children", "孩子人数"),
        ("childCost", "每个孩子（万元）"), ("health", "医疗照护（万元）"), ("major", "买房等大笔开支（万元）"),
        ("realRate", "年实际回报率（%）")]],
    "fi-reverse": [("assets", "可用资产（万元）", "[data-fi-assets]"), ("rate", "年实际回报率（%）", "[data-fi-reverse-rate]"),
                   ("child", "育儿预留（万元）", "[data-fi-reverse-child]"), ("health", "医疗预留（万元）", "[data-fi-reverse-health]"),
                   ("major", "买房等预留（万元）", "[data-fi-reverse-major]"), ("income", "每月固定收入（元）", "[data-fi-reverse-income]")],
    "fi-sequence": [("draw", "每年提款（万元）", "#fi-draw")],
}
INDICES = {"csi": "沪深300", "sh": "上证指数", "chinext": "创业板指", "hsi": "恒生指数",
           "nikkei": "日经225", "sp": "标普500", "ndx": "纳斯达克100"}
validate_url = URLValidator(schemes=["https"])


def fields_for(key, node):
    heading = node.find(["figcaption", "h4", "h5"], recursive=False)
    fields = {
        "title": {"label": "组件标题", "default": heading.get_text(strip=True) if heading else "", "maxLength": 120},
        "source": {"label": "数据来源", "default": "", "maxLength": 160},
        "url": {"label": "来源链接（HTTPS）", "type": "url", "default": "", "maxLength": 2048},
    }
    if key in ("dca-history", "dca-rolling"):
        indices = INDICES
        if key == "dca-history":
            indices = {button["data-peak"]: button.get_text(strip=True) for button in node.select("[data-peak]")}
            indices.update({code: name + " · 样本起点" for code, name in INDICES.items()})
        fields["dataset"] = {"label": "默认指数与起点" if key == "dca-history" else "默认指数",
                             "type": "select", "options": indices, "default": next(iter(indices))}
    if key == "fi-multiplier":
        fields["rate"] = {"label": "年实际回报率", "type": "select", "default": "2.5",
                          "options": {rate: rate + "%" for rate in ("1", "2", "2.5", "3", "4")}}
    for name, label, selector in CONTROLS.get(key, []):
        control = node.select_one(selector)
        if key == "dca-cost":
            # This range uses zero-based positions, not the displayed purchase number.
            fields[name] = {"type": "select", "label": label, "default": control["value"],
                            "options": {str(i): f"第 {i + 1} 笔" for i in range(int(control["max"]) + 1)}}
        elif control.name == "select":
            options = {option["value"]: option.get_text(strip=True) for option in control.select("option")}
            fields[name] = {"type": "select", "label": label, "options": options, "default": next(iter(options))}
        else:
            fields[name] = {"type": "number", "label": label, "default": control["value"],
                            **{attr: control[attr] for attr in ("min", "max", "step")}}
        fields[name]["selector"] = selector
    if key.endswith("-sources"):
        for i, anchor in enumerate(node.select("li > a:not([download])"), 1):
            fields[f"ref{i}"] = {"label": f"资料 {i} · 名称", "default": anchor.get_text(strip=True), "maxLength": 240}
            fields[f"link{i}"] = {"label": f"资料 {i} · 链接", "default": anchor["href"], "type": "url", "maxLength": 2048}
    elif node.name == "dl":
        for i, term in enumerate(node.select("dt"), 1):
            fields[f"term{i}"] = {"label": f"第 {i} 项 · 名称", "default": term.get_text(strip=True), "maxLength": 160}
            fields[f"note{i}"] = {"label": f"第 {i} 项 · 说明", "default": term.find_next_sibling("dd").get_text(strip=True),
                                  "type": "textarea", "maxLength": 2000}
    return fields


def clean_settings(raw, fields):
    try:
        values = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        raise ValidationError("组件属性格式无效。")
    if not isinstance(values, dict) or values.keys() - fields.keys():
        raise ValidationError("组件包含不支持的属性。")
    clean = {}
    for name, value in values.items():
        spec = fields[name]
        error = ValidationError(f"请检查组件的「{spec['label']}」。")
        if not isinstance(value, str) or len(value) > spec.get("maxLength", 48):
            raise error
        value = value.strip()
        if value in ("", spec["default"]):
            continue
        if spec.get("type") == "url":
            try:
                validate_url(value)
                if urlsplit(value).username is not None or "\\" in value:
                    raise error
            except (ValidationError, ValueError):
                raise error
        elif spec.get("type") == "select":
            if value not in spec["options"]:
                raise error
        elif spec.get("type") == "number":
            if not re.fullmatch(r"-?(?:\d{1,12}(?:\.\d{1,10})?|\.\d{1,10})", value):
                raise error
            low, high, number = Decimal(spec["min"]), Decimal(spec["max"]), Decimal(value)
            if not low <= number <= high or (spec["step"] != "any" and (number - low) % Decimal(spec["step"])):
                raise error
        clean[name] = value
    return clean


def configured_component(soup, key, node, values):
    """Only edit known text nodes, safe citations and the widget's own controls."""
    wrapper = soup.new_tag("div")
    if title := values.get("title"):
        heading = node.find(["figcaption", "h4", "h5"], recursive=False)
        if not heading:
            heading = soup.new_tag("h4")
            wrapper.append(heading)
        heading.string = title
    wrapper.append(node)
    if values.get("source") or values.get("url"):
        credit = soup.new_tag("p", attrs={"class": "strategy-note"})
        credit.append("数据来源：")
        label = values.get("source") or values["url"]
        if url := values.get("url"):
            link = soup.new_tag("a", href=url, target="_blank", rel="noopener noreferrer")
            link.string = label
            credit.append(link)
        else:
            credit.append(label)
        wrapper.append(credit)
    for name, _, selector in CONTROLS.get(key, []):
        if name not in values:
            continue
        control = node.select_one(selector)
        if control.name == "select":
            for option in control.select("option"):
                option.attrs.pop("selected", None)
                if option["value"] == values[name]:
                    option["selected"] = ""
        else:
            control["value"] = values[name]
    if "dataset" in values:
        node["data-default-index"] = values["dataset"]
    if key == "fi-multiplier" and "rate" in values:
        node["data-default-rate"] = values["rate"]
    if key.endswith("-sources"):
        for i, anchor in enumerate(node.select("li > a:not([download])"), 1):
            if f"ref{i}" in values:
                anchor.contents[0].replace_with(values[f"ref{i}"])
            if f"link{i}" in values:
                anchor["href"] = values[f"link{i}"]
    elif node.name == "dl":
        for i, term in enumerate(node.select("dt"), 1):
            if f"term{i}" in values:
                term.string = values[f"term{i}"]
            if f"note{i}" in values:
                term.find_next_sibling("dd").string = values[f"note{i}"]
    return wrapper
