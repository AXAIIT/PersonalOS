from copy import deepcopy
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings

from .finance_strategies import COPY_DEFAULTS, STRATEGIES, STRATEGY_KEYS
from .models import Record
from .sync import verify_snapshot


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
        self.assertNotContains(listing, "/admin/new/strategies/")
        self.assertEqual(self.client.get("/admin/new/strategies/").status_code, 404)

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
                self.assertEqual(self.client.post(action + "delete/", {"base_version": record.version}).status_code, 404)
                self.assertRedirects(self.client.post(action + "unpublish/", {"base_version": record.version}), editor)
                self.assertContains(visitor.get(article), entry["title"])
                self.assertNotContains(visitor.get(article), title)
