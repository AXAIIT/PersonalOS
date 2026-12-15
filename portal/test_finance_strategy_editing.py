import json
from copy import deepcopy
from unittest.mock import Mock
from uuid import uuid4

from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings

from .content import write
from .finance_strategies import COMPONENTS, STRATEGIES, STRATEGY_KEYS, builtin_strategy_draft, clean_strategy_article, render_strategy_document
from .models import Operation, Record
from .sync import transfer_out, verify_snapshot


@override_settings(STORAGES={**settings.STORAGES, "staticfiles": {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
}})
class StrategyEditingTest(TestCase):
    def test_live_component_frame_is_private_and_serves_trusted_fragments(self):
        dca = "/admin/strategy-components/dollar-cost-averaging/"
        self.assertRedirects(self.client.get(dca), "/admin/login/?next=" + dca, fetch_redirect_response=False)
        self.client.force_login(get_user_model().objects.create_superuser("strategy-live-preview"))
        page = self.client.get(dca)
        self.assertEqual(page.headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertContains(page, '<template data-preview-component="dca-cost">')
        self.assertContains(page, "data-dca-cost")
        self.assertContains(page, "strategy-dca.js")
        self.assertContains(self.client.get("/admin/strategy-components/financial-independence/"), "data-fi-calculator")
        self.assertEqual(self.client.get("/admin/strategy-components/unknown/").status_code, 404)
        new_strategy = self.client.get("/admin/new/strategies/")
        self.assertNotContains(new_strategy, 'class="edit-aside"')
        self.assertContains(new_strategy, "保存草稿")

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
                body = form["body"].value()
                self.assertIn("<h2 data-strategy-anchor=", body)
                self.assertEqual(body.count("data-strategy-component="), len(COMPONENTS[slug]))
                self.assertFalse(any(name.startswith("copy_") for name in form.fields))

                title = "策略修订验收 " + slug
                values = {"base_version": 0, "title": title, "summary": "新的目录摘要", "intro": "新的导语",
                          "body": "<h2>自由新增标题</h2><p>修订正文 <strong>保留格式</strong></p>"
                                  "<script>unsafe()</script>" + body}
                self.assertRedirects(self.client.post(editor, values), editor)
                record = Record.objects.get(pk=key)
                self.assertIn("<h2>自由新增标题</h2>", record.draft["strategy_document"])
                self.assertNotContains(visitor.get(article), title)
                page = self.client.get(preview + "?page=1")
                for expected in (title, "新的导语", "保留格式", tools[slug], 'href="#article-section-1"'):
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

    def test_legacy_body_opens_as_one_document_and_can_be_restored(self):
        owner = get_user_model().objects.create_superuser("legacy-strategy-owner")
        self.client.force_login(owner)
        slug = "dollar-cost-averaging"
        key = STRATEGY_KEYS[slug]
        editor = f"/admin/edit/{key}/"
        record = write(key, "strategies", {**builtin_strategy_draft(slug),
                       "strategy_blocks": {"dca_start_1": "旧的纯文本正文", "dca_peaks_3": "<p>以前修订的段落</p>"}},
                       None, False, 0, "draft")
        body = self.client.get(editor).context["form"]["body"].value()
        self.assertIn("以前修订的段落", body)
        self.assertIn("<p>旧的纯文本正文</p>", body)
        self.assertRedirects(self.client.post(editor, {"title": record.title, "body": body, "base_version": 1,
                                                        "summary": "", "intro": ""}), editor)
        record.refresh_from_db()
        self.assertIn("strategy_blocks", record.draft)
        self.assertEqual(record.draft["summary"], "")
        self.assertRedirects(self.client.post(editor, {"title": record.title, "body": "<p>整篇重写</p>",
                                                        "base_version": 2}), editor)
        record.refresh_from_db()
        self.assertIn("strategy_document", record.draft)
        verify_snapshot(record.snapshot())
        self.assertNotContains(self.client.get(f"/admin/preview/{key}/?page=1"), "data-dca-cost")
        revision_id = record.revision_set.get(number=1).pk
        self.assertRedirects(self.client.post(f"/admin/action/{key}/restore/", {"base_version": 3,
                                                                              "revision": revision_id}), editor)
        self.assertIn("以前修订的段落", self.client.get(editor).context["form"]["body"].value())

    def test_component_markers_are_restricted_to_the_builtin_article(self):
        slug = "financial-independence"
        text = "<p>正文</p>"
        card = '<div data-strategy-component="fi-calculator"></div>'
        self.assertEqual(clean_strategy_article(text + card, slug), text + card)
        for invalid in (card * 2, card.replace("fi-calculator", "dca-cost"), f"<blockquote>{card}</blockquote>"):
            with self.assertRaises(ValidationError):
                clean_strategy_article(text + invalid, slug)

    @staticmethod
    def configured_marker(key, values):
        marker = BeautifulSoup("", "html.parser").new_tag("div", attrs={
            "data-strategy-component": key, "data-strategy-settings": json.dumps(values, ensure_ascii=False)})
        return str(marker)

    def test_settings_are_saved_previewed_and_published_only_with_the_draft(self):
        slug = "financial-independence"
        key = STRATEGY_KEYS[slug]
        self.client.force_login(get_user_model().objects.create_superuser("component-author"))
        editor = f"/admin/edit/{key}/"
        visitor = Client()
        public = f"/finance/strategy/{slug}/"
        marker = self.configured_marker("fi-calculator", {
            "title": "家庭试算 <b>不是 HTML</b>", "source": "示例预算", "url": "https://example.org/budget",
            "spending": "25000", "realRate": "4"})
        self.assertRedirects(self.client.post(editor, {"base_version": 0, "title": "测试", "body": marker}), editor)
        record = Record.objects.get(pk=key)
        self.assertEqual(record.draft["strategy_component_version"], 1)
        self.assertEqual(self.client.get(editor).context["form"]["body"].value(), record.draft["strategy_document"])
        verify_snapshot(record.snapshot())
        self.assertNotContains(visitor.get(public), "示例预算")
        preview = f"/admin/preview/{key}/"
        page = self.client.get(preview + "?page=1")
        ticket = self.client.get(preview).context["ticket"]
        self.assertRedirects(self.client.post(f"/admin/action/{key}/publish/",
                                              {"base_version": record.version, "ticket": ticket}), editor)
        for response in (page, visitor.get(public)):
            soup = BeautifulSoup(response.content, "html.parser")
            self.assertEqual(soup.select_one("[data-fi-calculator] input[name=spending]")["value"], "25000")
            self.assertEqual(soup.select_one("[data-fi-calculator] input[name=realRate]")["value"], "4")
            self.assertEqual(soup.select_one('a[href="https://example.org/budget"]').get_text(), "示例预算")
            self.assertIn("家庭试算 <b>不是 HTML</b>", soup.get_text())
            self.assertNotContains(response, "<b>不是 HTML</b>")

    def test_trusted_dataset_terms_and_reference_overrides(self):
        body = "".join([
            self.configured_marker("dca-history", {"dataset": "ndx,2000-03", "view": "cost"}),
            self.configured_marker("dca-terms", {"term1": "每月投入", "note1": "按月投入相同金额。"}),
            self.configured_marker("dca-sources", {"ref1": "一手资料", "link1": "https://example.org/source"}),
        ])
        html, _, _ = render_strategy_document("dollar-cost-averaging", body)
        soup = BeautifulSoup(html, "html.parser")
        chart = soup.select_one("[data-dca-history]")
        self.assertEqual(chart["data-default-index"], "ndx,2000-03")
        self.assertTrue(chart["data-source"].endswith("strategy-dca-data.json"))
        self.assertEqual(chart.select_one("[data-history-view] option[selected]")["value"], "cost")
        self.assertEqual(soup.select_one(".dca-glossary dt").get_text(), "每月投入")
        self.assertEqual(soup.select_one(".dca-glossary dd").get_text(), "按月投入相同金额。")
        self.assertEqual(soup.select_one(".strategy-sources a")["href"], "https://example.org/source")
        self.assertIn("一手资料", soup.select_one(".strategy-sources a").get_text())
        self.assertTrue(soup.select_one("a[download]")["href"].endswith("strategy-dca-data.json"))

    def test_settings_reject_unsafe_unknown_and_out_of_range_data(self):
        for key, values in [
            ("dca-history", {"dataset": "https://example.org/data"}), ("dca-history", {"view": "unknown"}),
            ("dca-sources", {"link1": "javascript:alert(1)"}), ("dca-cost", {"month": "6"}),
            ("fi-reverse", {"assets": "NaN"}), ("fi-calculator", {"children": "1.2"}),
            ("fi-calculator", {"spending": "10000001"}), ("fi-calculator", {"title": ["not text"]}),
            ("fi-converter", {"url": "https://user:password@example.org"}),
            ("fi-calculator", {"rate": "10"}), ("fi-calculator", {"onclick": "alert(1)"}),
            ("fi-calculator", ["not a dictionary"]),
        ]:
            slug = "financial-independence" if key.startswith("fi-") else "dollar-cost-averaging"
            with self.subTest(key=key, values=values), self.assertRaises(ValidationError):
                clean_strategy_article(self.configured_marker(key, values), slug)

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
