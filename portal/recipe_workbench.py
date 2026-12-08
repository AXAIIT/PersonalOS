from datetime import timedelta
from uuid import uuid4, uuid5

from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .content import Conflict, write
from .desk import admin
from .models import Record
from .recipe_data import NAMESPACE, can_plan, recipe_for, uuid_string
from .recipe_kitchen import (MEALS, STATUSES, clean_source, day, digest, display_line, manual_line,
                             merge_lines, portions, shopping_key, shopping_lines, snapshot, validate_private)


def expected(value):
    if str(value).isdigit() and len(str(value)) <= 10:
        return int(value)
    raise ValidationError("页面版本无效，请重新加载。")


def recipes():
    for record in Record.objects.filter(kind="recipes", deleted=False).order_by("title", "id"):
        data = record.live or record.draft
        recipe = recipe_for(data)
        if can_plan(data):
            yield {"id": str(record.pk), "title": data["title"], "live": bool(record.live),
                   "servings": recipe["servings"], "unit": recipe["serving_unit"],
                   "cover": recipe["cover"], "has_ingredients": bool(recipe["ingredients"])}


def private_save(key, kind, data, base, deleted=False):
    validate_private(kind, data, None)
    return write(key, kind, data, None, deleted, base, "delete" if deleted else "draft")


@transaction.atomic
def save_slot(post):
    slots = Record.objects.filter(kind="recipe_meal")
    if post.get("action") == "slot-add":
        previous = slots.order_by("-draft__number").first()
        number = (previous.draft["number"] if previous else 0) + 1
        key = uuid5(NAMESPACE, f"recipe-meal:{number}")
        return private_save(key, "recipe_meal", {"title": f"第 {number} 餐", "number": number}, 0)
    key = post.get("slot")
    if not uuid_string(key):
        raise ValidationError("请选择要移除的餐次。")
    slot = get_object_or_404(slots, pk=key, deleted=False)
    if Record.objects.filter(kind="recipe_plan", deleted=False, draft__slot=key).exists():
        raise ValidationError("请先移除这一餐里的菜品。")
    return private_save(slot.pk, slot.kind, slot.draft, expected(post.get("base_version")), deleted=True)


@transaction.atomic
def save_plan(post):
    action = post.get("action")
    record = None
    if action in {"edit", "refresh", "delete"} and uuid_string(post.get("id")):
        record = get_object_or_404(Record, kind="recipe_plan", pk=post["id"], deleted=False)
    elif action != "add":
        raise ValidationError("餐单操作无效。")
    base = expected(post.get("base_version", "0"))
    if record and action == "delete":
        return private_save(record.pk, record.kind, record.draft, base, deleted=True)
    if record and action == "edit":
        recipe = record.draft["recipe"]
    else:
        source = record.draft["recipe"]["recipe_id"] if record else post.get("recipe")
        if not uuid_string(source):
            raise ValidationError("请选择一道菜谱。")
        found = Record.objects.filter(kind="recipes", deleted=False, pk=source).first()
        if found is None:
            raise ValidationError("来源菜谱已经删除或尚未同步。")
        recipe = snapshot(found)
    target = portions(post.get("target"), recipe)
    data = {"title": recipe["title"], "recipe": recipe, "target": target}
    slot = post.get("slot")
    if slot:
        if not uuid_string(slot) or not Record.objects.filter(kind="recipe_meal", pk=slot, deleted=False).exists():
            raise ValidationError("排餐餐次已移除或不存在。")
        data["slot"] = slot
    else:
        data.update(date=day(post.get("date")).isoformat(), meal=post.get("meal"))
    return private_save(record.pk if record else uuid4(), "recipe_plan", data, base)


@admin
@never_cache
@require_http_methods(["GET", "POST"])
def plan(request):
    current = timezone.localdate()
    submitted = request.POST if request.method == "POST" else {}
    try:
        picked = day(request.GET["week"]) if "week" in request.GET else current
    except ValidationError:
        picked = current
    monday = picked - timedelta(days=picked.weekday())
    sunday = monday + timedelta(days=6)
    flex = request.GET.get("mode") == "meals" or submitted.get("mode") == "meals"
    plan_url = reverse("recipe-plan")
    if request.method == "POST":
        try:
            action = submitted.get("action", "")
            if action in {"slot-add", "slot-delete"}:
                slot = save_slot(submitted)
                messages.success(request, "餐次已保存。" if not slot.deleted else "已移除餐次。")
                return redirect(plan_url + "?mode=meals" + ("" if slot.deleted else f"&slot={slot.pk}"))
            entry = save_plan(submitted)
            messages.success(request, "餐单已保存。")
            if "slot" in entry.draft:
                return redirect(plan_url + "?mode=meals&slot=" + entry.draft["slot"])
            return redirect(plan_url + "?week=" + entry.draft["date"])
        except (Conflict, ValidationError) as exc:
            messages.error(request, " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc))
    records = Record.objects.filter(kind="recipe_plan", deleted=False).order_by("updated", "pk")
    choices = list(recipes())
    available = {record["id"]: record for record in choices}
    days, slots, active_slot = [], [], None
    if flex:
        slots = list(Record.objects.filter(kind="recipe_meal", deleted=False).order_by("draft__number", "id"))
        key = submitted.get("slot") or request.GET.get("slot")
        active_slot = next((slot for slot in slots if str(slot.pk) == key), slots[0] if slots else None)
        records = records.filter(draft__slot=str(active_slot.pk)) if active_slot else records.none()
    else:
        if "week" not in request.GET:
            picked = current
        days = [{"date": monday + timedelta(days=index)} for index in range(7)]
        week_records = records.filter(draft__date__gte=monday.isoformat(), draft__date__lte=sunday.isoformat())
        for group in week_records.values("draft__date").annotate(count=Count("id")).order_by():
            days[(day(group["draft__date"]) - monday).days]["count"] = group["count"]
        records = records.filter(draft__date=picked.isoformat())
    entries = []
    for record in records:
        data = record.draft
        source = data["recipe"]["recipe_id"]
        values = submitted if submitted.get("id") == str(record.pk) else {}
        item = available.get(source, {})
        entry = {"id": record.pk, "version": record.version, **data, "source_exists": source in available,
                 "source_live": item.get("live"), "source": source, "cover": item.get("cover"),
                 "input_date": values.get("date", data.get("date")), "input_meal": values.get("meal", data.get("meal")),
                 "input_target": values.get("target", data["target"]), "meal_label": MEALS.get(data.get("meal"))}
        entries.append(entry)
    if not flex:
        entries.sort(key=lambda entry: list(MEALS).index(entry["meal"]))
    selected = submitted.get("recipe", request.GET.get("recipe", ""))
    return render(request, "desk/recipe_plan.html", {
        "days": days, "meals": MEALS.items(), "start": monday, "end": sunday, "picked": picked,
        "today": current, "flex": flex, "slots": slots, "active_slot": active_slot, "entries": entries,
        "editing": submitted.get("id"),
        "previous": monday - timedelta(days=7), "next": monday + timedelta(days=7),
        "recipes": choices, "selected": selected, "selected_recipe": available.get(selected),
        "selected_date": submitted.get("date") if submitted.get("action") == "add" else
                         picked.isoformat(),
        "selected_meal": submitted.get("meal", "dinner"), "selected_target": submitted.get("target"),
    })


def proposed_list(values):
    source, entries, title = clean_source(values)
    key = shopping_key(source)
    current = Record.objects.filter(kind="recipe_list", pk=key).first()
    old = current.draft["lines"] if current and not current.deleted else []
    generated = shopping_lines(entries)
    incomplete = list(dict.fromkeys(recipe["title"] for _, recipe, _ in entries if recipe.get("menu_only")))
    if not generated and current is None:
        raise ValidationError("所选来源没有可采购的食材。" + (" 菜单条目的食材可以在菜谱页补充。" if incomplete else ""))
    version = current.version if current else 0
    ticket = signing.dumps({"source": source, "version": version, "digest": digest(entries)}, salt="recipe-shopping")
    old_by_key = {row["id"]: row for row in old if not row.get("manual")}
    new_keys = {row["id"] for row in generated}
    rows = []
    for row in generated:
        prior = old_by_key.get(row["id"])
        changed = prior and any(prior[field] != row[field] for field in ("amount", "unit", "note"))
        rows.append({**display_line(row), "changed": changed, "new": prior is None})
    return {"title": title, "ticket": ticket, "rows": rows, "incomplete": incomplete,
            "optional": any(row["optional"] for row in rows),
            "removed": [display_line(row) for key, row in old_by_key.items() if key not in new_keys],
            "include_optional": current.draft.get("include_optional", False) if current else False}


@transaction.atomic
def confirm_list(post):
    signed = signing.loads(post.get("ticket", ""), salt="recipe-shopping", max_age=3600)
    source, entries, title = clean_source(signed["source"])
    key = shopping_key(source)
    current = Record.objects.filter(kind="recipe_list", pk=key).first()
    version = current.version if current else 0
    if version != signed["version"] or digest(entries) != signed["digest"] or source != signed["source"]:
        raise Conflict("采购来源或清单已变化，请核对新的预览后确认。")
    include_optional = post.get("optional") == "on"
    old = current.draft["lines"] if current and not current.deleted else []
    lines = merge_lines(shopping_lines(entries), old, include_optional)
    data = {"title": title, "source": source, "include_optional": include_optional, "lines": lines}
    incomplete = list(dict.fromkeys(recipe["title"] for _, recipe, _ in entries if recipe.get("menu_only")))
    if incomplete:
        data["incomplete"] = incomplete
    if current and not current.deleted and data == current.draft:
        return current
    return private_save(key, "recipe_list", data, version)


@transaction.atomic
def edit_list(post):
    key = post.get("list")
    if not uuid_string(key):
        raise ValidationError("清单编号无效。")
    record = get_object_or_404(Record, kind="recipe_list", pk=key, deleted=False)
    data = record.draft
    lines = data["lines"]
    action = post.get("action")
    if action == "manual":
        lines.append(manual_line(post.get("name", "")))
    else:
        row = next((row for row in lines if row["id"] == post.get("row")), None)
        if row is None:
            raise ValidationError("采购项已变化，请刷新页面。")
        if action == "status" and post.get("status") in STATUSES:
            row["status"] = post["status"]
        elif action == "rename" and row.get("manual"):
            row["name"] = manual_line(post.get("name", ""))["name"]
        elif action == "remove" and row.get("manual"):
            lines.remove(row)
        else:
            raise ValidationError("采购操作无效。")
    return private_save(record.pk, record.kind, data, expected(post.get("base_version")))


@admin
@never_cache
@require_http_methods(["GET", "POST"])
def shopping(request):
    record_key = request.GET.get("list")
    preview = None
    manual_value = ""
    list_url = reverse("recipe-shopping")
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "preview":
                preview = proposed_list(request.POST)
            else:
                result = confirm_list(request.POST) if action == "confirm" else edit_list(request.POST)
                return redirect(list_url + f"?list={result.pk}")
        except (Conflict, ValidationError, signing.BadSignature) as exc:
            record_key = request.POST.get("list") or record_key
            manual_value = request.POST.get("name", "")
            messages.error(request, " ".join(exc.messages) if isinstance(exc, ValidationError) else
                           str(exc) if isinstance(exc, Conflict) else "预览已过期，请重新生成。")
            if action == "confirm":
                try:
                    latest = signing.loads(request.POST.get("ticket", ""), salt="recipe-shopping")
                    preview = proposed_list(latest["source"])
                except (ValidationError, signing.BadSignature):
                    pass
    else:
        values = request.GET
        if record_key and request.GET.get("refresh") == "1" and uuid_string(record_key):
            found = get_object_or_404(Record, kind="recipe_list", pk=record_key, deleted=False)
            values = found.draft["source"]
        if values.get("recipe") or values.get("start") or values.get("slot"):
            try:
                preview = proposed_list(values)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
    records = Record.objects.filter(kind="recipe_list", deleted=False).order_by("-updated", "id")
    active = get_object_or_404(records, pk=record_key) if uuid_string(record_key) else None
    lines = [display_line(row) for row in active.draft["lines"]] if active else []
    lines.sort(key=lambda row: (row["status"] != "pending", row["optional"]))
    today = timezone.localdate()
    return render(request, "desk/recipe_shopping.html", {
        "records": records, "active_list": active, "lines": lines, "preview": preview,
        "recipes": list(recipes()), "statuses": STATUSES.items(), "manual_value": manual_value,
        "start": today - timedelta(days=today.weekday()), "end": today + timedelta(days=6 - today.weekday()),
        "copy_text": "\n".join(row["label"] for row in lines if row["status"] == "pending"),
    })
