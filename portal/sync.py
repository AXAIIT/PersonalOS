"""Record-level sync for a paired PersonalOS installation; source files travel separately."""
import hashlib
import hmac
import json
import threading
import uuid
from functools import wraps
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import close_old_connections, transaction
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .catalog import CONTENT, DEFAULTS, FIELDS, module_id
from .content import Conflict, blob_path, ensure_files, image_type, rich_html, safe_url, store_blob, version_rich_body, write
from .finance_strategies import validate_strategy
from .access import owner_required as admin
from .models import Asset, Change, Operation, Receipt, Record, SyncState
from .paper_data import matching_papers, validate_paper
from .recipe_data import PRIVATE_KINDS, validate_recipe
from .recipe_import import canonical_url
from .recipe_kitchen import shopping_key, validate_private

PROTOCOL = 1
LOCK = threading.Lock()
COMMON = {"title", "summary", "category", "tags", "files", "body", "rich_body_version"}


def state():
    return SyncState.objects.get_or_create(pk=1)[0]


def pairing():
    path = settings.DATA_ROOT / "sync.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def token():
    from personalos.settings import private_value
    return private_value("sync.key")


def group():
    return "test" if "test" in settings.PROFILE else "local"


def endpoint(fn):
    @csrf_exempt
    @wraps(fn)
    def checked(request, *args, **kwargs):
        if not settings.PROFILE.startswith("peer-"):
            return JsonResponse({"error": "此环境为客户端。"}, status=404)
        if not hmac.compare_digest(request.headers.get("Authorization", ""), "Bearer " + token()):
            return JsonResponse({"error": "同步身份验证失败。"}, status=403)
        try:
            return fn(request, *args, **kwargs)
        except (ValueError, KeyError, TypeError, ValidationError) as exc:
            return JsonResponse({"error": str(exc)}, status=400)
    return checked


def remote_data(rec):
    return {"data": rec.snapshot(), "version": rec.version}


@endpoint
def info(request):
    fields = {kind: sorted(COMMON | set(names)) for kind, names in FIELDS.items()}
    if not settings.RECIPE_SYNC_WRITES:
        fields["recipes"].remove("recipe")
    return JsonResponse({"protocol": PROTOCOL, "epoch": str(state().epoch), "group": group(),
                         "release": settings.RELEASE, "fields": fields,
                         "private_recipe_kinds": sorted(PRIVATE_KINDS) if settings.RECIPE_SYNC_WRITES else [],
                         "manual_recipe_lists": settings.RECIPE_SYNC_WRITES,
                         "strategy_deletions": True,
                         "strategy_optional_metadata": True,
                         "recipe_meal_archives": settings.RECIPE_SYNC_WRITES})


@endpoint
def changes(request):
    epoch = str(state().epoch)
    after = int(request.GET.get("after", 0))
    events = list(Change.objects.filter(pk__gt=after).order_by("pk")[:100])
    return JsonResponse({"epoch": epoch, "events": [{"cursor": e.pk, "version": e.version, "data": e.data}
                                                  for e in events]})


@endpoint
@transaction.atomic
def inventory(request):
    return JsonResponse({"epoch": str(state().epoch), "cursor": Change.objects.order_by("-pk").values_list("pk", flat=True).first() or 0,
                         "records": [remote_data(r) for r in Record.objects.order_by("pk")]})


@endpoint
def blob(request, digest):
    path = blob_path(digest)
    if request.method == "GET" and path.is_file():
        return FileResponse(path.open("rb"), content_type="application/octet-stream")
    if request.method == "HEAD":
        from django.http import HttpResponse
        return HttpResponse(status=200 if path.is_file() else 404)
    if request.method == "PUT":
        uploaded, _ = store_blob(iter(lambda: request.read(65536), b""))
        if uploaded != digest:
            return JsonResponse({"error": "文件校验失败"}, status=400)
        return JsonResponse({"digest": uploaded})
    return JsonResponse({"error": "文件不存在"}, status=404)


def verify_snapshot(data):
    kind = data["kind"]
    key = uuid.UUID(data["id"])
    if kind == "strategies":
        if data["deleted"] and data["live"] is not None:
            raise ValidationError("已删除的投资策略不能保留公开稿。")
        validate_strategy(key, data["draft"])
        if data["live"] is not None:
            validate_strategy(key, data["live"])
    elif kind in CONTENT:
        for published, item in ((False, data["draft"]), (True, data["live"])):
            if item is None:
                continue
            if kind == "papers":
                validate_paper(item, published=published)
            if kind == "recipes":
                validate_recipe(item, published=published)
                for field in ("source_url", "canonical_url"):
                    if item.get("recipe", {}).get(field):
                        canonical_url(item["recipe"][field])
            if set(item) - (COMMON | set(FIELDS[kind])):
                raise ValidationError("等待线上升级后处理新增字段。")
            if not item.get("title") or len(item["title"]) > 240:
                raise ValidationError("标题无效。")
            item["body"] = rich_html(item.get("body", ""))
            data["live" if published else "draft"] = item = version_rich_body(item)
            if item.get("source_url") and not safe_url(item["source_url"]):
                raise ValidationError("网址无效。")
            ensure_files(item)
    elif kind in PRIVATE_KINDS:
        validate_private(kind, data["draft"], data["live"])
        if kind == "recipe_list" and str(shopping_key(data["draft"]["source"])) != data["id"]:
            raise ValidationError("采购清单与来源不一致。")
    elif kind == "asset":
        meta = data["draft"]
        path = blob_path(meta["digest"])
        if not path.is_file() or path.stat().st_size != meta["size"]:
            raise ValidationError("需要先传输附件。")
    elif kind == "navigation":
        meta = data["draft"]
        if str(module_id(meta["key"])) != data["id"] or (meta["key"] not in DEFAULTS and
                not (meta["key"].startswith("link-") and safe_url(meta["external_url"]))):
            raise ValidationError("模块配置无效。")
    else:
        raise ValidationError("未知的模块版本。")


def persist_snapshot(data, expected, action, *, local_copy=None):
    verify_snapshot(data)
    if data["kind"] == "asset":
        meta = data["draft"]
        current = Asset.objects.filter(pk=data["id"]).first()
        if current and current.digest != meta["digest"]:
            raise ValidationError("附件版本不可原地替换，请创建新文件。")
        Asset.objects.update_or_create(pk=data["id"], defaults={"name": meta["name"],
            "category": meta.get("category", ""), "digest": meta["digest"], "size": meta["size"],
            "mime": image_type(meta["digest"]), "archived": data["deleted"]})
    return write(data["id"], data["kind"], data["draft"], data["live"], data["deleted"],
                 expected, action, queue=False, remote_version=local_copy)


@endpoint
@require_POST
@transaction.atomic
def push(request):
    req = json.loads(request.body)
    if req["epoch"] != str(state().epoch):
        return JsonResponse({"error": "服务端已恢复，需对账。"}, status=412)
    op = uuid.UUID(req["op"])
    prior = Receipt.objects.filter(pk=op).first()
    if prior:
        return JsonResponse(prior.result)
    data = req["data"]
    rec = Record.objects.filter(pk=data["id"]).first()
    if req["base"] != (rec.version if rec else 0):
        return JsonResponse({"remote": remote_data(rec) if rec else None}, status=409)
    if req["action"] == "publish" and req.get("release") != settings.RELEASE:
        return JsonResponse({"error": "等待目标站版本一致后重新预览发布。"}, status=422)
    if data["kind"] in PRIVATE_KINDS and req["action"] not in {"draft", "delete", "resolve"}:
        raise ValidationError("私有菜谱记录操作无效。")
    if data["kind"] in CONTENT:
        prior_live = rec.live if rec else None
        action = req["action"]
        if data["kind"] == "papers" and action == "publish":
            if prior_live is None:
                return JsonResponse({"error": "首次公开论文请在目标站预览并发布。"}, status=422)
            if matching_papers(data["draft"], data["id"], published_only=True).exists():
                return JsonResponse({"error": "目标站已有同一标识的公开论文。"}, status=422)
        if (data["kind"] == "recipes" and action == "publish" and "recipe" in data["draft"] and
                "recipe" not in (prior_live or {})):
            return JsonResponse({"error": "首次公开结构化菜谱请在目标站预览并发布。"}, status=422)
        if action == "publish" and data["live"] != data["draft"]:
            raise ValidationError("发布的版本必须与已确认的草稿一致。")
        if action in {"delete", "unpublish"} and data["live"] is not None:
            raise ValidationError("撤回或删除后不应有公开版本。")
        if action not in {"publish", "delete", "unpublish"} and data["live"] != prior_live:
            raise ValidationError("请在目标站重新预览并确认发布。")
    rec = persist_snapshot(data, req["base"], req["action"])
    result = {"version": rec.version}
    Receipt.objects.create(id=op, result=result)
    return JsonResponse(result)


class Peer:
    def __init__(self, config):
        self.url = config["url"].rstrip("/")
        location = urlsplit(self.url)
        if location.scheme != "https" and not (location.scheme == "http" and
                location.hostname in {"localhost", "127.0.0.1", "::1"}):
            raise ValueError("远程同步需要 HTTPS。")
        if group() == "test" and location.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("本地测试版仅可配对回环测试站。")
        self.session = requests.Session()
        self.session.trust_env = location.hostname not in {"localhost", "127.0.0.1", "::1"}
        self.session.headers["Authorization"] = "Bearer " + config["token"]

    def request(self, method, path, **kwargs):
        return self.session.request(method, self.url + "/sync/v1/" + path, timeout=(4, 30),
                                    allow_redirects=False, **kwargs)

    def json(self, path):
        response = self.request("GET", path)
        response.raise_for_status()
        return response.json()

    def upload_file(self, meta):
        route = "blobs/" + meta["digest"] + "/"
        check = self.request("HEAD", route)
        if check.status_code == 404:
            with blob_path(meta["digest"]).open("rb") as file:
                self.request("PUT", route, data=file).raise_for_status()
        else:
            check.raise_for_status()

    def fetch_files(self, snapshot):
        if snapshot["kind"] != "asset":
            return
        digest = snapshot["draft"]["digest"]
        if not blob_path(digest).is_file():
            with self.request("GET", "blobs/" + digest + "/", stream=True) as response:
                response.raise_for_status()
                actual, _ = store_blob(response.iter_content(65536))
                if digest != actual:
                    raise ValueError("收到的文件摘要不一致。")


def transfer_out(peer, caps):
    blocked = set()
    order = Operation.objects.order_by("seq", "id").values_list("id", flat=True)
    for ident in list(order):
        with transaction.atomic():
            op = Operation.objects.select_related("record").filter(pk=ident).first()
            if not op or op.record_id in blocked:
                continue
            if op.state == "conflict":
                blocked.add(op.record_id)
                continue
            incompatible = (op.record.kind in PRIVATE_KINDS and
                            op.record.kind not in caps.get("private_recipe_kinds", ()))
            if op.record.kind in {"recipe_plan", "recipe_list"} and (
                    "slot" in op.data["draft"] or "slot" in op.data["draft"].get("source", {})):
                incompatible = incompatible or "recipe_meal" not in caps.get("private_recipe_kinds", ())
            if op.record.kind == "recipe_list" and op.data["draft"]["source"].get("manual"):
                incompatible = incompatible or not caps.get("manual_recipe_lists")
            if op.record.kind == "recipe_meal" and "archive" in op.data["draft"]:
                incompatible = incompatible or not caps.get("recipe_meal_archives")
            if op.record.kind in CONTENT:
                fields = set(caps["fields"].get(op.record.kind, ()))
                incompatible = any(set(v or {}) - fields for v in (op.data["draft"], op.data["live"])) or (
                    op.action == "publish" and caps["release"] != settings.RELEASE)
            if op.record.kind == "strategies" and op.data["deleted"] and not caps.get("strategy_deletions"):
                incompatible = True
            if op.record.kind == "strategies" and not caps.get("strategy_optional_metadata"):
                incompatible = incompatible or any(
                    item and (not item.get("summary") or not item.get("intro"))
                    for item in (op.data["draft"], op.data["live"])
                )
            if incompatible:
                op.state, op.message = "waiting", "等待目标站升级或启用对应功能"
                op.save(update_fields=["state", "message"])
                blocked.add(op.record_id)
                continue
            if op.base is None:
                op.base = op.record.remote_version
            op.state = "sending"
            op.save(update_fields=["base", "state"])
        if op.record.kind == "asset":
            peer.upload_file(op.data["draft"])
        response = peer.request("POST", "push/", json={"op": str(op.pk), "base": op.base, "data": op.data,
                                "epoch": caps["epoch"], "release": settings.RELEASE, "action": op.action})
        with transaction.atomic():
            if response.status_code == 409:
                op.remote = response.json()["remote"]
                op.state, op.message = "conflict", "两端都已修改，请选择要保留的内容。"
                op.save(update_fields=["state", "message", "remote"])
                blocked.add(op.record_id)
            elif response.status_code in (400, 422):
                op.state, op.message = "waiting", response.json().get("error", "待补全依赖")
                op.save(update_fields=["state", "message"])
                blocked.add(op.record_id)
            else:
                response.raise_for_status()
                Record.objects.filter(pk=op.record_id).update(remote_version=response.json()["version"])
                op.delete()


def transfer_in(peer, caps):
    while True:
        batch = peer.json("changes/?after=" + str(state().cursor))
        if batch["epoch"] != caps["epoch"]:
            raise ValueError("同步期间目标站已恢复。")
        events = batch["events"]
        for event in events:
            data = event["data"]
            peer.fetch_files(data)
            with transaction.atomic():
                rec = Record.objects.filter(pk=data["id"]).first()
                if rec is None or event["version"] > rec.remote_version:
                    pending = Operation.objects.filter(record_id=data["id"]).order_by("seq").first()
                    if (pending and data["kind"] in {"papers", "recipes"} and pending.action == "publish"
                            and pending.state == "waiting" and data == pending.data):
                        # The target already confirmed this exact snapshot with its own renderer.
                        pending.delete()
                        Record.objects.filter(pk=rec.pk).update(remote_version=event["version"])
                    elif pending:
                        pending.state, pending.remote = "conflict", event
                        pending.message = "线上版本与未发送修改需要核对。"
                        pending.save(update_fields=["state", "remote", "message"])
                    else:
                        persist_snapshot(data, rec.version if rec else 0, "pull", local_copy=event["version"])
                SyncState.objects.filter(pk=1).update(cursor=event["cursor"])
        if len(events) < 100:
            return


def synchronize():
    config = pairing()
    if not config or not LOCK.acquire(blocking=False):
        return
    peer = None
    try:
        peer = Peer(config)
        caps = peer.json("info/")
        if caps["group"] != group() or caps["protocol"] != PROTOCOL:
            raise ValueError("目标站环境或协议不兼容。")
        st = state()
        if st.remote_epoch and st.remote_epoch != caps["epoch"]:
            SyncState.objects.filter(pk=1).update(paused=True, message="目标站已恢复，请先核对两端数据。")
            return
        if st.paused:
            return
        SyncState.objects.filter(pk=1).update(remote_epoch=caps["epoch"])
        transfer_out(peer, caps)
        transfer_in(peer, caps)
        SyncState.objects.filter(pk=1).update(last_sync=timezone.now(), message="本轮同步已完成。")
    except (requests.RequestException, ValidationError, Conflict, ValueError, OSError) as exc:
        SyncState.objects.filter(pk=1).update(message=f"同步待重试：{exc}")
    finally:
        if peer:
            peer.session.close()
        LOCK.release()


@transaction.atomic
def resolve(ident, choice):
    op = get_object_or_404(Operation, pk=ident, state="conflict")
    rec = op.record
    remote = op.remote
    version = remote["version"] if remote else 0
    if choice == "local":
        Operation.objects.filter(record=rec).delete()
        live = remote["data"]["live"] if remote and not rec.deleted else None
        action = "delete" if rec.deleted else "resolve"
        rec = write(rec.pk, rec.kind, rec.draft, live, rec.deleted, rec.version, action,
                    queue=False, remote_version=version)
        Operation.objects.create(record=rec, seq=rec.version, action=action, data=rec.snapshot(), base=version)
    elif choice == "remote":
        Operation.objects.filter(record=rec).delete()
        if remote:
            persist_snapshot(remote["data"], rec.version, "resolve", local_copy=version)
        else:
            write(rec.pk, rec.kind, rec.draft, None, True, rec.version, "resolve", queue=False, remote_version=0)
    else:
        raise ValueError("请选择保留的版本。")


def reconcile():
    if not state().paused:
        return
    with LOCK:
        peer = Peer(pairing())
        try:
            listing = peer.json("inventory/")
            remotes = {i["data"]["id"]: i for i in listing["records"]}
            # Assets must exist before a restored rich-text entry can refer to them.
            for item in remotes.values():
                peer.fetch_files(item["data"])
            with transaction.atomic():
                keys = set(Record.objects.values_list("pk", flat=True))
                for key in keys:
                    rec = Record.objects.get(pk=key)
                    other = remotes.pop(str(key), None)
                    if other and other["data"] == rec.snapshot():
                        rec.remote_version = other["version"]
                        rec.save(update_fields=["remote_version"])
                        Operation.objects.filter(record=rec).delete()
                    else:
                        Operation.objects.filter(record=rec).delete()
                        Operation.objects.create(record=rec, seq=rec.version, action="recover",
                            data=rec.snapshot(), state="conflict", remote=other, message="从旧备份恢复后的两端差异")
                for other in sorted(remotes.values(), key=lambda v: v["data"]["kind"] != "asset"):
                    persist_snapshot(other["data"], 0, "pull", local_copy=other["version"])
                SyncState.objects.filter(pk=1).update(remote_epoch=listing["epoch"], paused=False,
                    cursor=listing["cursor"] if "cursor" in listing else 0, message="已列出差异，请逐条核对。")
        finally:
            peer.session.close()


@admin
def dashboard(request):
    from django.contrib import messages
    if request.method == "POST":
        try:
            action = request.POST.get("action")
            if action == "run":
                synchronize()
            elif action == "resolve":
                resolve(request.POST.get("op"), request.POST.get("choice"))
            elif action == "reconcile":
                reconcile()
        except (ValueError, ValidationError, Conflict, requests.RequestException) as exc:
            messages.error(request, str(exc))
        return redirect("desk-sync")
    st = state()
    queue = Operation.objects.select_related("record").order_by("seq")
    status = {"configured": bool(pairing()), "pending": queue.count(),
              "conflicts": queue.filter(state="conflict").count(), "message": st.message,
              "last_sync": st.last_sync, "paused": st.paused}
    return render(request, "desk/sync.html", {"queue": queue, "status": status})


def worker(stop):
    while not stop.wait(5):
        try:
            synchronize()
        except (ValueError, OSError) as exc:
            SyncState.objects.filter(pk=1).update(message=f"同步配置无法读取：{exc}")
        finally:
            close_old_connections()
