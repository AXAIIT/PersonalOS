from collections import Counter
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_safe

from .content import blob_path
from .models import Asset
from .paper_data import SECTIONS, folded
from .public import card, get_module, public_records


VIEWS = {"all": "全部论文", "venue": "按会议", "topic": "按方向"}
STATUS = {"preprint": "预印本", "published": "已发表"}
PAGE_SIZE = 24


def filters(params):
    view = params.get("view", "all")
    return {
        "view": view if view in VIEWS else "all",
        "q": params.get("q", "").strip()[:250],
        "venue": params.get("venue", "").strip()[:140],
        "year": params.get("year", "").strip()[:4],
        "topic": params.get("topic", "").strip()[:140],
    }


def query(state, **changes):
    values = dict(state, **changes)
    return urlencode({key: value for key, value in values.items() if value and (key, value) != ("view", "all")})


def link(path, state, **changes):
    search = query(state, **changes)
    return path + ("?" + search if search else "")


def paper_card(record, data):
    item = card(record, data)
    item["sort_year"] = data.get("year") or data.get("preprint_year")
    item["status_label"] = STATUS.get(data.get("publication"))
    item["has_guide"] = bool(any(data.get(key) for key, _ in SECTIONS) or data.get("analysis") or data.get("figures"))
    return item


def catalogue():
    items = [paper_card(record, record.live) for record in public_records("papers")]
    return sorted(items, key=lambda item: -(item["sort_year"] or 0))


def matches(item, state):
    if state["venue"] and folded(state["venue"]) != folded(item.get("venue", "")):
        return False
    if state["year"] and state["year"] != str(item["sort_year"]):
        return False
    if state["topic"] and folded(state["topic"]) not in {folded(t) for t in item.get("topics", [])}:
        return False
    if not state["q"]:
        return True
    text = [item.get(key, "") for key in ("title", "venue", "doi", "arxiv_id", "analysis")]
    text.extend(item.get(key, "") for key, _ in SECTIONS if key != "evidence")
    text.extend(item.get("authors", []))
    text.extend(item.get("topics", []))
    for row in item.get("evidence", []):
        text.extend(row.values())
    for figure in item.get("figures", []):
        text.extend((figure["caption"], figure["alt"]))
    index_text = folded(" ".join(text))
    return all(term in index_text for term in folded(state["q"]).split())


def counts(items, key):
    labels = {}
    totals = Counter()
    for item in items:
        values = [item.get("venue", "")] if key == "venue" else item.get("topics", [])
        for name in values:
            if name:
                normalized = folded(name)
                totals[normalized] += 1
                labels.setdefault(normalized, name)
    return [(labels[key], value) for key, value in sorted(totals.items())]


@require_safe
def index(request):
    module = get_module("papers")
    items = catalogue()
    state = filters(request.GET)
    path = module.url
    selected = [item for item in items if matches(item, state)]
    page = Paginator(selected, PAGE_SIZE).get_page(request.GET.get("page"))
    for item in page.object_list:
        item["reading_url"] = link(item["url"], state, page=page.number)
    conference_state = dict(state, venue="", year="")
    editions = Counter((item["venue"], item.get("year")) for item in items
                       if item.get("venue") and matches(item, conference_state))
    ordered = sorted(editions.items(), key=lambda row: (-(row[0][1] or 0), folded(row[0][0])))
    meetings = [{"venue": venue, "year": year, "count": total,
                 "url": link(path, state, venue=venue, year=year)}
                for (venue, year), total in ordered]
    topics = counts(items, "topics")
    return render(request, "portal/papers.html", {
        "module": module, "active": "papers", "filters": state, "page": page,
        "total": len(items), "result_count": len(selected),
        "tabs": [{"key": key, "label": name, "url": link(path, state, view=key)} for key, name in VIEWS.items()],
        "venues": counts(items, "venue"),
        "years": sorted({i["sort_year"] for i in items if i["sort_year"]}, reverse=True),
        "topics": topics, "meetings": meetings,
        "topic_links": [{"label": label, "count": count, "url": link(path, state, topic=label, venue="", year="")}
                        for label, count in topics],
        "clear_url": link(path, {}, view=state["view"]),
        "previous_url": link(path, state, page=page.previous_page_number()) if page.has_previous() else "",
        "next_url": link(path, state, page=page.next_page_number()) if page.has_next() else "",
    })


def detail_context(record, data, module, *, preview=False):
    item = paper_card(record, data)
    figures = item.get("figures", [])
    files = item.get("files", [])
    keys = set(files) | {figure["asset"] for figure in figures}
    assets = {str(asset.pk): asset for asset in Asset.objects.filter(pk__in=keys)
              if not preview or blob_path(asset.digest).is_file()}
    item["files"] = [assets[key] for key in files if key in assets]
    item["figures"] = [dict(figure, file=assets.get(figure["asset"])) for figure in figures]
    sections = [{"key": key, "label": label, "text": item.get(key, "")} for key, label in SECTIONS
                if item.get(key) or (key == "method" and figures) or (key == "evidence" and item.get("analysis"))]
    return {"item": item, "module": module, "active": "papers", "sections": sections,
            "preview": preview, "back_url": module.url}


@require_safe
def detail(request, key):
    module = get_module("papers")
    record = get_object_or_404(public_records("papers"), pk=key)
    context = detail_context(record, record.live, module)
    items = catalogue()
    state = filters(request.GET)
    position = int(request.GET.get("page", "0")[:8]) if request.GET.get("page", "")[:8].isdigit() else 0
    sequence = [item for item in items if matches(item, state)]
    offset = next((index for index, item in enumerate(sequence) if item["id"] == key), None)
    if offset is not None:
        if offset:
            previous = sequence[offset - 1]
            context["previous_paper"] = dict(previous, reading_url=link(previous["url"], state,
                                                                        page=(offset - 1) // PAGE_SIZE + 1))
        if offset + 1 < len(sequence):
            following = sequence[offset + 1]
            context["next_paper"] = dict(following, reading_url=link(following["url"], state,
                                                                     page=(offset + 1) // PAGE_SIZE + 1))
    topics = {folded(topic) for topic in record.live.get("topics", [])}
    context["related_papers"] = [item for item in items if item["id"] != key
                                 and topics.intersection(folded(topic) for topic in item.get("topics", []))][:5]
    context["back_url"] = link(module.url, state, page=position)
    return render(request, "portal/paper_detail.html", context)
