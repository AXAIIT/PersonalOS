from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from .models import Record
from .paper_data import FIELDS as PAPER_FIELDS


CONTENT = {"knowledge": "知识", "recipes": "菜谱", "skills": "Skills管理", "project-plans": "项目计划", "second-brain": "第二大脑",
           "bookmarks": "网站收藏", "papers": "论文", "documents": "文档", "strategies": "投资策略"}
NEW_SECTIONS = {"knowledge": "知识条目", "project-plans": "计划", "second-brain": "笔记"}
DEFAULTS = {key: (CONTENT[key], order) for key, order in (
    ("knowledge", 5), ("recipes", 10), ("skills", 20), ("project-plans", 22), ("second-brain", 24),
    ("bookmarks", 30), ("papers", 35),
)}
DEFAULTS["finance"] = ("金融", 40)
FIELDS = {
    "knowledge": (),
    "recipes": ("servings", "duration", "ingredients", "steps", "recipe", "source_url", "menu_only"),
    "skills": ("source_url", "skill_version", "example"),
    "bookmarks": ("source_url",), "papers": PAPER_FIELDS, "documents": (),
    "project-plans": (), "second-brain": (),
    "strategies": ("intro", "strategy_blocks", "strategy_body", "strategy_document"),
}


def module_id(key):
    return uuid5(NAMESPACE_URL, "personalos:module:" + key)


def modules():
    values = {k: {"key": k, "title": name, "enabled": True, "position": order, "external_url": ""}
              for k, (name, order) in DEFAULTS.items()}
    for obj in Record.objects.filter(kind="navigation", deleted=False):
        data = obj.draft.copy()
        if data["key"] == "skills" and data["title"] == "Skill":
            # Keep saved position, visibility and intentional custom titles.
            data["title"] = CONTENT["skills"]
        values[data["key"]] = data
    for item in values.values():
        item["url"] = item["external_url"] or "/" + item["key"] + "/"
    return [SimpleNamespace(**v) for v in sorted(values.values(), key=lambda v: (v["position"], v["key"]))]


def enabled(kind):
    return kind == "documents" or any(m.key == kind and m.enabled for m in modules())
