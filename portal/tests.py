import re
from contextlib import closing
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.templatetags.static import static
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from PIL import Image

from .access import SESSION_DEADLINE
from .content import write
from .models import Asset, Operation, Record, Revision
from .sync import state, token


class LocalWebsiteTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        static_directory = cls.enterClassContext(TemporaryDirectory())
        cls.enterClassContext(override_settings(STATIC_ROOT=Path(static_directory)))
        call_command("collectstatic", interactive=False, verbosity=0)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        override = override_settings(DATA_ROOT=root, MEDIA_ROOT=root / "files")
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_login(get_user_model().objects.create_superuser("owner", password="test-only"))
        self.visitor = Client()

    def test_login_has_a_fixed_deadline_and_preserves_requested_page(self):
        destination = "/recipes/plan/?mode=meals"
        browser = Client()
        login = browser.post("/admin/login/", {"username": "owner", "password": "test-only", "next": destination})
        self.assertRedirects(login, destination)
        cookie = login.cookies[settings.SESSION_COOKIE_NAME]
        self.assertIn(int(cookie["max-age"]), range(28800 - 2, 28800 + 1))
        key = browser.session.session_key
        cutoff = Session.objects.get(pk=key).expire_date
        self.assertAlmostEqual(browser.session[SESSION_DEADLINE], cutoff.timestamp(), places=5)

        with patch("portal.access.timezone.now", return_value=cutoff - timedelta(minutes=1)):
            added = browser.post(destination, {"mode": "meals", "action": "slot-add"})
            self.assertEqual(added.status_code, 302)
            self.assertEqual(Record.objects.filter(kind="recipe_meal").count(), 1)
            self.assertEqual(Session.objects.get(pk=key).expire_date, cutoff)

        with patch("portal.access.timezone.now", return_value=cutoff):
            denied = browser.post(destination, {"mode": "meals", "action": "slot-add"})
            self.assertEqual(denied.status_code, 302)
            self.assertEqual(parse_qs(urlsplit(denied.url).query)["next"], [destination])
            self.assertEqual(Record.objects.filter(kind="recipe_meal").count(), 1)
        self.assertEqual(int(denied.cookies[settings.SESSION_COOKIE_NAME]["max-age"]), 0)
        self.assertEqual(Session.objects.get(pk=key).expire_date, cutoff)

    def test_old_sessions_and_non_owner_accounts_cannot_access_private_pages(self):
        self.assertEqual(self.visitor.get("/admin/account/").status_code, 302)
        for url in ("/register/", "/signup/"):
            self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertEqual(self.client.get("/admin/password_reset/").status_code, 404)
        self.assertContains(self.visitor.get("/admin/login/"), "登录有效期为 8 小时。")

        ordinary = get_user_model().objects.create_user("ordinary", password="test-only", is_staff=True)
        attempt = self.visitor.post("/admin/login/", {"username": ordinary.username, "password": "test-only"})
        self.assertContains(attempt, "请使用管理员账号登录。")
        self.visitor.force_login(ordinary)
        self.assertEqual(self.visitor.get("/admin/account/").status_code, 403)
        self.assertEqual(self.visitor.get("/recipes/plan/").status_code, 403)

        session = self.client.session
        del session[SESSION_DEADLINE]
        session.save()
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.assertEqual(self.client.get("/recipes/").status_code, 200)

    def new_document(self, title, **fields):
        response = self.client.post("/admin/new/documents/", {"title": title, "base_version": 0, **fields})
        self.assertEqual(response.status_code, 302)
        return Record.objects.get(title=title)

    def preview_ticket(self, record):
        response = self.client.get(f"/admin/preview/{record.id}/")
        return re.search(r'name="ticket" value="([^"]+)"', response.content.decode())[1]

    def publish(self, record):
        record.refresh_from_db()
        return self.client.post(f"/admin/action/{record.id}/publish/", {
            "ticket": self.preview_ticket(record), "base_version": record.version,
        })

    def test_draft_preview_publish_and_shared_file(self):
        data = BytesIO()
        Image.new("RGB", (3, 3), "green").save(data, format="PNG")
        response = self.client.post("/admin/assets/", {
            "file": SimpleUploadedFile("test.png", data.getvalue(), content_type="image/png"),
        })
        self.assertEqual(response.status_code, 302)
        asset = Asset.objects.get()
        file_url = f"/files/{asset.id}/"
        first = self.new_document("甲", body=f'<h2>标题</h2><img data-asset="{asset.id}">', files=[asset.id])
        second = self.new_document("乙", files=[asset.id])
        url = f"/documents/{first.id}/"
        self.assertEqual(self.visitor.get(url).status_code, 404)
        self.assertEqual(self.visitor.get(file_url).status_code, 404)
        with closing(self.client.get(file_url)) as draft_file:
            self.assertIn("no-store", draft_file["Cache-Control"])
            self.assertNotIn("ETag", draft_file)
        preview = self.client.get(f"/admin/preview/{first.id}/?page=1")
        self.assertContains(preview, file_url)
        self.assertEqual(preview.headers["X-Frame-Options"], "SAMEORIGIN")
        self.publish(first)
        self.publish(second)
        self.assertContains(self.visitor.get(url), file_url)
        with closing(self.visitor.get(file_url)) as published_file:
            self.assertEqual(published_file.status_code, 200)
            self.assertIn("no-cache", published_file["Cache-Control"])
            self.assertIn("private", published_file["Cache-Control"])
            etag = published_file["ETag"]
        revalidated = self.visitor.get(file_url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(revalidated.status_code, 304)
        self.assertEqual(revalidated["ETag"], etag)
        first.refresh_from_db()
        self.client.post(f"/admin/edit/{first.id}/", {"title": "甲的草稿", "base_version": first.version})
        self.assertNotContains(self.visitor.get(url), "甲的草稿")
        first.refresh_from_db()
        rev = Revision.objects.filter(record=first).order_by("number").first()
        self.client.post(f"/admin/action/{first.id}/restore/", {"revision": rev.id, "base_version": first.version})
        self.assertContains(self.client.get(f"/admin/preview/{first.id}/?page=1"), file_url)
        for record in (first, second):
            record.refresh_from_db()
            self.client.post(f"/admin/action/{record.id}/unpublish/", {"base_version": record.version})
            self.assertEqual(self.visitor.get(f"/documents/{record.id}/").status_code, 404)
            response = self.visitor.get(file_url, HTTP_IF_NONE_MATCH=etag)
            self.assertEqual(response.status_code, 304 if record == first else 404)
            response.close()

    def test_preview_ticket_is_invalidated_and_changes_keep_a_history(self):
        record = self.new_document("草稿一")
        ticket = self.preview_ticket(record)
        for i in range(2, 5):
            record.refresh_from_db()
            self.client.post(f"/admin/edit/{record.id}/", {"title": f"草稿{i}", "base_version": record.version})
        response = self.client.post(f"/admin/action/{record.id}/publish/", {"ticket": ticket, "base_version": 1})
        self.assertRedirects(response, f"/admin/preview/{record.id}/")
        record.refresh_from_db()
        self.assertIsNone(record.live)
        self.assertEqual(Revision.objects.filter(record=record).count(), 4)
        self.assertEqual(Operation.objects.filter(record=record).count(), 1)
        self.assertEqual(Operation.objects.get(record=record).local["title"], "草稿4")

    def test_public_portal_and_anonymous_permissions(self):
        self.assertContains(self.visitor.get("/"), "币安现货行情")
        finance = self.visitor.get("/finance/")
        self.assertContains(finance, '<h1 id="finance-title">金融</h1>', html=True)
        self.assertContains(finance, 'href="https://www.binance.com/zh-CN" target="_blank" rel="noopener noreferrer"')
        self.assertContains(finance, 'href="https://www.okx.com/zh-hans" target="_blank" rel="noopener noreferrer"')
        for path, symbol in (("/finance/", "BTCUSDT"), ("/finance/market/spot/ETHUSDT/", "ETHUSDT")):
            page = self.visitor.get(path)
            self.assertContains(page, f'data-symbol="{symbol}"')
            if path == "/finance/":
                self.assertContains(page, "data-markets")
                self.assertNotContains(page, "data-instrument-page")
            else:
                self.assertNotContains(page, "data-markets")
                self.assertContains(page, "data-instrument-page")
                self.assertNotContains(page, 'href="/finance/?market=spot"')
                self.assertIn("ETH", page.context["asset_logos"])
            self.assertContains(page, "data-chart")
            self.assertNotContains(page, "只读账户")
            self.assertNotContains(page, "覆盖清单")
        strategy = self.visitor.get("/finance/strategy/")
        self.assertContains(strategy, '<a href="/finance/strategy/" aria-current="page">投资策略</a>', html=True)
        self.assertContains(strategy, "定投真的能穿越牛熊吗？")
        self.assertNotContains(strategy, static("portal/strategy-dca.js"))
        self.assertNotContains(finance, "定投真的能穿越牛熊吗？")
        self.assertNotContains(strategy, "data-markets")
        self.assertNotContains(strategy, "data-chart")
        self.assertEqual(self.visitor.get("/admin/").status_code, 302)
        self.assertEqual(self.visitor.post("/admin/new/documents/", {"title": "公开写入"}).status_code, 302)
        self.assertFalse(Record.objects.exists())

    def test_binance_market_boards_and_details_start_on_daily_candles(self):
        for path in ("/finance/", "/finance/?market=spot", "/finance/market/spot/ETHUSDT/",
                     "/finance/?market=tradfi", "/finance/market/tradfi/SPCX/"):
            with self.subTest(path=path):
                page = self.visitor.get(path)
                self.assertContains(page, '<span data-period-label>1日</span>')
                self.assertContains(page, 'data-period="1d" aria-pressed="true"')
                self.assertContains(page, '<option value="1d" data-native="1d" selected>1日</option>')
                if "/market/" not in path:
                    self.assertContains(page, ">加密货币（现货）</a>")
                if "tradfi" not in path:
                    self.assertContains(page, 'data-period="15m" aria-pressed="false">15分</button>')

    def test_spot_detail_uses_rolling_24h_change_and_market_keeps_daily_change_label(self):
        market = self.visitor.get("/finance/?market=spot")
        self.assertContains(market, '<button type="button" data-sort-key="change">当日涨跌（UTC）</button>', html=True)
        self.assertContains(market, 'class="finance-workspace-splitter" data-workspace-splitter role="separator"', html=False)

        spot = self.visitor.get("/finance/market/spot/BTCUSDT/")
        self.assertContains(spot, "24h 涨跌幅")
        self.assertNotContains(spot, "当日涨跌（UTC）")

        tradfi = self.visitor.get("/finance/market/tradfi/SPCX/")
        self.assertContains(tradfi, "交易日涨跌")

    def test_strategy_directory_and_standalone_article(self):
        directory = "/finance/strategy/"
        article = directory + "dollar-cost-averaging/"
        index = self.visitor.get(directory)
        self.assertContains(index, f'href="{article}"', count=1)
        self.assertNotContains(index, "data-dca-history")

        page = self.visitor.get(article)
        self.assertContains(page, f'<a class="strategy-crumb-parent" href="{directory}">投资策略</a>', html=True)
        self.assertContains(page, f'<a href="{directory}" aria-current="true">投资策略</a>', html=True)
        self.assertContains(page, static("portal/strategy-dca-data.json"))
        self.assertContains(page, "https://www.bilibili.com/video/BV1ocsG64EdC/", count=1)
        self.assertNotContains(page, "BV1ocsG64EdC/?t=")
        for date in ("06-30", "07-31", "08-31", "09-30", "10-30", "11-13"):
            self.assertContains(page, f'<th scope="row">{date}</th>', html=True)
        self.assertEqual(self.visitor.get(directory + "missing/").status_code, 404)

    def test_creation_page_uses_content_hashed_layout_css(self):
        stylesheet = static("desk/workspace.css")
        self.assertRegex(stylesheet, r"^/static/desk/workspace\.[a-f0-9]{12}\.css$")
        self.assertContains(self.client.get("/admin/"), stylesheet)
        result = self.visitor.get(stylesheet)
        self.addCleanup(result.close)
        self.assertEqual(result.status_code, 200)
        self.assertIn(b".creation-card", b"".join(result.streaming_content))

    def test_papers_is_an_empty_public_module_and_respects_navigation_settings(self):
        self.assertContains(self.visitor.get("/"), 'href="/papers/"', count=2)
        page = self.visitor.get("/papers/")
        self.assertContains(page, "暂无论文")
        self.assertNotContains(page, "entry-row")
        self.assertFalse(Record.objects.exists())
        self.assertContains(self.client.get("/admin/new/papers/"), "新建论文")

        result = self.client.post("/admin/modules/", {"key": "papers", "title": "论文笔记", "position": 35, "enabled": "on"})
        self.assertRedirects(result, "/admin/modules/")
        self.assertContains(self.visitor.get("/papers/"), '<h1 id="papers-title">论文笔记</h1>', html=True)

        result = self.client.post("/admin/modules/", {"key": "papers", "title": "论文笔记", "position": 35})
        self.assertRedirects(result, "/admin/modules/")
        self.assertEqual(self.visitor.get("/papers/").status_code, 404)
        self.assertNotContains(self.visitor.get("/"), 'href="/papers/"')

    @override_settings(PROFILE="peer-test", RELEASE="0.1.0")
    def test_peer_conflict_and_idempotent_retry(self):
        request = {"epoch": str(state().epoch), "op": str(uuid4()), "base": 0, "action": "draft",
                   "release": "0.1.0", "data": {"id": str(uuid4()), "kind": "documents",
                   "draft": {"title": "第一次保存"}, "live": None, "deleted": False}}
        headers = {"Authorization": "Bearer " + token()}

        def post():
            return self.visitor.post("/sync/v1/push/", request, content_type="application/json", headers=headers)

        self.assertEqual(post().json(), {"version": 1})
        self.assertEqual(post().json(), {"version": 1})
        rec = Record.objects.get()
        self.assertEqual(rec.version, 1)
        write(rec.id, rec.kind, {"title": "线上修改"}, None, False, 1, "draft")
        request["op"] = str(uuid4())
        request["base"] = 1
        self.assertEqual(post().status_code, 409)
        self.assertEqual(post().json()["remote"]["data"]["draft"]["title"], "线上修改")
