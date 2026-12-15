from pathlib import Path
from django.conf import settings
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils.cache import add_never_cache_headers, get_conditional_response, patch_cache_control
from django.utils.http import quote_etag
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_safe

from .access import is_owner
from .catalog import CONTENT, NEW_SECTIONS, enabled, modules
from .content import blob_path, references, rich_html
from .feeds import collection_batch
from .models import Asset, Record


def navigation(request):
    nav = [m for m in modules() if m.enabled]
    return {"nav": nav, "active": request.path.strip("/").split("/")[0],
            "profile_label": settings.PROFILE_LABEL, "release": settings.RELEASE}


def card(record, data):
    return {**data, "id": record.id, "kind": record.kind, "url": f"/{record.kind}/{record.id}/",
            "updated": record.live_updated if data == record.live else record.updated}


def public_records(kind=None):
    qs = Record.objects.filter(deleted=False, live__isnull=False).order_by("-live_updated", "id")
    if kind:
        return qs.filter(kind=kind)
    keys = [m.key for m in modules() if m.enabled and m.key in CONTENT]
    return qs.filter(kind__in=[*keys, "documents"])


@require_safe
def home(request):
    visible = [m for m in modules() if m.enabled]
    for mod in visible:
        mod.count = public_records(mod.key).count() if mod.key in CONTENT else None
    recent = [card(r, r.live) for r in public_records()[:8]]
    return render(request, "portal/home.html", {"modules": visible, "recent": recent, "active": "home"})


def get_module(kind):
    if kind not in CONTENT or not enabled(kind):
        raise Http404
    return next((m for m in modules() if m.key == kind),
                {"key": kind, "title": CONTENT[kind], "url": f"/{kind}/"})


@require_safe
def listing(request, kind):
    mod = get_module(kind)
    items = [card(r, r.live) for r in public_records(kind)]
    q = request.GET.get("q", "").strip()
    category = request.GET.get("category", "").strip()
    categories = sorted({i["category"] for i in items if i.get("category")})
    fields = ("title", "summary", "ingredients", "tags", "category", "body")
    filtered = [i for i in items if (not category or i.get("category") == category)
                and (not q or any(q.casefold() in str(i.get(k, "")).casefold() for k in fields))]
    batch = collection_batch(request, filtered, 24)
    template = "portal/listing_batch.html" if request.GET.get("batch") == "1" else "portal/listing.html"
    return render(request, template, {**batch, "module": mod, "items": batch["page"].object_list, "q": q,
                                      "categories": categories, "category": category, "active": kind,
                                      "entry_label": NEW_SECTIONS.get(kind),
                                      "can_create_entry": kind in NEW_SECTIONS and is_owner(request.user)})


def detail_context(rec, data, preview=False):
    result = card(rec, data)
    if preview and rec.draft != rec.live:
        result["updated"] = rec.updated
    assets = {str(a.id): a for a in Asset.objects.filter(pk__in=data.get("files", []))}
    result["files"] = [{"name": assets[k].name, "url": f"/files/{k}/", "is_image": assets[k].is_image}
                       for k in data.get("files", []) if k in assets]
    result["body"] = rich_html(data.get("body", ""), render=True)
    return {"item": result, "module": {"key": rec.kind, "title": CONTENT[rec.kind], "url": f"/{rec.kind}/"},
            "active": rec.kind, "preview": preview}


@require_safe
def detail(request, kind, key):
    get_module(kind)
    rec = get_object_or_404(public_records(kind), pk=key)
    return render(request, "portal/detail.html", detail_context(rec, rec.live))


def publicly_referenced(key):
    records = public_records().order_by()
    if records.filter(kind="recipes", live__recipe__cover=key).exists():
        return True
    # Narrow the JSON candidates in SQLite, then verify an actual attachment reference.
    candidates = records.filter(live__icontains=key).values_list("live", flat=True)
    return any(key in references(data) for data in candidates.iterator())


@require_safe
def file_view(request, key):
    asset = get_object_or_404(Asset, pk=key)
    owner = request.user.is_active and request.user.is_superuser
    visible = publicly_referenced(str(key)) if asset.is_image or not owner else False
    if not owner and not visible:
        raise Http404
    try:
        file = blob_path(asset.digest).open("rb")
    except FileNotFoundError:
        raise Http404
    etag = quote_etag(asset.digest) if visible and asset.is_image else None
    response = get_conditional_response(request, etag=etag) if etag else None
    if response is None:
        response = FileResponse(file, filename=Path(asset.name).name, as_attachment=not asset.is_image,
                                content_type=asset.mime if asset.is_image else "application/octet-stream")
    else:
        file.close()
    if etag:
        response["ETag"] = etag
        patch_cache_control(response, private=True, no_cache=True)
    else:
        add_never_cache_headers(response)
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


def health(request):
    return JsonResponse({"service": "PersonalOS", "profile": settings.PROFILE, "release": settings.RELEASE})


@require_safe
@xframe_options_sameorigin
def paper_diagram(request):
    response = render(request, "portal/paper_diagram.html")
    response["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src data:; "
        "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    )
    return response
