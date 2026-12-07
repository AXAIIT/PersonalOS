from datetime import timedelta
from uuid import uuid4

from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .content import Conflict, write
from .desk import admin
from .models import Record
from .recipe_data import recipe_for, uuid_string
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
        if recipe["steps"] and recipe["ingredients"]:
            yield {"id": str(record.pk), "title": data["title"], "live": bool(record.live),
                   "servings": recipe["servings"], "unit": recipe["serving_unit"]}


def private_save(key, kind, data, base, deleted=False):
    validate_private(kind, data, None)
    return write(key, kind, data, None, deleted, base, "delete" if deleted else "draft")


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
    date_value = day(post.get("date")).isoformat()
    meal = post.get("meal")
    target = portions(post.get("target"), recipe)
    data = {"title": recipe["title"], "recipe": recipe, "date": date_value, "meal": meal, "target": target}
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
    if request.method == "POST":
        try:
            entry = save_plan(submitted)
            messages.success(request, "餐单已保存。")
            return redirect(reverse("recipe-plan") + "?week=" + entry.draft["date"])
        except (Conflict, ValidationError) as exc:
            messages.error(request, " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc))
    records = Record.objects.filter(kind="recipe_plan", deleted=False, draft__date__gte=monday.isoformat(),
                                    draft__date__lte=sunday.isoformat()).order_by("updated", "pk")
    choices = list(recipes())
    available = {record["id"]: record["live"] for record in choices}
    days = [{"date": monday + timedelta(days=index), "entries": []} for index in range(7)]
    for record in records:
        data = record.draft
        source = data["recipe"]["recipe_id"]
        values = submitted if submitted.get("id") == str(record.pk) else {}
        entry = {"id": record.pk, "version": record.version, **data, "source_exists": source in available,
                 "source_live": available.get(source), "source": source,
                 "input_date": values.get("date", data["date"]), "input_meal": values.get("meal", data["meal"]),
                 "input_target": values.get("target", data["target"])}
        days[(day(data["date"]) - monday).days]["entries"].append(entry)
    for entry_day in days:
        entry_day["entries"].sort(key=lambda entry: list(MEALS).index(entry["meal"]))
    return render(request, "desk/recipe_plan.html", {
        "days": days, "meals": MEALS.items(), "start": monday, "end": sunday,
        "previous": monday - timedelta(days=7), "next": monday + timedelta(days=7),
        "recipes": choices, "selected": submitted.get("recipe", request.GET.get("recipe", "")),
        "selected_date": submitted.get("date") if submitted.get("action") == "add" else
                         (current if monday <= current <= sunday else monday).isoformat(),
        "selected_meal": submitted.get("meal", "dinner"), "selected_target": submitted.get("target"),
    })


def proposed_list(values):
    source, entries, title = clean_source(values)
    key = shopping_key(source)
    current = Record.objects.filter(kind="recipe_list", pk=key).first()
    old = current.draft["lines"] if current and not current.deleted else []
    generated = shopping_lines(entries)
    if not generated and current is None:
        raise ValidationError("所选来源没有可采购的食材。")
    version = current.version if current else 0
    ticket = signing.dumps({"source": source, "version": version, "digest": digest(entries)}, salt="recipe-shopping")
    old_by_key = {row["id"]: row for row in old if not row.get("manual")}
    new_keys = {row["id"] for row in generated}
    rows = []
    for row in generated:
        prior = old_by_key.get(row["id"])
        changed = prior and any(prior[field] != row[field] for field in ("amount", "unit", "note"))
        rows.append({**display_line(row), "changed": changed, "new": prior is None})
    return {"title": title, "ticket": ticket, "rows": rows, "optional": any(row["optional"] for row in rows),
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
        if values.get("recipe") or values.get("start"):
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
