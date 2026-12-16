import hashlib
import os
import re
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from .models import Asset, Change, Operation, Record, Revision
from .recipe_data import PRIVATE_KINDS, image_references


class Conflict(Exception):
    pass


def safe_url(value):
    try:
        url = urlsplit(value)
        return bool(url.scheme in {"http", "https"} and url.hostname)
    except ValueError:
        return False


RICH_BODY_VERSION = 1
CODE_LANGUAGE = re.compile(r"[a-z0-9_+-]{1,32}", re.IGNORECASE | re.ASCII)
RICH_STRUCTURE = re.compile(r"<(?:s|del|strike|hr|h[4-6]|table|tbody|thead|tr|td|th)(?=[\s/>])|\bdata-(?:task-checked|code-language)=", re.I)


def version_rich_body(payload):
    """Make older sync peers reject new markup rather than strip structure."""
    if not isinstance(payload, dict):
        return payload
    version = payload.get("rich_body_version")
    if version is not None and (type(version) is not int or version != RICH_BODY_VERSION):
        raise ValidationError("正文格式版本不受支持，请升级配对端。")
    if any(isinstance(payload.get(k), str) and RICH_STRUCTURE.search(payload[k])
           for k in ("body", "strategy_document", "strategy_body")):
        return {**payload, "rich_body_version": RICH_BODY_VERSION}
    if "rich_body_version" in payload:
        return {k: v for k, v in payload.items() if k != "rich_body_version"}
    return payload


STRATEGY_ANCHOR = re.compile(r"(?:dca|fi|article-section)-[a-z0-9-]{1,60}")


def rich_html(value, render=False, *, strategy_components=None):
    soup = BeautifulSoup(value or "", "html.parser")
    allowed = {"p", "br", "ul", "ol", "li", "b", "strong", "em", "i", "u", "blockquote",
               "pre", "code", "h2", "h3", "h4", "h5", "h6", "a", "img", "div", "s", "del", "strike", "hr",
               "table", "thead", "tbody", "tr", "th", "td"}
    for tag in list(soup.find_all(True)):
        if not tag.name:
            continue
        if tag.name in {"script", "style", "iframe", "object", "embed", "template", "svg", "math"}:
            tag.decompose()
            continue
        if tag.name not in allowed:
            tag.unwrap()
            continue
        attrs = dict(tag.attrs)
        tag.attrs.clear()
        component = attrs.get("data-strategy-component") if strategy_components is not None else None
        anchor = attrs.get("data-strategy-anchor") if strategy_components is not None else None
        if tag.name == "div" and component is not None:
            if component not in strategy_components or tag.parent is not soup:
                raise ValidationError("策略正文中的组件无效，请使用编辑器插入组件。")
            tag.clear()
            tag["data-strategy-component"] = component
            # clean_strategy_article validates this against the exact built-in widget.
            if "data-strategy-settings" in attrs:
                tag["data-strategy-settings"] = attrs["data-strategy-settings"]
            continue
        if tag.name == "h2" and anchor and STRATEGY_ANCHOR.fullmatch(anchor):
            tag["data-strategy-anchor"] = anchor
        ref = attrs.get("data-asset")
        if tag.name in {"a", "img"} and ref:
            try:
                key = str(uuid.UUID(ref))
            except (ValueError, TypeError):
                raise ValidationError("正文中包含无效文件编号。")
            tag["data-asset"] = key
            if tag.name == "img" and isinstance(attrs.get("alt"), str):
                tag["alt"] = attrs["alt"]
            if render:
                tag["src" if tag.name == "img" else "href"] = f"/files/{key}/"
        elif tag.name == "img":
            tag.decompose()
        elif tag.name == "a" and safe_url(attrs.get("href", "")):
            tag["href"] = attrs["href"]
            tag["rel"] = "noopener noreferrer"
        elif tag.name == "a" and strategy_components is not None and attrs.get("href", "").startswith("#"):
            href = attrs["href"]
            if STRATEGY_ANCHOR.fullmatch(href[1:]):
                tag["href"] = href
        elif tag.name == "li" and attrs.get("data-task-checked") in {"true", "false"}:
            tag["data-task-checked"] = attrs["data-task-checked"]
        elif tag.name == "pre" and CODE_LANGUAGE.fullmatch(attrs.get("data-code-language", "")):
            tag["data-code-language"] = attrs["data-code-language"].lower()
        elif tag.name == "ol":
            start = attrs.get("start", "")
            if start.isascii() and start.isdecimal() and len(start) <= 7 and 1 <= int(start) <= 1000000:
                tag["start"] = str(int(start))
    return str(soup)


def references(data):
    if not data:
        return set()
    refs = set(data.get("files", ()))
    refs.update(image_references(data))
    refs.update(figure["asset"] for figure in data.get("figures", ()))
    if "data-asset" in data.get("body", ""):
        soup = BeautifulSoup(data["body"], "html.parser")
        refs.update(t["data-asset"] for t in soup.select("[data-asset]"))
    return refs


def blob_path(digest):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValidationError("无效文件摘要。")
    return settings.MEDIA_ROOT / digest[:2] / digest


def store_blob(chunks):
    root = settings.MEDIA_ROOT
    root.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as out:
        tmp = Path(out.name)
    try:
        with tmp.open("wb") as out:
            for chunk in chunks:
                size += len(chunk)
                if size > settings.MAX_ASSET_BYTES:
                    raise ValidationError("单个附件上限为 32 MB。")
                out.write(chunk)
                digest.update(chunk)
        sha = digest.hexdigest()
        dest = blob_path(sha)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, dest)
        return sha, size
    finally:
        tmp.unlink(missing_ok=True)


def image_type(digest):
    try:
        with Image.open(blob_path(digest)) as im:
            im.verify()
            return {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif",
                    "WEBP": "image/webp"}.get(im.format, "application/octet-stream")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        return "application/octet-stream"


def ensure_files(data):
    ids = references(data)
    assets = {str(a.pk): a for a in Asset.objects.filter(pk__in=ids)}
    missing = [key for key in ids if key not in assets or not blob_path(assets[key].digest).is_file()]
    if missing:
        raise ValidationError("附件缺失或还未传输完成：" + "、".join(missing))
    if any(not assets[key].is_image or assets[key].archived for key in image_references(data)):
        raise ValidationError("封面和步骤图须引用文件库中的可用图片。")
    if any(not assets[figure["asset"]].is_image or assets[figure["asset"]].archived
           for figure in (data or {}).get("figures", ())):
        raise ValidationError("方法图须引用文件库中的可用图片。")
    if data and "data-asset" in data.get("body", ""):
        for tag in BeautifulSoup(data["body"], "html.parser").select("img[data-asset]"):
            if not assets[tag["data-asset"]].is_image:
                raise ValidationError("正文中的图片引用必须是图片文件。")


@transaction.atomic
def write(key, kind, draft, live, deleted, expected, action, *, queue=True, remote_version=None):
    if kind in {"knowledge", "recipes", "skills", "bookmarks", "documents", "papers", "strategies",
                "project-plans", "second-brain"}:
        draft, live = version_rich_body(draft), version_rich_body(live)
    rec = Record.objects.filter(pk=key).first()
    if rec is None:
        rec = Record(id=key, kind=kind)
    if rec.version != expected or rec.kind != kind:
        raise Conflict("内容已有新版本，请保留当前输入并对照最新版本。")
    if settings.PROFILE.startswith("peer-") and not settings.RECIPE_SYNC_WRITES:
        if kind in PRIVATE_KINDS or (kind == "recipes" and
                any("recipe" in snapshot for snapshot in (draft, live, rec.draft, rec.live) if snapshot)):
            raise ValidationError("目标站暂停菜谱新格式写入，请完成配对端升级后启用。")
    if rec.live != live:
        if live is None:
            rec.live_updated = None
        else:
            rec.live_updated = timezone.now() if kind in {"papers", "recipes", "strategies"} else rec.updated or timezone.now()
    rec.draft, rec.live, rec.deleted = draft, live, deleted
    rec.title = draft.get("title") or draft.get("name") or kind
    rec.version += 1
    if remote_version is not None:
        rec.remote_version = remote_version
    rec.save()
    snapshot = rec.snapshot()
    Revision.objects.create(record=rec, number=rec.version, title=rec.title, data=snapshot)
    Change.objects.create(record=rec, version=rec.version, data=snapshot)
    if queue and not settings.PROFILE.startswith("peer-"):
        last = Operation.objects.filter(record=rec).order_by("-seq").first()
        if last and last.action == action == "draft" and last.state == "pending" and last.base is None:
            last.data = snapshot
            last.save(update_fields=["data"])
        else:
            Operation.objects.create(record=rec, seq=rec.version, action=action, data=snapshot)
    return rec


@transaction.atomic
def register_asset(name, category, digest, size, key=None, *, queue=True):
    key = key or uuid.uuid4()
    asset = Asset.objects.create(id=key, name=name, category=category, digest=digest,
                                 size=size, mime=image_type(digest))
    meta = {"name": name, "category": category, "digest": digest, "size": size, "mime": asset.mime}
    write(key, "asset", meta, None, False, 0, "create", queue=queue)
    return asset
