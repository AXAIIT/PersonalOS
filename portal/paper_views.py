from collections import Counter
from functools import lru_cache
from urllib.parse import urlencode

from django.conf import settings

from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .content import blob_path
from .models import Asset, Change, PaperNotesGuide
from .paper_data import SECTIONS, folded
from .papernotes_guides import SITE_LICENSE, guide_reading_parts, guide_reference
from .public import card, get_module, public_records


VIEWS = {"all": "全部论文", "venue": "按会刊", "topic": "按方向", "time": "按时间"}
STATUS = {"preprint": "预印本", "published": "已发表"}
PAGE_SIZE = 24


def filters(params):
    view = params.get("view", "all")
    year = params.get("year", "").strip()
    return {
        "view": view if view in VIEWS else "all",
        "q": params.get("q", "").strip()[:250],
        "venue": params.get("venue", "").strip()[:140],
        "year": year if year == "unknown" or (len(year) == 4 and year.isascii() and year.isdigit()) else "",
        "topic": params.get("topic", "").strip()[:140],
        "order": "oldest" if params.get("order") == "oldest" else "",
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
    latest = Change.objects.order_by("-pk").values_list("pk", flat=True).first()
    return published_catalogue(settings.DATA_ROOT, latest)


@lru_cache(maxsize=2)
def published_catalogue(data_root, latest_change):
    # Separate data profiles and rebuild after publication, withdrawal or batch import.
    records = public_records("papers").only("id", "kind", "live", "live_updated")
    items = [paper_card(record, record.live) for record in records]
    return tuple(sorted(items, key=lambda item: -(item["sort_year"] or 0)))


def matching_order(items, state):
    selected = [item for item in items if matches(item, state)]
    if state["order"] == "oldest":
        selected.sort(key=lambda item: item["sort_year"] or 10000)
    return selected


def matches(item, state):
    if state["venue"] and folded(state["venue"]) != folded(item.get("venue", "")):
        return False
    if state["year"] and state["year"] != str(item["sort_year"] or "unknown"):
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
    selected = matching_order(items, state)
    page = Paginator(selected, PAGE_SIZE).get_page(request.GET.get("page"))
    references = [url for item in page.object_list if (url := guide_reference(item))]
    guided = set(PaperNotesGuide.objects.filter(source_url__in=references).values_list("source_url", flat=True))
    page.object_list = [dict(item, reading_url=link(item["url"], state, page=page.number),
                             has_guide=item["has_guide"] or item.get("reference_url") in guided)
                        for item in page.object_list]
    batch = {
        "page": page,
        "previous_url": link(path, state, page=page.previous_page_number()) if page.has_previous() else "",
        "next_url": link(path, state, page=page.next_page_number()) if page.has_next() else "",
    }
    if request.GET.get("batch") == "1":
        return render(request, "portal/paper_batch.html", batch)
    conference_state = dict(state, venue="", year="")
    editions = Counter((item["venue"], item["sort_year"]) for item in items
                       if item.get("venue") and (state["view"] == "venue" or state["topic"])
                       and matches(item, conference_state))
    ordered = sorted(editions.items(), key=lambda row: (-(row[0][1] or 0), folded(row[0][0])))
    meetings = [{"venue": venue, "year": year, "count": total,
                 "year_key": str(year or "unknown"),
                 "url": link(path, state, venue=venue, year=year or "unknown")}
                for (venue, year), total in ordered]
    topics = counts(items, "topics")
    years = Counter(item["sort_year"] for item in items)
    year_keys = sorted(years, key=lambda year: -(year or 0))
    year_options = [(str(year or "unknown"), str(year) if year else "未标年份", years[year]) for year in year_keys]
    time_state = dict(state, year="")
    timeline = Counter(item["sort_year"] for item in items if matches(item, time_state)) if state["view"] == "time" else {}
    return render(request, "portal/papers.html", {
        **batch, "module": module, "active": "papers", "filters": state,
        "total": len(items), "total_display": f"{len(items):,}", "result_count": len(selected),
        "tabs": [{"key": key, "label": name,
                  "url": link(path, state, page=page.number if page.number > 1 else None)
                  if key == state["view"] else link(path, {"q": state["q"]}, view=key)}
                 for key, name in VIEWS.items()],
        "filter_groups": [
            {"key": "venue", "label": "会刊", "all": "全部会刊", "value": state["venue"],
             "options": [(name, name, count) for name, count in counts(items, "venue")]},
            {"key": "year", "label": "年份", "all": "全部年份", "value": state["year"], "options": year_options},
            {"key": "topic", "label": "研究方向", "all": "全部方向", "value": state["topic"],
             "options": [(name, name, count) for name, count in topics]},
        ],
        "meetings": meetings,
        "time_groups": [{"label": label, "key": key, "count": timeline[year], "url": link(path, state, year=key)}
                        for year, (key, label, _) in zip(year_keys, year_options) if timeline.get(year)],
        "sort_newest": link(path, state, order=""),
        "sort_oldest": link(path, state, order="oldest"),
        "topic_links": [{"label": label, "count": count, "url": link(path, state, topic=label, venue="", year="")}
                        for label, count in topics],
        "clear_url": link(path, {}, view=state["view"]),
    })


def detail_context(record, data, module, *, preview=False):
    item = paper_card(record, data)
    reference = guide_reference(item)
    external_guide = PaperNotesGuide.objects.filter(pk=reference).first() if reference else None
    if external_guide:
        item["has_guide"] = True
    guide_intro, guide_sections, guide_related, guide_related_urls = (
        guide_reading_parts(external_guide) if external_guide else ("", [], [], set())
    )
    source_labels = {"source_url": "论文原文", "pdf_url": "PDF", "code_url": "代码", "data_url": "数据"}
    if not external_guide:
        source_labels["reference_url"] = "来源页面" if reference else "参考条目"
    sources = [(item[key], label) for key, label in source_labels.items() if item.get(key)]
    figures = item.get("figures", [])
    files = item.get("files", [])
    keys = set(files) | {figure["asset"] for figure in figures}
    assets = {str(asset.pk): asset for asset in Asset.objects.filter(pk__in=keys)
              if not preview or blob_path(asset.digest).is_file()}
    item["files"] = [assets[key] for key in files if key in assets]
    item["figures"] = [dict(figure, file=assets.get(figure["asset"])) for figure in figures]
    sections = [{"key": key, "label": label, "text": item.get(key, "")} for key, label in SECTIONS
                if item.get(key) or (key == "method" and figures) or (key == "evidence" and item.get("analysis"))]
    return {"item": item, "module": module, "active": "papers", "sections": sections, "sources": sources,
            "external_guide": external_guide, "guide_intro": guide_intro, "guide_sections": guide_sections,
            "guide_related": guide_related, "guide_related_urls": guide_related_urls, "guide_license": SITE_LICENSE,
            "preview": preview, "back_url": module.url}


def reading_scope(items, item, path, state):
    venue, year = item.get("venue", ""), item["sort_year"]
    topics = item.get("topics", [])
    if not venue and not topics:
        return None

    edition = filters({"venue": venue, "year": str(year or "unknown") if venue else ""})
    edition_items = [paper for paper in items if matches(paper, edition)] if venue else items
    active_topic = next((topic for topic in topics if folded(topic) == folded(state["topic"])),
                        topics[0] if topics else "")
    group_state = dict(edition, view="topic" if active_topic else "venue", topic=active_topic)
    group = [paper for paper in edition_items if matches(paper, group_state)]
    offset = next((index for index, paper in enumerate(group) if paper["id"] == item["id"]), None)
    if offset is None:
        return None

    start = max(0, min(offset - 4, len(group) - 9))
    siblings = [{"title": paper["title"], "current": paper["id"] == item["id"],
                 "url": link(paper["url"], group_state, page=index // PAGE_SIZE + 1)}
                for index, paper in enumerate(group[start:start + 9], start)]
    directions = counts(edition_items, "topics") if venue else [(topic, None) for topic in topics]
    if active_topic:
        directions.sort(key=lambda row: folded(row[0]) != folded(active_topic))
    return {
        "title": " ".join(str(value) for value in (venue, year) if value) if venue else "同方向论文",
        "edition_url": link(path, edition, view="venue") if venue else "",
        "topics": [{"label": label, "count": count, "current": folded(label) == folded(active_topic),
                    "url": link(path, edition, view="topic", topic=label)} for label, count in directions[:6]],
        "siblings": siblings, "group_total": len(group),
        "group_url": link(path, group_state, page=offset // PAGE_SIZE + 1),
    }


@require_safe
def detail(request, key):
    module = get_module("papers")
    record = get_object_or_404(public_records("papers"), pk=key)
    context = detail_context(record, record.live, module)
    items = catalogue()
    state = filters(request.GET)
    page = request.GET.get("page", "")[:8]
    position = int(page) if page.isascii() and page.isdigit() else 0
    sequence = matching_order(items, state)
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
    context["related_papers"] = [paper for paper in items if paper["id"] != key
                                 and topics.intersection(folded(topic) for topic in paper.get("topics", []))
                                 and context["guide_related_urls"].isdisjoint(
                                     (paper.get("reference_url"), paper.get("source_url"))
                                 )][:5]
    context["reading_scope"] = reading_scope(items, context["item"], module.url, state)
    context["back_url"] = link(module.url, state, page=position)
    if position:
        context["back_url"] += f"#paper-entry-{key}"
    return render(request, "portal/paper_detail.html", context)
