from calendar import Calendar, monthrange
from collections import defaultdict
from datetime import timedelta
from functools import wraps
from uuid import uuid4

from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import public
from .content import Conflict, write
from .desk import admin
from .models import Record
from .recipe_data import can_plan, recipe_for, uuid_string
from .recipe_kitchen import (FIRST_DAY, LAST_DAY, MAX_MEAL_NUMBER, MEALS, STATUSES, active_meals,
                             clean_source, day, digest, display_line, listed_purchase_rows, manual_line, merge_lines,
                             numbered_meals, portions, purchase_seasoning, shopping_key, shopping_lines, snapshot,
                             validate_private)
from .recipe_views import front_workspace_allowed


def workbench_access(view):
    admin_view = admin(view)

    @wraps(view)
    def access(request, *, front=False):
        if not front:
            return admin_view(request)
        if not front_workspace_allowed(request):
            raise Http404
        public.get_module("recipes")
        return view(request, front=True)

    return access


def workbench_context(front):
    return {
        "front_workspace": front, "workspace_base": "portal/base.html" if front else "desk/base.html",
        "plan_url": reverse("recipe-front-plan" if front else "recipe-plan"),
        "shopping_url": reverse("recipe-front-shopping" if front else "recipe-shopping"),
    }


def optional_day(value, fallback=None):
    try:
        return day(value)
    except ValidationError:
        return fallback


def month_calendar(picked, today, records):
    month = picked.replace(day=1)
    days = list(Calendar().itermonthdates(month.year, month.month))
    planned = defaultdict(list)
    window = records.filter(draft__date__gte=days[0].isoformat(), draft__date__lte=days[-1].isoformat())
    for date, title in window.values_list("draft__date", "title"):
        planned[date].append(title)
    previous = (month - timedelta(days=1)).replace(day=1) if month > FIRST_DAY else None
    following = month + timedelta(days=monthrange(month.year, month.month)[1]) if month < LAST_DAY.replace(day=1) else None
    return {
        "month": month, "weekdays": "一二三四五六日",
        "navigation": [{"date": previous, "label": "上个月"}, {"date": following, "label": "下个月"}],
        "days": [{"date": date, "current": date.month == month.month, "today": date == today,
                  "enabled": FIRST_DAY <= date <= LAST_DAY, "titles": planned[date.isoformat()]}
                 for date in days],
    }


def expected(value):
    if str(value).isdigit() and len(str(value)) <= 10:
        return int(value)
    raise ValidationError("页面版本无效，请重新加载。")


def recipes(*, published_only=False):
    records = Record.objects.filter(kind="recipes", deleted=False).order_by("title", "id")
    if published_only:
        records = records.filter(live__isnull=False)
    for record in records:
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
    slots = active_meals()
    if post.get("action") == "slot-add":
        previous = slots.last()
        number = (previous.draft["number"] if previous else 0) + 1
        if number > MAX_MEAL_NUMBER:
            existing = list(slots)
            if len(existing) >= MAX_MEAL_NUMBER:
                raise ValidationError("餐次已满，请先移除空餐次。")
            for position, slot in enumerate(existing, start=1):
                if slot.draft["number"] != position:
                    data = {**slot.draft, "number": position, "title": f"第 {position} 餐"}
                    private_save(slot.id, slot.kind, data, slot.version)
            number = len(existing) + 1
        return private_save(uuid4(), "recipe_meal", {"title": f"第 {number} 餐", "number": number}, 0)
    key = post.get("slot")
    if not uuid_string(key):
        raise ValidationError("请选择要移除的餐次。")
    slot = get_object_or_404(slots, pk=key)
    if Record.objects.filter(kind="recipe_plan", deleted=False, draft__slot=key).exists():
        raise ValidationError("请先移除这一餐里的菜品。")
    return private_save(slot.pk, slot.kind, slot.draft, expected(post.get("base_version")), deleted=True)


@transaction.atomic
def save_plan(post, *, published_only=False):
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
        sources = Record.objects.filter(kind="recipes", deleted=False, pk=source)
        found = (sources.filter(live__isnull=False) if published_only else sources).first()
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


@never_cache
@workbench_access
@require_http_methods(["GET", "POST"])
def plan(request, *, front=False):
    current = timezone.localdate()
    submitted = request.POST if request.method == "POST" else {}
    picked = optional_day(request.GET.get("week"), current)
    flex = request.GET.get("mode") == "meals" or submitted.get("mode") == "meals"
    workspace = workbench_context(front)
    plan_url = workspace["plan_url"]
    if request.method == "POST":
        try:
            action = submitted.get("action", "")
            if action in {"slot-add", "slot-delete"}:
                slot = save_slot(submitted)
                messages.success(request, "餐次已保存。" if not slot.deleted else "已移除餐次。")
                return redirect(plan_url + "?mode=meals" + ("" if slot.deleted else f"&slot={slot.pk}"))
            entry = save_plan(submitted, published_only=front)
            messages.success(request, "餐单已保存。")
            if "slot" in entry.draft:
                return redirect(plan_url + "?mode=meals&slot=" + entry.draft["slot"])
            return redirect(plan_url + "?week=" + entry.draft["date"])
        except (Conflict, ValidationError) as exc:
            messages.error(request, " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc))
    records = Record.objects.filter(kind="recipe_plan", deleted=False).order_by("updated", "pk")
    choices = list(recipes(published_only=front))
    available = {record["id"]: record for record in choices}
    calendar, slots, active_slot = None, [], None
    if flex:
        slots = numbered_meals()
        key = submitted.get("slot") or request.GET.get("slot")
        active_slot = next((slot for slot in slots if str(slot["id"]) == key), slots[0] if slots else None)
        records = records.filter(draft__slot=str(active_slot["id"])) if active_slot else records.none()
    else:
        calendar = month_calendar(picked, current, records)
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
    agenda = [{"label": label, "entries": [entry for entry in entries if entry.get("meal") == key]}
              for key, label in MEALS.items()] if not flex else []
    selected = submitted.get("recipe", request.GET.get("recipe", ""))
    return render(request, "desk/recipe_plan.html", {
        **workspace, "calendar": calendar, "meals": MEALS.items(), "picked": picked,
        "today": current, "flex": flex, "slots": slots, "active_slot": active_slot, "entries": entries,
        "agenda": agenda,
        "editing": submitted.get("id"),
        "recipes": choices, "selected": selected, "selected_recipe": available.get(selected),
        "selected_date": submitted.get("date") if submitted.get("action") == "add" else
                         picked.isoformat(),
        "selected_meal": submitted.get("meal", "dinner"), "selected_target": submitted.get("target"),
    })


def proposed_list(values, *, published_only=False):
    source, entries, title = clean_source(values, published_only=published_only)
    key = shopping_key(source)
    current = Record.objects.filter(kind="recipe_list", pk=key).first()
    old = current.draft["lines"] if current and not current.deleted else []
    generated = shopping_lines(entries, include_seasonings=True)
    incomplete = list(dict.fromkeys(recipe["title"] for _, recipe, _ in entries if recipe.get("menu_only")))
    if not generated and current is None:
        raise ValidationError("所选来源没有可采购的食材。" + (" 菜单条目的食材可以在菜谱页补充。" if incomplete else ""))
    version = current.version if current else 0
    ticket = signing.dumps({"source": source, "version": version, "digest": digest([entries, generated])},
                           salt="recipe-shopping")
    include_seasonings = current.draft.get("include_seasonings", False) if current else False
    old_by_key = {row["id"]: row for row in listed_purchase_rows(old, include_seasonings=include_seasonings)
                  if not row.get("manual")}
    new_keys = {row["id"] for row in generated}
    rows = []
    for row in generated:
        prior = old_by_key.get(row["id"])
        changed = prior and any(prior[field] != row[field] for field in ("amount", "unit", "note"))
        rows.append({**display_line(row), "changed": changed, "new": prior is None})
    removed = [{**display_line(row), "seasoning": purchase_seasoning(row)}
               for key, row in old_by_key.items() if key not in new_keys]
    ingredients = [row for row in rows if not purchase_seasoning(row)]
    return {"title": title, "source": source, "ticket": ticket, "rows": ingredients, "incomplete": incomplete,
            "optional": any(row["optional"] for row in ingredients),
            "seasonings": [row for row in rows if purchase_seasoning(row)],
            "removed": [row for row in removed if not purchase_seasoning(row)],
            "removed_seasonings": [row for row in removed if purchase_seasoning(row)],
            "include_seasonings": include_seasonings,
            "include_optional": current.draft.get("include_optional", False) if current else False}


@transaction.atomic
def confirm_list(post, *, published_only=False):
    signed = signing.loads(post.get("ticket", ""), salt="recipe-shopping", max_age=3600)
    source, entries, title = clean_source(signed["source"], published_only=published_only)
    key = shopping_key(source)
    current = Record.objects.filter(kind="recipe_list", pk=key).first()
    version = current.version if current else 0
    generated = shopping_lines(entries, include_seasonings=True)
    if version != signed["version"] or digest([entries, generated]) != signed["digest"] or source != signed["source"]:
        raise Conflict("采购来源或清单已变化，请核对新的预览后确认。")
    include_optional = post.get("optional") == "on"
    include_seasonings = post.get("seasonings") == "on"
    old = current.draft["lines"] if current and not current.deleted else []
    lines = merge_lines(generated, old, include_optional, include_seasonings=include_seasonings)
    data = {"title": title, "source": source, "include_optional": include_optional, "lines": lines}
    if include_seasonings:
        data["include_seasonings"] = True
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


@never_cache
@workbench_access
@require_http_methods(["GET", "POST"])
def shopping(request, *, front=False):
    record_key = request.GET.get("list")
    values = request.POST if request.method == "POST" else request.GET
    preview = None
    manual_value = ""
    workspace = workbench_context(front)
    list_url = workspace["shopping_url"]
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "preview":
                preview = proposed_list(request.POST, published_only=front)
            else:
                result = confirm_list(request.POST, published_only=front) if action == "confirm" else edit_list(request.POST)
                return redirect(list_url + f"?list={result.pk}#shopping-list")
        except (Conflict, ValidationError, signing.BadSignature) as exc:
            record_key = request.POST.get("list") or record_key
            manual_value = request.POST.get("name", "")
            messages.error(request, " ".join(exc.messages) if isinstance(exc, ValidationError) else
                           str(exc) if isinstance(exc, Conflict) else "预览已过期，请重新生成。")
            if action == "confirm":
                try:
                    latest = signing.loads(request.POST.get("ticket", ""), salt="recipe-shopping")
                    values = latest["source"]
                    preview = proposed_list(values, published_only=front)
                except (ValidationError, signing.BadSignature):
                    pass
    else:
        if record_key and request.GET.get("refresh") == "1" and uuid_string(record_key):
            found = get_object_or_404(Record, kind="recipe_list", pk=record_key, deleted=False)
            values = found.draft["source"]
        if values.get("recipe") or values.get("slot") or ("start" in values and not request.GET.get("month")):
            try:
                preview = proposed_list(values, published_only=front)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
    records = Record.objects.filter(kind="recipe_list", deleted=False).order_by("-updated", "id")
    active = get_object_or_404(records, pk=record_key) if uuid_string(record_key) else None
    active_source = active.draft["source"] if active else {}
    if preview:
        slot_key = preview["source"].get("slot")
    elif active:
        slot_key = active_source.get("slot")
    else:
        slot_key = values.get("slot") or request.GET.get("slot")
    if slot_key:
        records = records.filter(draft__source__slot=slot_key) if uuid_string(slot_key) else records.none()
    current_titles = {str(slot["id"]): slot["title"] + " · 采购清单" for slot in numbered_meals()}
    saved_lists = [{"id": record.pk, "title": current_titles.get(record.draft["source"].get("slot"), record.title)}
                   for record in records]
    lines = []
    if active:
        saved_rows = listed_purchase_rows(active.draft["lines"], include_seasonings=active.draft.get("include_seasonings", False))
        lines = [{**display_line(row), "seasoning": purchase_seasoning(row)} for row in saved_rows]
    lines.sort(key=lambda row: (row["status"] != "pending", row["optional"]))
    context = {
        **workspace, "records": saved_lists, "active_list": active, "lines": lines, "preview": preview,
        "active_list_title": current_titles.get(active_source.get("slot"), active.title) if active else "",
        "meal_purchase": bool(slot_key), "meal_slot": slot_key if uuid_string(slot_key) else "",
        "statuses": STATUSES.items(), "manual_value": manual_value,
        "copy_text": "\n".join(row["label"] for row in lines if row["status"] == "pending"),
    }
    if not slot_key:
        today = timezone.localdate()
        selected_range = values if "start" in values or "end" in values else active_source
        range_start = optional_day(selected_range.get("start")) if "start" in selected_range else today
        range_end = optional_day(selected_range.get("end")) if "end" in selected_range else today
        focus = optional_day(request.GET.get("month"), range_start or range_end or today)
        context.update({
            "recipes": list(recipes(published_only=front)), "start": range_start, "end": range_end, "today": today,
            "first_day": FIRST_DAY, "last_day": LAST_DAY,
            "calendar": month_calendar(focus, today, Record.objects.filter(kind="recipe_plan", deleted=False)),
        })
    return render(request, "desk/recipe_shopping.html", context)
