import re

from bs4 import BeautifulSoup, Comment, NavigableString
from django import template
from django.utils.html import linebreaks
from django.utils.safestring import mark_safe

from portal.content import safe_url
from portal.diagrams import mermaid_block


register = template.Library()
URL = re.compile(r'https?://[^\s<>"“”。，、；：！？）》】]+')
RELATED_OPEN = re.compile(r'<div\s+class=["\']related-papers["\'](?:\s+markdown=["\']1["\'])?\s*>', re.I)
RELATED_MARKER = re.compile(r'(?:<!--\s*)?RELATED:(?:START|END)(?:\s*-->)?')
SKIP_LINKIFY = {"a", "code", "pre", "script", "style"}


def write_link(anchor, href):
    anchor["href"] = href
    anchor["target"] = "_blank"
    anchor["rel"] = "noopener noreferrer"
    anchor.string = href


def trim_punctuation(url):
    trimmed = url.rstrip(".,;:!?\'")
    while trimmed.endswith(")") and trimmed.count(")") > trimmed.count("("):
        trimmed = trimmed[:-1]
    return trimmed


@register.filter
def paper_markup(html):
    soup = BeautifulSoup(html, "html.parser")
    for block in soup.find_all("pre"):
        if mermaid_block(block):
            block["data-paper-mermaid"] = ""
    for paragraph in soup.find_all("p"):
        if paragraph.find_parent(["pre", "code"]):
            continue
        value = paragraph.get_text(strip=True)
        following = paragraph.find_next_sibling()
        if (RELATED_MARKER.fullmatch(value) or RELATED_OPEN.fullmatch(value)
                or (value.startswith("</div>") and RELATED_MARKER.fullmatch(value[6:].strip()))
                or (value == "</div>" and following and RELATED_MARKER.fullmatch(following.get_text(strip=True)))):
            paragraph.decompose()
    for anchor in soup.find_all("a", href=True):
        if safe_url(anchor["href"]):
            write_link(anchor, anchor["href"])

    for node in list(soup.find_all(string=URL)):
        if isinstance(node, Comment) or any(parent.name in SKIP_LINKIFY for parent in node.parents):
            continue
        offset, parts = 0, []
        for match in URL.finditer(node):
            href = trim_punctuation(match.group())
            if safe_url(href):
                anchor = soup.new_tag("a")
                write_link(anchor, href)
                parts.extend((NavigableString(node[offset:match.start()]), anchor))
                offset = match.start() + len(href)
        if parts:
            node.replace_with(*parts, NavigableString(node[offset:]))
    # Imported HTML was sanitized when ingested. Native text reaches this filter escaped.
    return mark_safe(str(soup))


@register.filter
def paper_text(value):
    return paper_markup(linebreaks(value, autoescape=True))
