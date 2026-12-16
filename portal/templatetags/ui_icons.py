from django import template
from django.templatetags.static import static
from django.utils.html import format_html


register = template.Library()

MODULE_ICONS = {
    "home": "layout-grid",
    "knowledge": "file-text",
    "recipes": "cooking-pot",
    "skills": "terminal",
    "project-plans": "folder-open",
    "second-brain": "library-big",
    "papers": "files",
    "bookmarks": "bookmark",
    "finance": "chart-candlestick",
    "documents": "file-text",
    "strategies": "chart-candlestick",
}


@register.simple_tag
def icon(name, extra_class=""):
    classes = f"ui-icon {extra_class}" if extra_class else "ui-icon"
    return format_html(
        '<svg class="{}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
        '<use href="{}#{}"></use></svg>',
        classes, static("vendor/lucide/icons.svg"), name,
    )


@register.simple_tag
def module_icon(key):
    return icon(MODULE_ICONS.get(key, "external-link"))
