from django.core.paginator import Paginator


def collection_batch(request, entries, size):
    page = Paginator(entries, size).get_page(request.GET.get("page"))

    def url(number):
        params = request.GET.copy()
        params.pop("batch", None)
        params["page"] = number
        return f"{request.path}?{params.urlencode()}"

    return {"page": page, "previous_url": url(page.previous_page_number()) if page.has_previous() else "",
            "next_url": url(page.next_page_number()) if page.has_next() else ""}
