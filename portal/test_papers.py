import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from PIL import Image
import requests

from .content import blob_path, write
from .models import Asset, Operation, Record, Revision
from .paper_metadata import lookup
from .paper_seed import seed_papers
from .sync import state, token, transfer_in, transfer_out


class PaperTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        static_root = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.enterClassContext(override_settings(STATIC_ROOT=static_root))
        call_command("collectstatic", interactive=False, verbosity=0)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(DATA_ROOT=self.root, MEDIA_ROOT=self.root / "files", PROFILE="test"))
        self.owner = get_user_model().objects.create_superuser("paper-owner", password="test-only")
        self.client.force_login(self.owner)
        self.public = Client()
        cache.clear()

    @staticmethod
    def payload(title, *, evidence=(), figures=(), **fields):
        data = {"title": title, "base_version": 0, **fields}
        for prefix, rows in (("evidence", evidence), ("figures", figures)):
            data[f"{prefix}-TOTAL_FORMS"] = len(rows)
            data[f"{prefix}-INITIAL_FORMS"] = 0
            for index, row in enumerate(rows):
                for key, value in row.items():
                    data[f"{prefix}-{index}-{key}"] = value
        return data

    def create(self, title="测试论文", **fields):
        result = self.client.post("/admin/new/papers/", self.payload(title, **fields))
        self.assertEqual(result.status_code, 302)
        return Record.objects.get(title=title)

    def ticket(self, record):
        preview = self.client.get(f"/admin/preview/{record.pk}/")
        return BeautifulSoup(preview.content, "html.parser").select_one('[name="ticket"]')["value"]

    def action(self, record, action, **values):
        record.refresh_from_db()
        return self.client.post(f"/admin/action/{record.pk}/{action}/", {"base_version": record.version, **values})

    def publish(self, record):
        self.action(record, "publish", ticket=self.ticket(record))
        record.refresh_from_db()

    def image(self):
        buffer = BytesIO()
        Image.new("RGB", (24, 14), "white").save(buffer, format="PNG")
        response = self.client.post("/admin/assets/", {"file": SimpleUploadedFile("figure.png", buffer.getvalue())})
        self.assertEqual(response.status_code, 302)
        return Asset.objects.get(name="figure.png")

    def test_empty_daily_library_seed_is_test_only_and_idempotent(self):
        with override_settings(PROFILE="local"):
            seed_papers()
            self.assertContains(self.public.get("/papers/"), "暂无论文")
            self.assertFalse(Record.objects.exists())
        seed_papers()
        self.assertEqual(Record.objects.filter(kind="papers").count(), 4)
        self.assertEqual(Record.objects.filter(kind="papers", live__isnull=False).count(), 4)
        self.assertFalse(Operation.objects.exists())
        seed_papers()
        self.assertEqual(Record.objects.filter(kind="papers").count(), 4)

    def test_permissions_and_publish_bibliography_then_add_guide_at_same_url(self):
        self.assertEqual(self.public.get("/admin/new/papers/").status_code, 302)
        self.assertEqual(self.public.post("/admin/papers/metadata/", {"identifier": "1706.03762"}).status_code, 302)
        record = self.create()
        url = f"/papers/{record.pk}/"
        self.assertEqual(self.public.get(url).status_code, 404)
        self.assertContains(self.public.get("/"), "0 篇论文")
        self.action(record, "publish", ticket=self.ticket(record))
        record.refresh_from_db()
        self.assertIsNone(record.live)
        original_ticket = self.ticket(record)
        fields = self.payload(record.title, source_url="https://example.org/paper", base_version=record.version)
        self.client.post(f"/admin/edit/{record.pk}/", fields)
        self.action(record, "publish", ticket=original_ticket)
        record.refresh_from_db()
        self.assertIsNone(record.live)
        self.publish(record)
        self.assertContains(self.public.get(url), "仅收录")
        self.assertContains(self.public.get("/"), "1 篇论文")
        fields.update(base_version=record.version, problem="为何罕见词能命中正文？", title="更新后的标题")
        self.client.post(f"/admin/edit/{record.pk}/", fields)
        self.assertContains(self.public.get(url), "测试论文")
        self.assertNotContains(self.public.get("/papers/?q=罕见词"), "更新后的标题")
        self.publish(record)
        self.assertContains(self.public.get(url), "有解读")
        self.assertContains(self.public.get("/papers/?q=罕见词"), "更新后的标题")
        self.action(record, "unpublish")
        self.assertEqual(self.public.get(url).status_code, 404)
        self.assertContains(self.public.get("/"), "0 篇论文")

    def test_pagination_order_context_and_cross_venue_counts(self):
        sample = {"source_url": "https://example.org/paper", "venue": "ICLR", "year": 2024,
                  "topics": ["推理优化"], "authors": ["Ada Example"], "method": "罕见术语 latent"}
        for index in range(26):
            data = {**sample, "title": f"论文 {index:02d}"}
            write(uuid4(), "papers", data, data, False, 0, "publish", queue=False)
        other = {**sample, "title": "跨会议论文", "venue": "NeurIPS", "year": 2023}
        write(uuid4(), "papers", other, other, False, 0, "publish", queue=False)
        undated = {"title": "无年份条目", "source_url": "https://example.org/unknown"}
        write(uuid4(), "papers", undated, undated, False, 0, "publish", queue=False)
        state_query = "view=topic&topic=推理优化&venue=ICLR&year=2024&q=ada+latent"
        first = self.public.get("/papers/?" + state_query)
        second = self.public.get("/papers/?" + state_query + "&page=2")
        self.assertEqual(len(first.context["page"].object_list), 24)
        self.assertEqual(len(second.context["page"].object_list), 2)
        self.assertContains(first, "NeurIPS 2023")
        self.assertNotContains(first, "跨会议论文")
        self.assertEqual(self.public.get("/papers/?page=2").context["page"].object_list[-1]["title"], "无年份条目")
        detail = self.public.get(second.context["page"].object_list[0]["reading_url"])
        self.assertEqual(parse_qs(urlsplit(detail.context["back_url"]).query)["page"], ["2"])
        self.assertEqual(parse_qs(urlsplit(detail.context["previous_paper"]["reading_url"]).query)["page"], ["1"])
        self.assertEqual(detail.context["next_paper"]["title"], second.context["page"].object_list[1]["title"])

    def test_figures_evidence_math_preview_and_attachment_revocation(self):
        asset = self.image()
        fig = {"asset": str(asset.pk), "caption": "受控实验方法图", "alt": "测试方法图替代文字"}
        evidence = {"metric": "准确率", "result": "95", "unit": "%", "baseline": "基线",
                    "conditions": "固定输入尺寸", "location": "Table 2"}
        record = self.create(source_url="https://example.org/paper", method=r"方法 \(x^2\)。",
                             evidence=[evidence], figures=[fig], files=[asset.pk], analysis="只适用于该输入。")
        url, file_url = f"/papers/{record.pk}/", f"/files/{asset.pk}/"
        self.assertEqual(self.public.get(file_url).status_code, 404)
        preview = self.client.get(f"/admin/preview/{record.pk}/?page=1")
        self.assertEqual(preview.headers["X-Frame-Options"], "SAMEORIGIN")
        self.publish(record)
        published = self.public.get(url)
        grab = lambda result: BeautifulSoup(result.content, "html.parser").select_one(".paper-reading").decode()
        self.assertEqual(grab(preview), grab(published))
        self.assertContains(published, "作者报告的结果")
        self.assertContains(published, "本站解读")
        self.assertContains(published, 'alt="测试方法图替代文字"')
        self.assertContains(published, "Table 2")
        response = self.public.get(file_url)
        self.assertEqual(response.status_code, 200)
        response.close()
        self.client.post("/admin/modules/", {"key": "papers", "title": "论文", "position": 35})
        self.assertEqual(self.public.get(url).status_code, 404)
        self.assertEqual(self.public.get(file_url).status_code, 404)
        self.client.post("/admin/modules/", {"key": "papers", "title": "论文", "position": 35, "enabled": "on"})
        self.action(record, "unpublish")
        self.assertEqual(self.public.get(file_url).status_code, 404)
        version = Revision.objects.filter(record=record).order_by("number").first()
        self.action(record, "restore", revision=version.pk)
        self.assertContains(self.client.get(f"/admin/preview/{record.pk}/?page=1"), "受控实验方法图")
        self.assertEqual(self.public.get(url).status_code, 404)

    def test_duplicate_identifiers_preserve_input_and_published_record(self):
        first = self.create("原论文", arxiv_id="https://arxiv.org/pdf/1706.03762v1.pdf",
                            source_url="https://arxiv.org/abs/1706.03762v1")
        self.publish(first)
        response = self.client.post("/admin/new/papers/",
                                    self.payload("输入需要保留", source_url="https://arxiv.org/abs/1706.03762v2"))
        self.assertContains(response, "这篇论文已经收录")
        self.assertContains(response, "输入需要保留")
        self.assertEqual(Record.objects.filter(kind="papers").count(), 1)
        self.assertEqual(first.draft["arxiv_version"], "v1")
        with patch("portal.desk.lookup", return_value={"title": "原论文", "arxiv_id": "1706.03762"}):
            url = "/admin/papers/metadata/"
            self.assertTrue(self.client.post(url, {"identifier": "1706.03762"}).json()["existing"])
            self.assertFalse(self.client.post(url, {"identifier": "1706.03762", "current": first.pk}).json()["existing"])

    def test_malformed_evidence_and_non_image_figure_rejected(self):
        response = self.client.post("/admin/new/papers/", self.payload("不完整数据", evidence=[{"metric": "成功率"}]))
        self.assertEqual(response.context["evidence"].forms[0].errors.as_data()["conditions"][0].code, "required")
        self.assertFalse(Record.objects.filter(kind="papers").exists())
        self.client.post("/admin/assets/", {"file": SimpleUploadedFile("text.txt", b"sample")})
        asset = Asset.objects.get(name="text.txt")
        response = self.client.post("/admin/new/papers/",
                                    self.payload("非法方法图", figures=[{"asset": asset.pk, "alt": "替代文字"}]))
        self.assertEqual(response.context["figures"].forms[0].errors.as_data()["asset"][0].code, "invalid_choice")
        self.assertFalse(Record.objects.filter(kind="papers").exists())

    def test_metadata_providers_normalize_cache_and_handle_failures(self):
        crossref = {"message": {"DOI": "10.1234/ABC", "title": ["<b>Source Paper</b>"],
                                "author": [{"given": "Ada", "family": "Lovelace"}], "type": "journal-article",
                                "published": {"date-parts": [[2024]]}, "container-title": ["Venue"]}}
        with patch("portal.paper_metadata.content", return_value=json.dumps(crossref).encode()) as fetch:
            data = lookup("https://doi.org/10.1234/ABC")
            self.assertEqual(data["doi"], "10.1234/abc")
            self.assertEqual(data["title"], "Source Paper")
            self.assertEqual(data["authors"], "Ada Lovelace")
            self.assertEqual(data["year"], 2024)
            self.assertEqual(lookup("doi:10.1234/abc"), data)
            fetch.assert_called_once_with("https://api.crossref.org/works/10.1234/abc")
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><id>https://arxiv.org/abs/1706.03762v7</id><title>Source Paper</title>
          <author><name>Ada Lovelace</name></author><published>2017-06-12</published></entry></feed>"""
        with patch("portal.paper_metadata.content", return_value=atom):
            data = lookup("arXiv:1706.03762v7")
            self.assertEqual(data["arxiv_version"], "v7")
            self.assertEqual(data["preprint_year"], 2017)
        with patch("portal.paper_metadata.content", side_effect=requests.Timeout):
            self.assertEqual(self.client.post("/admin/papers/metadata/", {"identifier": "10.1234/timeout"}).status_code, 502)
        with patch("portal.paper_metadata.content") as fetch:
            self.assertEqual(self.client.post("/admin/papers/metadata/", {"identifier": "https://example.org"}).status_code, 400)
            fetch.assert_not_called()
        self.assertFalse(Record.objects.exists())

    def test_metadata_csrf_and_non_admin(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post("/admin/papers/metadata/", {"identifier": "1706.03762"}).status_code, 403)
        ordinary = get_user_model().objects.create_user("ordinary")
        client.force_login(ordinary)
        self.assertEqual(client.get("/admin/new/papers/").status_code, 302)

    def test_missing_attachment_stays_draft(self):
        asset = self.image()
        record = self.create(source_url="https://example.org/paper", figures=[{
            "asset": str(asset.pk), "alt": "待补齐的图", "caption": "",
        }])
        blob_path(asset.digest).unlink()
        self.assertContains(self.client.get(f"/admin/preview/{record.pk}/"), "附件缺失")
        self.assertContains(self.client.get(f"/admin/preview/{record.pk}/?page=1"), "方法图文件待补齐")
        self.action(record, "publish", ticket=self.ticket(record))
        record.refresh_from_db()
        self.assertIsNone(record.live)

    def test_matching_target_publication_clears_waiting_without_losing_newer_draft(self):
        data = {"title": "原公开版", "source_url": "https://example.org/paper", "body": ""}
        key = uuid4()
        record = write(key, "papers", data, data, False, 0, "publish", queue=False, remote_version=1)
        revised = {**data, "title": "已在目标站预览的修改"}
        record = write(key, "papers", revised, revised, False, record.version, "publish")
        queued = Operation.objects.get(record=record)
        queued.state = "waiting"
        queued.save(update_fields=["state"])
        pending = queued.data
        newer = {**revised, "title": "同步期间再次修改"}
        record = write(key, "papers", newer, revised, False, record.version, "draft")

        class Target:
            def json(self, route):
                return {"epoch": "test", "events": [{"data": pending, "cursor": 1, "version": 2}]}

            def fetch_files(self, snapshot):
                pass

        transfer_in(Target(), {"epoch": "test"})
        record.refresh_from_db()
        self.assertEqual(record.draft, newer)
        self.assertEqual(record.live, revised)
        self.assertEqual(record.remote_version, 2)
        self.assertEqual(Operation.objects.get(record=record).action, "draft")

    def test_sync_old_peer_waiting_preserves_compatible_item_progress(self):
        paper = self.create()
        bookmark = write(uuid4(), "bookmarks", {"title": "同步对照", "source_url": "https://example.org"},
                         None, False, 0, "draft")

        class OldPeer:
            def __init__(self):
                self.sent = []

            def request(self, method, route, **kwargs):
                self.sent.append(kwargs["json"]["data"]["kind"])
                response = requests.Response()
                response.status_code = 200
                response._content = b'{"version":1}'
                return response

        peer = OldPeer()
        transfer_out(peer, {"fields": {"bookmarks": ["title", "source_url"]}, "release": "0.1.12", "epoch": "old"})
        self.assertEqual(peer.sent, ["bookmarks"])
        self.assertEqual(Operation.objects.get(record=paper).state, "waiting")
        self.assertFalse(Operation.objects.filter(record=bookmark).exists())

    @override_settings(PROFILE="peer-test")
    def test_sync_draft_roundtrip_idempotency_conflict_and_target_publication(self):
        epoch = str(state().epoch)
        headers = {"Authorization": "Bearer " + token()}
        record_id = str(uuid4())
        fields = {"title": "来自客户端", "source_url": "https://example.org/paper", "body": "", "topics": ["推理"]}
        snapshot = {"id": record_id, "kind": "papers", "draft": fields, "live": None, "deleted": False}
        request = {"op": str(uuid4()), "epoch": epoch, "base": 0, "action": "draft",
                   "release": "0.1.13", "data": snapshot}
        send = lambda: self.public.post("/sync/v1/push/", request, content_type="application/json", headers=headers)
        self.assertIn("figures", self.public.get("/sync/v1/info/", headers=headers).json()["fields"]["papers"])
        self.assertEqual(send().json(), {"version": 1})
        self.assertEqual(send().json(), {"version": 1})
        self.assertEqual(self.public.get(f"/papers/{record_id}/").status_code, 404)
        request.update(op=str(uuid4()), base=1, action="publish", data={**snapshot, "live": fields})
        self.assertEqual(send().status_code, 422)
        record = Record.objects.get(pk=record_id)
        self.publish(record)
        self.assertContains(self.public.get(f"/papers/{record_id}/"), fields["title"])
        request.update(op=str(uuid4()), base=1, action="draft", data=snapshot)
        self.assertEqual(send().status_code, 409)
        changes = self.public.get("/sync/v1/changes/?after=0", headers=headers).json()["events"]
        self.assertEqual([item["version"] for item in changes], [1, 2])
        self.assertEqual(changes[-1]["data"]["live"]["topics"], ["推理"])
