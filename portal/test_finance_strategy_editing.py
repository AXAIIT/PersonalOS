from copy import deepcopy
from unittest.mock import Mock
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings

from .finance_strategies import COPY_DEFAULTS, STRATEGIES, STRATEGY_KEYS
from .models import Operation, Record
from .sync import transfer_out, verify_snapshot


@override_settings(STORAGES={**settings.STORAGES, "staticfiles": {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
}})
class StrategyEditingTest(TestCase):
    def test_builtin_strategies_can_be_edited_without_replacing_tools(self):
        owner = get_user_model().objects.create_superuser("strategy-owner")
        self.client.force_login(owner)
        visitor = Client()
        listing = self.client.get("/admin/content/strategies/")
        overview = self.client.get("/admin/")
        self.assertContains(overview, 'href="/admin/content/strategies/"')
        self.assertContains(listing, "/admin/new/strategies/")

        tools = {"dollar-cost-averaging": "data-dca-cost", "financial-independence": "data-fi-form"}
        for slug, entry in STRATEGIES.items():
            with self.subTest(slug=slug):
                key = STRATEGY_KEYS[slug]
                block = next(iter(COPY_DEFAULTS[slug]["blocks"]))
                field = "copy_" + block
                article = f"/finance/strategy/{slug}/"
                editor = f"/admin/edit/{key}/"
                preview = f"/admin/preview/{key}/"
                action = f"/admin/action/{key}/"
                self.assertContains(listing, entry["title"])
                self.assertContains(listing, f'href="{editor}"')
                self.assertContains(visitor.get(article), tools[slug])
                self.assertNotContains(visitor.get(article), editor)
                self.assertContains(self.client.get(article), editor)
                self.assertEqual(visitor.get(editor).status_code, 302)
                self.assertEqual(visitor.post(editor, {"title": "访客写入"}).status_code, 302)
                self.assertFalse(Record.objects.filter(pk=key).exists())
                form = self.client.get(editor).context["form"]
                self.assertEqual(form["title"].value(), entry["title"])
                self.assertEqual(form[field].value(), COPY_DEFAULTS[slug]["blocks"][block]["html"])

                title = "策略修订验收 " + slug
                values = {"base_version": 0, "title": title, "summary": "新的目录摘要", "intro": "新的导语",
                          field: "<p>修订正文 <strong>保留格式</strong></p><script>unsafe()</script>"}
                self.assertRedirects(self.client.post(editor, values), editor)
                record = Record.objects.get(pk=key)
                self.assertEqual(set(record.draft["strategy_blocks"]), {block})
                self.assertNotContains(visitor.get(article), title)
                page = self.client.get(preview + "?page=1")
                for expected in (title, "新的导语", "保留格式", tools[slug]):
                    self.assertContains(page, expected)
                self.assertNotContains(page, "unsafe()")
                ticket = self.client.get(preview).context["ticket"]
                self.assertRedirects(self.client.post(action + "publish/", {"base_version": record.version,
                                                                          "ticket": ticket}), editor)
                public = visitor.get(article)
                for expected in (title, "修订正文", tools[slug]):
                    self.assertContains(public, expected)
                self.assertContains(visitor.get("/finance/strategy/"), "新的目录摘要")
                record.refresh_from_db()
                verify_snapshot(record.snapshot())
                invalid = deepcopy(record.snapshot())
                invalid["id"] = str(uuid4())
                with self.assertRaises(ValidationError):
                    verify_snapshot(invalid)
                self.assertRedirects(self.client.post(action + "unpublish/", {"base_version": record.version}), editor)
                self.assertContains(visitor.get(article), entry["title"])
                self.assertNotContains(visitor.get(article), title)


    def test_new_strategy_has_stable_public_url_and_can_be_removed(self):
        owner = get_user_model().objects.create_superuser("strategy-author")
        self.client.force_login(owner)
        visitor = Client()
        listing = "/admin/content/strategies/"
        editor = "/admin/new/strategies/"
        directory = "/finance/strategy/"
        values = {"title": "新策略验收稿", "summary": "目录摘要", "intro": "策略导语", "base_version": 0,
                  "body": '<p><strong>正文段落</strong> <a href="https://example.org/">来源</a></p><script>unsafe()</script>'}
        self.assertEqual(visitor.post(editor, values).status_code, 302)
        self.assertContains(self.client.get(editor), "新建投资策略")
        empty = self.client.post(editor, {**values, "body": "<p><br></p>"})
        self.assertContains(empty, "请输入策略正文。")
        self.assertFalse(Record.objects.filter(kind="strategies").exists())

        response = self.client.post(editor, values)
        record = Record.objects.get(kind="strategies")
        self.assertRedirects(response, f"/admin/edit/{record.pk}/")
        article = f"{directory}{record.pk}/"
        preview = f"/admin/preview/{record.pk}/"
        action = f"/admin/action/{record.pk}/"
        self.assertContains(self.client.get(listing), values["title"])
        self.assertNotContains(visitor.get(directory), values["title"])
        self.assertEqual(visitor.get(article).status_code, 404)
        self.assertEqual(visitor.get(preview + "?page=1").status_code, 302)
        page = self.client.get(preview + "?page=1")
        self.assertContains(page, "<strong>正文段落</strong>")
        self.assertNotContains(page, "unsafe()")
        ticket = self.client.get(preview).context["ticket"]
        published = self.client.post(action + "publish/", {"base_version": record.version, "ticket": ticket})
        self.assertRedirects(published, f"/admin/edit/{record.pk}/")
        self.assertContains(visitor.get(directory), article)
        self.assertContains(visitor.get(article), "策略导语")
        record.refresh_from_db()
        verify_snapshot(record.snapshot())
        self.assertContains(visitor.get(article), "正文段落")

        self.client.post(action + "delete/", {"base_version": record.version - 1})
        self.assertEqual(visitor.get(article).status_code, 200)
        self.assertEqual(self.client.get(action + "delete/").status_code, 405)
        self.assertRedirects(self.client.post(action + "delete/", {"base_version": record.version}), listing)
        self.assertEqual(visitor.get(article).status_code, 404)
        self.assertNotContains(visitor.get(directory), values["title"])
        self.assertNotContains(self.client.get(listing), values["title"])
        record.refresh_from_db()
        self.assertTrue(record.deleted)
        verify_snapshot(record.snapshot())

    def test_deleting_untouched_builtin_hides_original_and_waits_for_old_sync_target(self):
        owner = get_user_model().objects.create_superuser("strategy-cleanup")
        self.client.force_login(owner)
        slug = "dollar-cost-averaging"
        key = STRATEGY_KEYS[slug]
        visitor = Client()
        listing = "/admin/content/strategies/"
        article = f"/finance/strategy/{slug}/"
        action = f"/admin/action/{key}/delete/"
        self.assertContains(self.client.get(listing), action)
        self.assertFalse(Record.objects.filter(pk=key).exists())
        self.assertContains(visitor.get(article), "data-dca-cost")
        self.assertRedirects(self.client.post(action, {"base_version": 0}), listing)
        self.assertEqual(visitor.get(article).status_code, 404)
        self.assertEqual(self.client.get(f"/admin/edit/{key}/").status_code, 404)
        self.assertNotContains(visitor.get("/finance/strategy/"), STRATEGIES[slug]["title"])
        self.assertContains(visitor.get("/finance/strategy/financial-independence/"), "data-fi-form")
        record = Record.objects.get(pk=key)
        self.assertTrue(record.deleted)
        verify_snapshot(record.snapshot())
        if not settings.PROFILE.startswith("peer-"):
            mock = Mock()
            transfer_out(mock, {"fields": {"strategies": ["title", "summary", "intro", "strategy_blocks"]},
                                "release": settings.RELEASE})
            mock.request.assert_not_called()
            self.assertEqual(Operation.objects.get(record=record).state, "waiting")
