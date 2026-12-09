"""Private meal-plan and shopping-list behavior over the record store."""

import hashlib
import json
import re
from datetime import date, datetime
from fractions import Fraction
from uuid import uuid4, uuid5

from django.core.exceptions import ValidationError

from .models import Record
from .recipe_data import (NAMESPACE, PANTRY_SEASONINGS, UNITS, can_plan, food_key, format_quantity,
                          integer, normalized, recipe_for, scaled_rows, uuid_string, validate_rows)


MEALS = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐", "snack": "加餐"}
STATUSES = {"pending": "待买", "bought": "已买", "home": "家里已有"}
FIRST_DAY, LAST_DAY = date(1900, 1, 1), date(2100, 12, 31)
MAX_MEAL_NUMBER = 9999
SEASONING_GROUPS = {"调味", "调味料", "调味品", "调料", "佐料", "蘸料", "香料"}
SEASONING_NAMES = set(PANTRY_SEASONINGS) | {
    "葱", "葱花", "葱段", "香葱", "大蒜", "蒜头", "蒜瓣", "蒜末", "蒜泥", "生姜", "姜片", "姜丝", "姜末",
    "耗油", "食盐", "白砂糖", "砂糖", "生抽", "老抽", "酱油", "香油", "芝麻油", "食用油", "植物油",
    "料酒", "白胡椒", "白胡椒粉", "胡椒粉", "味精", "鸡精", "米醋", "陈醋", "白醋", "香醋",
}
COOKING_WATER = {"水", "清水", "温开水", "冷水", "开水", "温水", "凉白开", "沸水"}
PANTRY_CHOICES = {str(uuid5(NAMESPACE, f"pantry:{name}")): name for name in PANTRY_SEASONINGS}
MANUAL_SOURCE = {"manual": True}
# Legacy ingredients can contain an entire line, such as “盐少许”.
STAPLE_AMOUNT = re.compile(r"\s|[0-9½¼¾]|适量|少许|约|若干|[（(：:]")


def day(value):
    try:
        result = date.fromisoformat(value)
        if result.isoformat() == value and FIRST_DAY <= result <= LAST_DAY:
            return result
    except (TypeError, ValueError):
        pass
    raise ValidationError("请输入有效的日期。")


def active_meals():
    return Record.objects.filter(kind="recipe_meal", deleted=False, draft__archive__isnull=True).order_by("draft__number", "pk")


def archived_meals():
    return Record.objects.filter(kind="recipe_meal", deleted=False, draft__archive__id__isnull=False)


def numbered_meals(archive=None):
    meals = active_meals() if archive is None else archived_meals().filter(draft__archive__id=archive).order_by("draft__number", "pk")
    return [{**record, "title": f"第 {number} 餐"} for number, record in
            enumerate(meals.values("id", "version"), start=1)]


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def snapshot(record):
    data = record.live or record.draft
    recipe = recipe_for(data)
    if not can_plan(data):
        raise ValidationError("请先补齐菜谱的食材和做法。")
    return {"recipe_id": str(record.pk), "title": data["title"], "revision": digest(data),
            "servings": recipe["servings"], "serving_unit": recipe["serving_unit"],
            "ingredients": recipe["ingredients"], "menu_only": data.get("menu_only", False)}


def pantry_snapshot(key):
    name = PANTRY_CHOICES[key]
    ingredients = [{"id": key, "name": name, "raw": "", "amount": "", "unit": "", "group": "佐料", "optional": False}]
    return {"recipe_id": key, "title": name, "revision": digest(ingredients),
            "servings": None, "serving_unit": "", "ingredients": ingredients}


def portions(value, recipe):
    if recipe["servings"] is None:
        return None
    count = integer(value) if value else recipe["servings"]
    if count is None:
        raise ValidationError("份量应为 1 到 99 的整数。")
    return count


def range_days(start, end):
    first, last = day(start), day(end)
    if not 0 <= (last - first).days <= 30:
        raise ValidationError("请选择最多 31 天的范围，结束日期须晚于或等于开始日期。")
    return first, last


def clean_source(values, *, published_only=False):
    if values.get("slot"):
        key = values["slot"]
        if not uuid_string(key):
            raise ValidationError("餐次编号无效。")
        archived = archived_meals().filter(pk=key).first()
        title = archived.title if archived else next(
            (slot["title"] for slot in numbered_meals() if str(slot["id"]) == key), None)
        if title is None:
            raise ValidationError("餐次已移除或尚未同步。")
        entries = Record.objects.filter(kind="recipe_plan", deleted=False, draft__slot=key).order_by("pk")
        return {"slot": key}, [(str(rec.pk), rec.draft["recipe"], rec.draft["target"]) for rec in entries], (
            title + " · 采购清单")
    if values.get("recipe"):
        key = values["recipe"]
        if not uuid_string(key):
            raise ValidationError("菜谱编号无效。")
        records = Record.objects.filter(kind="recipes", pk=key, deleted=False)
        record = (records.filter(live__isnull=False) if published_only else records).first()
        if record is None:
            raise ValidationError("来源菜谱已删除或尚未同步。")
        recipe = snapshot(record)
        target = portions(values.get("servings"), recipe)
        return {"recipe": key, "servings": target}, [(key, recipe, target)], recipe["title"][:232] + " · 采购清单"
    first, last = range_days(values.get("start"), values.get("end"))
    source = {"start": first.isoformat(), "end": last.isoformat()}
    entries = Record.objects.filter(kind="recipe_plan", deleted=False,
                                    draft__date__gte=source["start"], draft__date__lte=source["end"])
    return source, [(str(rec.pk), rec.draft["recipe"], rec.draft["target"]) for rec in entries.order_by("pk")], (
        f"{first:%Y-%m-%d} 至 {last:%Y-%m-%d} · 采购清单")


def shopping_key(source):
    return uuid5(NAMESPACE, f"shopping:{digest(source)}")


def purchase_name(name):
    return food_key(STAPLE_AMOUNT.split(normalized(name), maxsplit=1)[0])


def purchase_seasoning(row):
    return bool(row.get("seasoning") or purchase_name(row["name"]) in SEASONING_NAMES)


def listed_purchase_rows(rows, *, include_seasonings=False):
    return [row for row in rows if row.get("manual") or (
        purchase_name(row["name"]) not in COOKING_WATER and (include_seasonings or not purchase_seasoning(row)))]


def shopping_lines(entries, *, include_seasonings=False):
    rows = {}
    for entry, recipe, target in entries:
        for ingredient in scaled_rows(recipe, target):
            name = ingredient["name"] or ingredient["raw"]
            purchase_label = purchase_name(name)
            named_seasoning = purchase_label in SEASONING_NAMES
            seasoning = named_seasoning or normalized(ingredient.get("group", "")) in SEASONING_GROUPS
            if purchase_label in COOKING_WATER or (seasoning and not include_seasonings):
                continue
            unit, factor = UNITS.get(ingredient["unit"], ("", 1))
            amount = ingredient["scaled"]
            identity = ([food_key(name), unit, ingredient["optional"]] if amount else
                        [entry, ingredient["id"], ingredient["optional"]])
            if seasoning and not named_seasoning:
                identity.insert(0, "seasoning")
            key = str(uuid5(NAMESPACE, f"shopping-line:{digest(identity)}"))
            row = rows.setdefault(key, {"id": key, "name": name, "amount": "", "unit": unit,
                                       "note": ingredient["raw"] if ingredient["name"] else "",
                                       "sources": [], "optional": ingredient["optional"], "status": "pending"})
            if seasoning:
                row["seasoning"] = True
            if amount:
                row["amount"] = str(Fraction(row["amount"] or 0) + amount * factor)
            if recipe["title"] not in row["sources"]:
                row["sources"].append(recipe["title"])
    return list(rows.values())


def merge_lines(generated, old, include_optional, *, include_seasonings=False):
    previous = {row["id"]: row for row in old}
    result = []
    for row in generated:
        if row.get("seasoning") and not include_seasonings:
            continue
        if not row.get("seasoning") and row["optional"] and not include_optional:
            continue
        prior = previous.get(row["id"])
        if prior and all(prior[key] == row[key] for key in ("amount", "unit", "note")):
            row = {**row, "status": prior["status"]}
        result.append(row)
    return result + [row for row in old if row.get("manual")]


def display_line(row):
    amount = Fraction(row["amount"]) if row["amount"] else None
    unit = row["unit"]
    if amount and amount >= 1000 and unit in {"克", "毫升"}:
        amount /= 1000
        unit = "千克" if unit == "克" else "升"
    label = " ".join(filter(None, (row["name"], format_quantity(amount) if amount else "", unit)))
    if row["note"]:
        label += " · " + row["note"]
    return {**row, "label": label}


def manual_line(name):
    name = name.strip()
    if not name or len(name) > 240:
        raise ValidationError("请输入 1 到 240 个字符的采购项。")
    return {"id": str(uuid4()), "name": name, "amount": "", "unit": "", "note": "",
            "optional": False, "status": "pending", "sources": [], "manual": True}


def validate_private(kind, data, live):
    if live is not None or not isinstance(data, dict) or not isinstance(data.get("title"), str):
        raise ValidationError("餐单和采购清单只能保存为私有记录。")
    if not data["title"].strip() or len(data["title"]) > 240:
        raise ValidationError("私有记录名称无效。")
    if kind == "recipe_meal":
        if type(data.get("number")) is not int or not integer(data["number"], MAX_MEAL_NUMBER):
            raise ValidationError("餐次编号无效。")
        if "archive" in data:
            archive = data["archive"]
            try:
                if not isinstance(archive, dict) or set(archive) != {"id", "at"} or not uuid_string(archive["id"]):
                    raise ValueError
                if datetime.fromisoformat(archive["at"]).utcoffset() is None:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise ValidationError("排餐归档信息无效。") from exc
        return
    if kind == "recipe_plan":
        if "slot" in data:
            if not uuid_string(data["slot"]) or "date" in data or "meal" in data:
                raise ValidationError("按餐排餐的餐次无效。")
        else:
            day(data.get("date"))
            if data.get("meal") not in MEALS:
                raise ValidationError("周餐单餐次无效。")
        recipe = data.get("recipe")
        if not isinstance(recipe, dict) or not uuid_string(recipe.get("recipe_id")):
            raise ValidationError("餐次或菜谱来源无效。")
        if not isinstance(recipe.get("title"), str) or not isinstance(recipe.get("serving_unit"), str):
            raise ValidationError("餐单菜谱快照无效。")
        if recipe.get("servings") is not None and not integer(recipe["servings"]):
            raise ValidationError("餐单基准份量无效。")
        if data.get("target") != portions(data.get("target"), recipe):
            raise ValidationError("餐单目标份量无效。")
        validate_rows(recipe.get("ingredients"))
        return
    source = data.get("source")
    if not isinstance(source, dict):
        raise ValidationError("采购来源无效。")
    if set(source) == {"manual"} and source["manual"] is True:
        pass
    elif "slot" in source:
        if set(source) != {"slot"} or not uuid_string(source["slot"]):
            raise ValidationError("采购餐次无效。")
    elif "recipe" in source:
        if not uuid_string(source["recipe"]) or (source.get("servings") is not None and not integer(source["servings"])):
            raise ValidationError("单道菜的采购来源无效。")
    else:
        range_days(source.get("start"), source.get("end"))
    if type(data.get("include_seasonings", False)) is not bool:
        raise ValidationError("采购佐料设置无效。")
    lines = data.get("lines")
    if not isinstance(lines, list) or len(lines) > 3000:
        raise ValidationError("采购清单最多 3000 项。")
    identifiers = set()
    for row in lines:
        if not isinstance(row, dict) or not uuid_string(row.get("id")) or row["id"] in identifiers:
            raise ValidationError("采购项编号无效。")
        identifiers.add(row["id"])
        if (row.get("status") not in STATUSES or not isinstance(row.get("name"), str) or not row["name"].strip()
                or len(row["name"]) > 500 or row.get("unit") not in {"", *UNITS}):
            raise ValidationError("采购项格式无效。")
        for field, limit in (("amount", 100), ("note", 500)):
            if not isinstance(row.get(field), str) or len(row[field]) > limit:
                raise ValidationError("采购项用量或说明无效。")
        if (type(row.get("seasoning", False)) is not bool or type(row.get("optional")) is not bool
                or not isinstance(row.get("sources"), list)) or any(
                not isinstance(name, str) or len(name) > 240 for name in row["sources"]):
            raise ValidationError("采购项来源无效。")
        if row["amount"]:
            try:
                if Fraction(row["amount"]) <= 0:
                    raise ValueError
            except (ValueError, ZeroDivisionError) as exc:
                raise ValidationError("采购项数量无效。") from exc
