"""Data shared by the paper editor, catalogue, and sync."""
import re
import unicodedata
import uuid
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ValidationError
from django.db.models import Q

from .content import safe_url
from .models import Record


SECTIONS = (
    ("summary", "一句话总结"), ("problem", "研究问题"), ("method", "核心方法"),
    ("evidence", "关键证据"), ("limitations", "适用边界"), ("related", "相关工作"),
)
FIELDS = ("source_url", "authors", "venue", "year", "preprint_year", "publication",
          "topics", "doi", "arxiv_id", "arxiv_version", "code_url", "data_url", "pdf_url",
          "reference_url", "metadata_source", "problem", "method", "analysis", "limitations", "related",
          "evidence", "figures")
EVIDENCE = {
    "metric": "指标", "result": "论文结果", "unit": "单位", "baseline": "对照基线",
    "conditions": "实验条件", "location": "原文位置",
}
PARTS = re.compile(r"[,，\n;；]+")
ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z][a-z0-9.\-]*/\d{7})(v[1-9]\d*)?", re.I)
DOI = re.compile(r"10\.\d{4,9}/[^\s?#]+", re.I)


def folded(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def split_terms(value):
    terms = {}
    for part in PARTS.split(value):
        part = " ".join(part.split())
        if part:
            terms.setdefault(folded(part), part)
    return list(terms.values())


def identifier(value):
    value = value.strip()
    url = urlsplit(value)
    if url.scheme in {"http", "https"}:
        path = unquote(url.path.strip("/"))
        if url.hostname in {"doi.org", "dx.doi.org"}:
            value = path
        elif url.hostname in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
            head, _, tail = path.partition("/")
            value = tail.removesuffix(".pdf") if head in {"abs", "pdf"} else ""
        else:
            value = ""
    elif value.lower().startswith("doi:"):
        value = value[4:].strip()
    elif value.lower().startswith("arxiv:"):
        value = value[6:].strip()
    if value.lower().startswith("10.48550/arxiv."):
        value = value[len("10.48550/arxiv."):]
    match = ARXIV_ID.fullmatch(value)
    if match:
        return "arxiv", match[1].lower(), (match[2] or "").lower()
    if DOI.fullmatch(value):
        return "doi", value.lower(), ""
    raise ValueError("请输入有效的 DOI、arXiv 编号或对应链接。")


def matching_papers(data, current=None, *, published_only=False):
    query = Q()
    for field in ("doi", "arxiv_id"):
        value = data.get(field)
        if value:
            query |= Q(**{f"live__{field}": value})
            if not published_only:
                query |= Q(**{f"draft__{field}": value})
    if not query:
        return Record.objects.none()
    result = Record.objects.filter(query, kind="papers", deleted=False)
    if current:
        result = result.exclude(pk=current)
    return result.order_by("id")


def valid_evidence(row):
    return isinstance(row, dict) and all(isinstance(row.get(key), str) and row[key].strip() for key in EVIDENCE)


def validate_paper(data, *, published=False):
    if not isinstance(data, dict):
        raise ValidationError("论文记录格式无效。")
    for key in ("title", "summary", "venue", "metadata_source", "problem", "method",
                "analysis", "limitations", "related", "doi", "arxiv_id", "arxiv_version"):
        if not isinstance(data.get(key, ""), str):
            raise ValidationError("论文字段格式无效。")
    for key in ("authors", "topics"):
        values = data.get(key, [])
        limit = 140 if key == "topics" else 200
        if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.strip() or len(value) > limit for value in values):
            raise ValidationError("作者或主题格式无效。")
    for key in ("year", "preprint_year"):
        value = data.get(key)
        if value is not None and (type(value) is not int or not 1000 <= value <= 9999):
            raise ValidationError("请输入四位年份。")
    if data.get("publication", "") not in {"", "preprint", "published"}:
        raise ValidationError("发表状态无效。")
    for key in ("source_url", "code_url", "data_url", "pdf_url", "reference_url"):
        value = data.get(key, "")
        if not isinstance(value, str) or (value and not safe_url(value)):
            raise ValidationError("论文链接须使用有效的 HTTP 或 HTTPS 地址。")
    if published and not (data.get("source_url") or data.get("reference_url")):
        raise ValidationError("公开前请填写原文入口或参考书目链接。")
    if data.get("doi"):
        try:
            valid_doi = identifier(data["doi"]) == ("doi", data["doi"], "")
        except ValueError:
            valid_doi = False
        if not valid_doi:
            raise ValidationError("DOI 格式无效。")
    arxiv_id = data.get("arxiv_id", "")
    version = data.get("arxiv_version", "")
    match = ARXIV_ID.fullmatch(arxiv_id + version)
    if ((arxiv_id and (not match or (match[1], match[2] or "") != (arxiv_id, version)))
            or (version and not arxiv_id)):
        raise ValidationError("arXiv 编号或版本无效。")
    rows = data.get("evidence", [])
    if not isinstance(rows, list) or len(rows) > 30 or any(not valid_evidence(row) for row in rows):
        raise ValidationError("实验数据须包含指标、结果、单位、对照基线、实验条件及原文位置。")
    figures = data.get("figures", [])
    if not isinstance(figures, list) or len(figures) > 20:
        raise ValidationError("方法图格式无效。")
    for figure in figures:
        if (not isinstance(figure, dict) or
                any(not isinstance(figure.get(field), str) for field in ("asset", "caption", "alt")) or
                not figure["alt"].strip()):
            raise ValidationError("方法图须选择图片并填写替代文字。")
        try:
            if str(uuid.UUID(figure["asset"])) != figure["asset"]:
                raise ValueError
        except ValueError as exc:
            raise ValidationError("方法图的文件编号无效。") from exc
