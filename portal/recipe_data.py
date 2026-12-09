"""Recipe snapshots, ingredient matching and exact quantity arithmetic."""

import re
import unicodedata
from decimal import Decimal, localcontext
from fractions import Fraction
from uuid import UUID, uuid5

from django.core.exceptions import ValidationError


SCHEMA = 2
PRIVATE_KINDS = {"recipe_plan", "recipe_list", "recipe_meal"}
NAMESPACE = UUID("0f91bec7-300f-41d5-8c27-e3cca8e1bdcb")
UNITS = {
    "克": ("克", 1), "千克": ("克", 1000),
    "毫升": ("毫升", 1), "升": ("毫升", 1000),
    **{unit: (unit, 1) for unit in ("个", "瓣", "根", "片", "只", "块", "汤匙", "茶匙")},
}
UNIT_ALIASES = {"g": "克", "kg": "千克", "ml": "毫升", "l": "升", "公斤": "千克"}
ALIASES = {"西红柿": "番茄", "土豆": "马铃薯", "洋芋": "马铃薯", "玉米棒": "玉米",
           "包菜": "卷心菜", "圆白菜": "卷心菜", "香葱": "小葱", "鸡子": "鸡蛋", "耗油": "蚝油"}
PANTRY_SEASONINGS = ("小葱", "蒜", "姜", "蚝油", "盐", "白糖", "花生油")
SEARCH_ALIASES = {**ALIASES, "青瓜": "黄瓜", "蕃茄": "番茄"}
SEARCH_ALIAS = re.compile("|".join(sorted(SEARCH_ALIASES, key=len, reverse=True)))
SEARCH_WORD = re.compile(r"[^\W_]+")
SPLIT = re.compile(r"[,，、;；\n]+")
QUANTITY = re.compile(r"[0-9]{1,8}(?:\.[0-9]{1,6}|/[0-9]{1,8})?")
VULGAR = str.maketrans({"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3"})


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def taxonomy_terms(value):
    terms = {}
    for part in SPLIT.split(value or ""):
        label = part.strip()
        if label:
            terms.setdefault(normalized(label), label)
    return list(terms.values())


def food_key(value):
    value = normalized(value)
    return ALIASES.get(value, value)


def recipe_search_words(value):
    value = SEARCH_ALIAS.sub(lambda match: SEARCH_ALIASES[match[0]], normalized(value))
    return SEARCH_WORD.findall(value)


def recipe_search_rank(words, title, fields):
    title = "".join(recipe_search_words(title))
    if "".join(words) == title:
        return 0
    metadata = ["".join(recipe_search_words(field)) for field in fields]
    ranks = []
    for word in words:
        remaining = iter(title)
        if word in title:
            ranks.append(1)
        elif any(word in value for value in metadata):
            ranks.append(2)
        elif all(char in remaining for char in word):
            ranks.append(3)
        elif len(word) >= 4 and any(
            sum(left != right for left, right in zip(word, title[start:start + len(word)])) == 1
            for start in range(len(title) - len(word) + 1)
        ):
            ranks.append(4)
        else:
            return None
    return max(ranks)


def unit_key(value):
    value = normalized(value)
    return UNIT_ALIASES.get(value, value)


def quantity(value):
    value = normalized(value.translate(VULGAR)).replace("⁄", "/")
    if not QUANTITY.fullmatch(value):
        raise ValueError("请输入正整数、小数或分数，例如 1/2。")
    try:
        result = Fraction(value)
    except ZeroDivisionError as exc:
        raise ValueError("分数的分母必须大于零。") from exc
    if result <= 0:
        raise ValueError("用量必须大于零。")
    return result


def format_quantity(value):
    denominator = value.denominator
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    if denominator != 1 or value.denominator == 1:
        return str(value)
    with localcontext() as context:
        context.prec = len(str(abs(value.numerator))) + len(str(value.denominator)) * 4 + 2
        return format(Decimal(value.numerator) / Decimal(value.denominator), "f")


def integer(value, maximum=99):
    try:
        if isinstance(value, bool) or not re.fullmatch(r"[0-9]{1,8}", str(value)):
            return None
        number = int(value)
        return number if 1 <= number <= maximum else None
    except ValueError:
        return None


def legacy_recipe(data):
    servings = data.get("servings", "")
    basis = re.fullmatch(r"\s*(\d{1,2})\s*(人|份|个)?\s*", servings)
    duration = data.get("duration", "")
    total = re.fullmatch(r"\s*(\d{1,4})\s*(?:分钟|min)\s*", duration)
    return {
        "schema": SCHEMA, "servings": integer(basis[1]) if basis else None,
        "serving_unit": (basis[2] or "份") if basis else "", "serving_text": servings,
        "prep": None, "cook": None, "total": integer(total[1], 9999) if total else None,
        "time_note": duration, "cover": "", "source_url": "", "source_name": "",
        "imported": False, "public_use": False, "ingredients": [
            {"id": str(uuid5(NAMESPACE, f"ingredient:{index}:{line}")), "raw": line,
             "name": "", "amount": "", "unit": "", "group": "", "optional": False}
            for index, line in enumerate(data.get("ingredients", "").splitlines()) if line.strip()
        ],
        "steps": [
            {"id": str(uuid5(NAMESPACE, f"step:{index}:{line}")), "text": line, "seconds": None, "image": ""}
            for index, line in enumerate(data.get("steps", "").splitlines()) if line.strip()
        ],
    }


def recipe_for(data):
    return data.get("recipe") or legacy_recipe(data)


def can_plan(data):
    recipe = recipe_for(data)
    return bool(data.get("menu_only") or (recipe["ingredients"] and recipe["steps"]))


def uuid_string(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def validate_rows(rows, *, steps=False):
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValidationError("食材和步骤各最多 100 行。")
    identifiers = set()
    for row in rows:
        if not isinstance(row, dict) or not uuid_string(row.get("id")) or row["id"] in identifiers:
            raise ValidationError("食材或步骤的行编号无效。")
        identifiers.add(row["id"])
        fields = {"text": 4000, "image": 36} if steps else {
            "raw": 500, "name": 100, "amount": 32, "unit": 12, "group": 80,
        }
        for field, limit in fields.items():
            if not isinstance(row.get(field), str) or len(row[field]) > limit:
                raise ValidationError("食材或步骤的文本格式无效。")
        if steps:
            seconds = row.get("seconds")
            if not row["text"].strip() or (seconds is not None and not integer(seconds, 86400)):
                raise ValidationError("请填写步骤文字，并输入有效的计时秒数。")
            if row["image"] and not uuid_string(row["image"]):
                raise ValidationError("步骤图片编号无效。")
        else:
            if not (row["raw"].strip() or row["name"].strip()) or type(row.get("optional")) is not bool:
                raise ValidationError("请填写食材名称或原文。")
            if row["amount"]:
                try:
                    quantity(row["amount"])
                except ValueError as exc:
                    raise ValidationError(str(exc)) from exc
                if not row["name"].strip() or row["unit"] not in UNITS:
                    raise ValidationError("可换算的食材须填写名称，并选择明确的单位。")


def validate_recipe(data, *, published=False):
    if type(data.get("menu_only", False)) is not bool or (data.get("menu_only") and "recipe" not in data):
        raise ValidationError("菜单条目须使用结构化菜谱格式。")
    if "recipe" not in data:
        if published and not all(str(data.get(key, "")).strip() for key in ("ingredients", "steps")):
            raise ValidationError("公开前请至少填写一条食材和一个步骤。")
        return
    recipe = data["recipe"]
    if not isinstance(recipe, dict) or recipe.get("schema") != SCHEMA:
        raise ValidationError("菜谱数据版本无效。")
    for field, maximum in (("servings", 99), ("prep", 9999), ("cook", 9999), ("total", 9999)):
        value = recipe.get(field)
        if value is not None and (type(value) is not int or not integer(value, maximum)):
            raise ValidationError("份量或用时超出允许范围。")
    for field, limit in (("serving_unit", 12), ("serving_text", 100), ("time_note", 300),
                         ("cover", 36), ("source_url", 2000), ("source_name", 160)):
        if not isinstance(recipe.get(field), str) or len(recipe[field]) > limit:
            raise ValidationError("菜谱文本字段格式无效。")
    if recipe["servings"] and not recipe["serving_unit"].strip():
        raise ValidationError("有数值份量时请填写单位。")
    if recipe["cover"] and not uuid_string(recipe["cover"]):
        raise ValidationError("封面编号无效。")
    if any(type(recipe.get(field)) is not bool for field in ("imported", "public_use")):
        raise ValidationError("菜谱来源状态无效。")
    validate_rows(recipe.get("ingredients"))
    validate_rows(recipe.get("steps"), steps=True)
    if published and not data.get("menu_only") and (not recipe["ingredients"] or not recipe["steps"]):
        raise ValidationError("公开前请至少填写一条食材和一个步骤。")
    if published and (recipe["imported"] or recipe["source_url"]) and not recipe["public_use"]:
        raise ValidationError("请先确认引用内容可以公开使用。")


def image_references(data):
    recipe = (data or {}).get("recipe")
    if not isinstance(recipe, dict):
        return set()
    return {key for key in [recipe.get("cover"), *(row.get("image") for row in recipe.get("steps", []))] if key}


def match_recipe(recipe, available):
    required = [row for row in recipe["ingredients"] if not row["optional"]]
    missing = {food_key(row["name"]): row["name"] for row in required
               if row["name"] and food_key(row["name"]) not in available}
    unresolved = not recipe["ingredients"] or any(not row["name"] for row in required)
    return {"missing": list(missing.values()), "unresolved": unresolved,
            "rank": 2 if unresolved else int(bool(missing))}


def scaled_rows(recipe, target):
    ratio = Fraction(target, recipe["servings"]) if target and recipe["servings"] else Fraction(1)
    for row in recipe["ingredients"]:
        amount = quantity(row["amount"]) * ratio if row["amount"] else None
        yield {**row, "scaled": amount, "display": format_quantity(amount) if amount else ""}
