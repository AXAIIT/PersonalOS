"""Parse local recipe text into editable fields without creating a draft."""

import re

from django.core.exceptions import ValidationError

from .recipe_data import UNITS, quantity, taxonomy_terms, unit_key


EXAMPLE = """菜名：番茄炒蛋
简介：番茄炒出汁，再拌入炒好的鸡蛋。
分类：家常菜、快手菜
标签：番茄、鸡蛋
份量：2 人
食材：
鸡蛋 | 2 | 个
番茄 | 2 | 个
盐
步骤：
1. 打散鸡蛋，番茄切块。
2. 鸡蛋炒至凝固后盛出，番茄炒出汁，再倒回鸡蛋拌匀。
小贴士：番茄出汁后按口味加盐。"""

SCALARS = {
    "菜名": ("title", 240), "简介": ("summary", 1000),
    "分类": ("category", 100), "标签": ("tags", 2000),
    "来源": ("source_name", 160), "原文网址": ("source_url", 2000),
    "份量": ("serving_text", 100),
}
SECTIONS = {"食材": "ingredients", "步骤": "steps", "制作步骤": "steps", "做法": "steps", "小贴士": "body"}
HEADER = re.compile(r"^(" + "|".join((*SCALARS, *SECTIONS)) + r")[：:]\s*(.*)$")
ITEM_MARKER = re.compile(r"^(?:[-*•]\s+|[0-9]+[.、)]\s*)")


def ingredient(line):
    parts = [value.strip() for value in re.split(r"[|｜]", line)]
    if len(parts) > 5:
        raise ValidationError("按「名称 | 数量 | 单位 | 分组 | 备注」填写食材。")
    name, amount, unit, group, raw = parts + [""] * (5 - len(parts))
    unit = unit_key(unit)
    if not name or len(name) > 100 or len(group) > 80 or len(raw) > 500:
        raise ValidationError("食材名称、分组或备注超出长度限制。")
    if unit and unit not in UNITS or amount and not unit:
        raise ValidationError("填写数量时须使用明确单位，例如克、毫升或个。")
    if amount:
        try:
            quantity(amount)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
    return {"name": name, "amount": amount, "unit": unit, "group": group, "raw": raw}


def parse_recipe_text(text):
    if not text.strip() or len(text) > 40000:
        raise ValidationError("请输入菜谱文本，最多 40000 字。")
    values = {"ingredients": [], "steps": []}
    tips = []
    section = None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        header = HEADER.fullmatch(line)
        if header:
            key, line = header.groups()
            section = SECTIONS.get(key)
            if key in SCALARS:
                field, limit = SCALARS[key]
                if field in {"category", "tags"}:
                    line = "、".join(taxonomy_terms(line))
                if len(line) > limit:
                    raise ValidationError(f"第 {number} 行的{key}最多 {limit} 字。")
                if field == "serving_text":
                    servings = re.fullmatch(r"([1-9][0-9]?)\s*([^\d\s].{0,11})?", line)
                    if servings:
                        values["servings"] = int(servings[1])
                        values["serving_unit"] = servings[2] or ""
                        continue
                values[field] = line
                continue
            if not line:
                continue
        if section == "ingredients":
            try:
                values[section].append(ingredient(ITEM_MARKER.sub("", line)))
            except ValidationError as exc:
                raise ValidationError(f"第 {number} 行：{exc.messages[0]}") from exc
        elif section == "steps":
            step = ITEM_MARKER.sub("", line)
            if not step or len(step) > 4000:
                raise ValidationError(f"第 {number} 行的步骤须有做法，且最多 4000 字。")
            values[section].append({"text": step})
        elif section == "body":
            tips.append(line)
        else:
            raise ValidationError(f"第 {number} 行未识别，请使用「菜名：」或示例中的字段名。")
    if len(values["ingredients"]) > 100 or len(values["steps"]) > 100:
        raise ValidationError("食材和步骤各最多 100 行。")
    if tips:
        values["body"] = "\n".join(tips)
    if not any(values.values()):
        raise ValidationError("请填写至少一项菜谱内容。")
    return values
