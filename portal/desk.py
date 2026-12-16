import re
import uuid
from pathlib import Path
from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST, require_safe

from . import paper_forms, paper_views, public, recipe_forms
from .access import owner_required as admin
from .catalog import CONTENT, DEFAULTS, NEW_SECTIONS, module_id, modules
from .content import Conflict, ensure_files, references, register_asset, safe_url, store_blob, write
from .feeds import collection_batch
from .finance_strategies import (COMPONENTS, STRATEGY_KEYS, STRATEGY_SLUGS, builtin_markup, builtin_strategy_draft, builtin_strategy_records,
                                 component_fields, strategy_articles, strategy_page, validate_strategy)
from .forms import AssetForm, EditorForm, StrategyArticleForm
from .models import Asset, Record, Revision
from .paper_data import folded, matching_papers, validate_paper
from .paper_metadata import MetadataError, lookup
from .recipe_data import validate_recipe
from .recipe_text import EXAMPLE as RECIPE_TEXT_EXAMPLE

CREATION_DESCRIPTIONS = {
    "knowledge": "整理概念、方法和知识条目",
    "recipes": "记录食材、用量和做法",
    "skills": "整理使用方法和示例",
    "project-plans": "记录目标、阶段和下一步",
    "second-brain": "整理笔记、心得和资料",
    "bookmarks": "保存网址和收藏理由",
    "papers": "收录书目，撰写公开解读",
    "documents": "撰写图文笔记和资料",
    "strategies": "管理、预览和发布投资策略文章",
}


@admin
@require_safe
@never_cache
def index(request, kind=None):
    if kind is None and request.GET.get("kind"):
        params = request.GET.copy()
        legacy_kind = params["kind"]
        params.pop("kind")
        if legacy_kind not in CONTENT:
            raise Http404
        url = reverse("desk-content", args=[legacy_kind])
        return redirect(f"{url}?{params.urlencode()}" if params else url)
    if kind is not None and kind not in CONTENT:
        raise Http404

    q = request.GET.get("q", "").strip()
    rows = Record.objects.filter(kind__in=CONTENT, deleted=False)
    overview = kind is None and not (q or request.GET.get("view") == "all" or "page" in request.GET or "batch" in request.GET)
    kinds = [{"key": key, "title": title, "management_title": management_title(key),
              "description": CREATION_DESCRIPTIONS[key]} for key, title in CONTENT.items()]
    if overview:
        counts = dict(rows.values("kind").annotate(total=Count("id")).values_list("kind", "total"))
        counts["strategies"] = counts.get("strategies", 0) + len(STRATEGY_KEYS) - len(builtin_strategy_records())
        for item in kinds:
            item["count"] = counts.get(item["key"], 0)
        return render(request, "desk/index.html", {"overview": True, "kinds": kinds, "page_title": "内容管理"})

    if kind == "strategies":
        rows = strategy_rows(q)
    else:
        if kind:
            rows = rows.filter(kind=kind)
        if q:
            rows = rows.filter(title__icontains=q)
        rows = rows.order_by("-updated", "id")
    batch = collection_batch(request, rows, 40)
    template = "desk/content_batch.html" if request.GET.get("batch") == "1" else "desk/index.html"
    return render(request, template, {**batch, "rows": batch["page"].object_list, "kinds": kinds,
                  "kind": kind, "kind_title": CONTENT.get(kind), "q": q, "page_title": management_title(kind) if kind else "全部内容",
                  "new_label": content_label("新建", kind) if kind else ""})


def builtin_strategy_record(key, slug):
    draft = builtin_strategy_draft(slug)
    return Record(pk=key, kind="strategies", title=draft["title"], draft=draft)


def strategy_rows(q):
    records = builtin_strategy_records()
    rows = []
    for slug, key in STRATEGY_KEYS.items():
        record = records.get(key) or builtin_strategy_record(key, slug)
        if not record.deleted and q.casefold() in record.title.casefold():
            rows.append(record)
    articles = strategy_articles()
    if q:
        articles = articles.filter(title__icontains=q)
    rows.extend(articles.order_by("-updated", "id"))
    return rows


def management_title(kind):
    return CONTENT[kind] if kind == "skills" else f"{CONTENT[kind]}管理"


def content_label(verb, kind):
    return f"{verb} Skill" if kind == "skills" else f"{verb}{NEW_SECTIONS.get(kind, CONTENT[kind])}"


@admin
@never_cache
def edit(request, key=None, kind=None):
    slug = STRATEGY_SLUGS.get(key)
    if slug:
        rec = Record.objects.filter(pk=key, kind="strategies").first()
        if rec and rec.deleted:
            raise Http404
        kind = "strategies"
    else:
        rec = get_object_or_404(Record, pk=key, kind__in=CONTENT, deleted=False) if key else None
        kind = rec.kind if rec else kind
        if kind not in CONTENT:
            raise Http404
    initial = dict(rec.draft if rec else {}, base_version=rec.version if rec else 0)
    duplicate, row_sets = None, ()
    if kind == "papers":
        form, evidence, figures = paper_forms.editor(request, initial)
        row_sets = (evidence, figures)
    elif kind == "recipes":
        form, ingredients, steps = recipe_forms.editor(request, initial)
        row_sets = (ingredients, steps)
    elif kind == "strategies":
        form = StrategyArticleForm(request.POST if request.method == "POST" else None, initial=initial, slug=slug)
    else:
        form = EditorForm(kind, request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and all([form.is_valid(), *(rows.is_valid() for rows in row_sets)]):
        data = form.payload()
        if kind == "bookmarks" and any(other.draft.get("source_url") == data["source_url"]
                for other in Record.objects.filter(kind=kind, deleted=False).exclude(pk=key)):
            messages.warning(request, "已有收藏使用同一网址。")
        try:
            with transaction.atomic():
                if kind == "papers":
                    data.update(body="", evidence=paper_forms.formset_rows(evidence), figures=paper_forms.formset_rows(figures))
                    validate_paper(data)
                    ensure_files(data)
                    if rec is None:
                        duplicate = matching_papers(data).first()
                        if duplicate:
                            raise ValidationError("这篇论文已经收录，请在已有条目中编辑。")
                if kind == "recipes":
                    data = form.recipe_payload(ingredients, steps)
                    ensure_files(data)
                    source = data["recipe"]["canonical_url"]
                    if source and Record.objects.filter(kind="recipes", deleted=False,
                            draft__recipe__canonical_url=source).exclude(pk=key).exists():
                        messages.warning(request, "已有菜谱使用同一来源网址，请核对是否重复收录。")
                rec = write(key or uuid.uuid4(), kind, data, rec.live if rec else None, False,
                            form.cleaned_data["base_version"], "draft")
            messages.success(request, "草稿已保存。")
            return redirect("desk-edit", key=rec.pk)
        except (Conflict, ValidationError) as exc:
            form.add_error(None, str(exc))
    history = Revision.objects.filter(record=rec).order_by("-number") if rec else []
    extra = {}
    if kind == "papers":
        duplicate = matching_papers(rec.draft, rec.pk).first() if rec else duplicate
        title = form["title"].value() or ""
        candidates = Record.objects.filter(kind="papers", deleted=False, title__icontains=title).exclude(pk=key)[:12] if title else []
        similar = next((item for item in candidates if folded(item.title) == folded(title)), None)
        extra = {"evidence": evidence, "figures": figures, "duplicate": duplicate or similar,
                 "identifier_duplicate": bool(duplicate)}
    elif kind == "recipes":
        extra = {"recipe_rows": (("食材", ingredients), ("制作步骤", steps)),
                 "recipe_taxonomy": recipe_forms.taxonomy_options(), "recipe_text_example": RECIPE_TEXT_EXAMPLE}
    return render(request, "desk/edit.html", {"form": form, "record": rec, "kind": kind,
                  "kind_title": management_title(kind), "history": history,
                  "personal_section": kind in NEW_SECTIONS,
                  "editor_title": content_label("编辑" if rec or slug else "新建", kind),
                  "preview_url": reverse("desk-preview", args=[key]) if rec else None,
                  "builtin_strategy": bool(slug),
                  "strategy_component_fields": component_fields(slug) if slug else {},
                  "strategy_preview_url": reverse("desk-strategy-components", args=[slug]) if slug else "",
                  "strategy_components": {key: label for key, (label, _) in COMPONENTS.get(slug, {}).items()},
                  "writing_template": kind if not rec and not slug and kind in {"documents", "strategies"} else "",
                  "asset_choices": () if kind == "strategies" else Asset.objects.filter(archived=False).order_by("name"),
                  **extra})


@admin
@require_safe
@never_cache
@xframe_options_sameorigin
def strategy_components_preview(request, slug):
    if slug not in COMPONENTS:
        raise Http404
    _, components = builtin_markup(slug)
    return render(request, "desk/strategy_components_preview.html", {
        "dca": slug == "dollar-cost-averaging",
        "components": {key: str(node) for key, node in components.items() if node is not None},
    })


@admin
@require_POST
@never_cache
def paper_metadata(request):
    try:
        data = lookup(request.POST.get("identifier", ""))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except MetadataError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    try:
        current = uuid.UUID(request.POST["current"]) if request.POST.get("current") else None
    except ValueError:
        return JsonResponse({"error": "论文编号无效。"}, status=400)
    duplicate = matching_papers(data, current).first()
    return JsonResponse({"fields": data,
                         "existing": reverse("desk-edit", args=[duplicate.pk]) if duplicate else ""})


def target_first_publication(rec):
    first_paper = rec.kind == "papers" and rec.live is None
    first_recipe = (rec.kind == "recipes" and "recipe" in rec.draft and "recipe" not in (rec.live or {}))
    return ((first_paper or first_recipe) and not settings.PROFILE.startswith("peer-")
            and (settings.DATA_ROOT / "sync.json").is_file())


def validate_paper_publication(rec):
    validate_paper(rec.draft, published=True)
    ensure_files(rec.draft)
    if matching_papers(rec.draft, rec.pk, published_only=True).exists():
        raise ValidationError("已有同一 DOI 或 arXiv 编号的公开条目，请先核对重复记录。")


def preview_signature(rec):
    return {"id": str(rec.pk), "version": rec.version, "render": settings.RELEASE}


@admin
@never_cache
@xframe_options_sameorigin
def preview(request, key):
    rec = get_object_or_404(Record, pk=key, kind__in=CONTENT, deleted=False)
    template = "portal/detail.html"
    if rec.kind == "papers":
        module = next(m for m in modules() if m.key == "papers")
        context = paper_views.detail_context(rec, rec.draft, module, preview=True)
        template = "portal/paper_detail.html"
        try:
            validate_paper_publication(rec)
        except ValidationError as exc:
            context["publish_blocker"] = " ".join(exc.messages)
    elif rec.kind == "strategies":
        template, context = strategy_page(rec.pk, rec.draft)
    else:
        context = public.detail_context(rec, rec.draft, preview=True)
        if rec.kind == "recipes":
            from . import recipe_views
            context.update(recipe_views.presentation(request, rec, rec.draft, preview=True))
            template = "portal/recipe_detail.html"
            try:
                validate_recipe(rec.draft, published=True)
                ensure_files(rec.draft)
            except ValidationError as exc:
                context["publish_blocker"] = " ".join(exc.messages)
    context.update({"record": rec, "ticket": signing.dumps(preview_signature(rec), salt="publish")})
    context["target_first_publication"] = target_first_publication(rec)
    if "page" in request.GET:
        return render(request, template, context)
    return render(request, "desk/preview.html", context)


@admin
@require_POST
@transaction.atomic
def action(request, key, action):
    rec = Record.objects.filter(pk=key, kind__in=CONTENT).first()
    slug = STRATEGY_SLUGS.get(key)
    if rec is None:
        if action != "delete" or not slug:
            raise Http404
        rec = builtin_strategy_record(key, slug)
    if rec.deleted:
        raise Http404
    draft, live, deleted = rec.draft, rec.live, False
    try:
        expected = int(request.POST.get("base_version", "-1"))
        if action == "publish":
            ticket = signing.loads(request.POST.get("ticket", ""), salt="publish", max_age=86400)
            if ticket != preview_signature(rec):
                raise Conflict("预览后内容已变更，请重新预览。")
            if target_first_publication(rec):
                raise ValidationError("请先同步草稿，再在目标站预览并首次发布。")
            if rec.kind == "papers":
                validate_paper_publication(rec)
            elif rec.kind == "strategies":
                validate_strategy(rec.pk, draft)
            else:
                if rec.kind == "recipes":
                    validate_recipe(draft, published=True)
                ensure_files(draft)
            live = draft
        elif action == "unpublish":
            live = None
        elif action == "delete":
            deleted, live = True, None
        elif action == "restore":
            rev = get_object_or_404(Revision, pk=request.POST.get("revision"), record=rec)
            draft = rev.data["draft"]
        else:
            raise Http404
        write(key, rec.kind, draft, live, deleted, expected, action)
    except (Conflict, ValueError, ValidationError, signing.BadSignature) as exc:
        messages.error(request, str(exc))
        return redirect("desk-preview" if action == "publish" else "desk-edit", key=key)
    status = {"publish": "已发布到当前站点。", "unpublish": "已撤回。", "delete": "已删除。",
              "restore": "历史内容已恢复成新草稿。"}[action]
    if slug and action == "unpublish":
        status = "已恢复公开原稿，编辑内容保留为草稿。"
    messages.success(request, status)
    return redirect("desk-content", kind=rec.kind) if deleted else redirect("desk-edit", key=key)


@admin
def assets(request):
    form = AssetForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        name = Path(form.cleaned_data["label"] or upload.name).name[:240]
        try:
            digest, size = store_blob(upload.chunks())
            register_asset(name, form.cleaned_data["category"], digest, size)
            messages.success(request, "文件已存入资料库。")
            return redirect("desk-assets")
        except ValidationError as exc:
            form.add_error("file", exc)
    q = request.GET.get("q", "").strip()
    rows = Asset.objects.filter(archived=False).order_by("-created", "id")
    if q:
        from django.db.models import Q
        rows = rows.filter(Q(name__icontains=q) | Q(category__icontains=q))
    batch = collection_batch(request, rows, 40)
    template = "desk/asset_batch.html" if request.method == "GET" and request.GET.get("batch") == "1" else "desk/assets.html"
    return render(request, template, {**batch, "form": form, "assets": batch["page"].object_list, "q": q})


@admin
@require_POST
@transaction.atomic
def delete_asset(request, key):
    asset = get_object_or_404(Asset, pk=key, archived=False)
    if any(str(key) in references(snapshot) for r in Record.objects.filter(kind__in=CONTENT, deleted=False)
           for snapshot in (r.draft, r.live)):
        messages.error(request, "文件正被正文或草稿引用，请先移除引用。")
    else:
        rec = Record.objects.get(pk=key)
        write(key, "asset", rec.draft, None, True, rec.version, "delete")
        asset.archived = True
        asset.save(update_fields=["archived"])
    return redirect("desk-assets")


@admin
@transaction.atomic
def navigation(request):
    if request.method == "POST":
        action = request.POST.get("action", "save")
        key = request.POST.get("key", "")
        if action == "add":
            key = "link-" + uuid.uuid4().hex[:12]
        if key not in DEFAULTS and not re.fullmatch("link-[a-f0-9]{12}", key):
            return HttpResponseBadRequest("模块标识无效")
        ident = module_id(key)
        old = Record.objects.filter(pk=ident).first()
        if action == "delete" and key not in DEFAULTS and old:
            write(ident, "navigation", old.draft, None, True, old.version, "delete")
        else:
            try:
                title = request.POST.get("title", "").strip()[:100]
                url = "" if key in DEFAULTS else request.POST.get("external_url", "").strip()
                if not title or (key not in DEFAULTS and not safe_url(url)):
                    raise ValueError("请填写名称与有效的外链。")
                data = {"key": key, "title": title, "position": int(request.POST.get("position") or 50),
                        "enabled": bool(request.POST.get("enabled")), "external_url": url}
                write(ident, "navigation", data, None, False, old.version if old else 0, "settings")
            except ValueError as exc:
                messages.error(request, str(exc))
        return redirect("desk-modules")
    return render(request, "desk/modules.html", {"modules": modules()})
