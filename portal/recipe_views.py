import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode

from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from . import public
from .access import owner_required as admin
from .content import register_asset, store_blob
from .feeds import collection_batch
from .models import Record
from .recipe_data import (PANTRY_SEASONINGS, SPLIT, can_plan, food_key, integer, match_recipe, normalized, recipe_for,
                          recipe_search_rank, recipe_search_words, scaled_rows, taxonomy_terms, uuid_string)
from .recipe_forms import RecipeImageForm
from .recipe_import import canonical_url, import_url
from .recipe_kitchen import PANTRY_CHOICES
from .recipe_text import parse_recipe_text


def file_url(key):
    return reverse("public-file", args=[key]) if key else ""


@require_safe
def listing(request):
    module = public.get_module("recipes")
    q = request.GET.get("q", "")[:240].strip()
    words = recipe_search_words(q)
    category = request.GET.get("category", "")[:100].strip()
    tag = normalized(request.GET.get("tag", "")[:100])
    have = request.GET.get("have", "")[:800].strip()
    available = {food_key(term) for term in SPLIT.split(have) if term.strip()}
    items, categories, tags, foods = [], set(), {}, set()
    for rec in public.public_records("recipes"):
        item = public.card(rec, rec.live)
        recipe = recipe_for(rec.live)
        item_categories = taxonomy_terms(item.get("category", ""))
        categories.update(item_categories)
        item_tags = {normalized(term): term for term in taxonomy_terms(item.get("tags", ""))}
        tags.update(item_tags)
        names = {row["name"] for row in recipe["ingredients"] if row["name"]}
        foods.update(names)
        if (category and category not in item_categories) or (tag and tag not in item_tags):
            continue
        if words:
            fields = [item.get("summary", ""), *item_categories, *item_tags, *names,
                      *(row["raw"] for row in recipe["ingredients"])]
            rank = recipe_search_rank(words, item["title"], fields)
            if rank is None:
                continue
            item["search_rank"] = rank
        item.update(total=recipe["total"], cover=file_url(recipe["cover"]),
                    category_list=item_categories, tag_list=list(item_tags.values()))
        if available:
            item["match"] = match_recipe(recipe, available)
            if rec.live.get("menu_only"):
                item["match"].update(unresolved=True, rank=2)
        items.append(item)
    if available:
        items.sort(key=lambda item: (item["match"]["rank"], len(item["match"]["missing"]),
                                     item.get("search_rank", 0), item["total"] or 10000))
    elif words:
        items.sort(key=lambda item: item["search_rank"])
    page = collection_batch(request, items, 24)
    template = "portal/recipe_batch.html" if request.GET.get("batch") == "1" else "portal/recipes.html"
    filter_groups = [
        {"key": "category", "label": "分类", "all": "全部分类", "value": category,
         "options": [(name, name, None) for name in sorted(categories)]},
        {"key": "tag", "label": "标签", "all": "全部标签", "value": tag,
         "options": [(key, label, None) for key, label in sorted(tags.items())]},
    ]
    return render(request, template, {**page, "module": module, "q": q, "category": category,
                  "tag": tag, "filter_groups": filter_groups,
                  "foods": sorted(foods.union(PANTRY_SEASONINGS)), "have": have, "active": "recipes",
                  "pantry_seasonings": PANTRY_CHOICES.items(),
                  "items": page["page"].object_list})


def presentation(request, rec, data, *, preview=False):
    recipe = recipe_for(data)
    servings = recipe["servings"]
    target = ((integer(request.GET.get("servings")) or servings) if servings else None)
    cooking = request.GET.get("mode") == "cook"
    args = {"page": 1} if preview else {}
    if target:
        args["servings"] = target
    details_url = "?" + urlencode(args) if args else request.path
    cook_url = "?" + urlencode({**args, "mode": "cook"})
    snapshot = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:20]
    ingredients = list(scaled_rows(recipe, target))
    return {"recipe": recipe, "ingredients": ingredients, "target": target, "cooking": cooking,
            "cook_url": cook_url, "details_url": details_url, "cover_url": file_url(recipe["cover"]),
            "recipe_edit_url": reverse("desk-edit", args=[rec.pk]) if not preview else "",
            "recipe_plan_url": reverse("recipe-front-plan") if not preview and can_plan(data) else "",
            "recipe_shopping_url": reverse("recipe-front-shopping") if not preview and ingredients else "",
            "menu_only": data.get("menu_only", False),
            "tag_list": taxonomy_terms(data.get("tags", "")),
            "category_list": taxonomy_terms(data.get("category", "")),
            "steps": [{**row, "url": file_url(row["image"])} for row in recipe["steps"]],
            "cook_key": f"{rec.id}:{snapshot}:{target}", "recipe_id": rec.id}


@require_safe
def detail(request, key):
    module = public.get_module("recipes")
    rec = get_object_or_404(public.public_records("recipes"), pk=key)
    return render(request, "portal/recipe_detail.html", {
        **public.detail_context(rec, rec.live), **presentation(request, rec, rec.live), "module": module,
    })


@admin
@require_POST
@never_cache
def import_recipe(request):
    url = request.POST.get("url", "").strip()
    try:
        results, resolved = import_url(url)
        original = canonical_url(url)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    matches = Record.objects.filter(deleted=False, kind="recipes",
                                    draft__recipe__canonical_url__in=[original, resolved])
    current = request.POST.get("current")
    if uuid_string(current):
        matches = matches.exclude(pk=current)
    duplicate = matches.first()
    return JsonResponse({"recipes": results, "canonical_url": resolved,
                         "existing": reverse("desk-edit", args=[duplicate.pk]) if duplicate else ""})


@admin
@require_POST
@never_cache
def import_recipe_text(request):
    try:
        fields = parse_recipe_text(request.POST.get("text", ""))
        if fields.get("source_url"):
            fields["source_url"] = canonical_url(fields["source_url"])
    except (ValidationError, ValueError) as exc:
        return JsonResponse({"error": exc.messages[0] if isinstance(exc, ValidationError) else str(exc)}, status=400)
    return JsonResponse({"fields": fields})


@admin
@require_POST
@never_cache
def upload_recipe_image(request):
    form = RecipeImageForm(request.POST, request.FILES)
    if not form.is_valid():
        return JsonResponse({"error": form.errors["image"][0]}, status=400)
    upload = form.cleaned_data["image"]
    try:
        digest, size = store_blob(upload.chunks())
        asset = register_asset(Path(upload.name).name[:240], "菜谱图片", digest, size)
    except ValidationError as exc:
        return JsonResponse({"error": exc.messages[0]}, status=400)
    return JsonResponse({"id": str(asset.pk), "name": asset.name, "url": file_url(asset.pk)}, status=201)
