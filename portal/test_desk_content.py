from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from .content import rich_html, write


@override_settings(STORAGES={**settings.STORAGES, "staticfiles": {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
}})
class DeskContentTest(TestCase):
    def test_rich_text_preserves_list_number_and_photo_alt(self):
        asset = uuid4()
        raw = (f'<ol start="03" onclick="ignore()"><li>编号</li></ol>'
               f'<img alt="成品配图" data-asset="{asset}" src="https://example.com/photo.png">')
        for render in (False, True):
            result = rich_html(raw, render=render)
            self.assertIn('<ol start="3">', result)
            self.assertIn('alt="成品配图"', result)
            self.assertIn(f'data-asset="{asset}"', result)
            self.assertEqual(f'src="/files/{asset}/"' in result, render)
            self.assertNotIn('onclick', result)
            self.assertNotIn('example.com', result)
        self.assertEqual(rich_html('<ol start="-1"><li>编号</li></ol>'), '<ol><li>编号</li></ol>')

    def test_admin_content_modules_keep_search_and_actions_in_their_module(self):
        self.client.force_login(get_user_model().objects.create_superuser("module-owner"))
        document = write(uuid4(), "documents", {"title": "模块测试文档"}, None, False, 0, "draft")
        skill = write(uuid4(), "skills", {"title": "模块测试技能"}, None, False, 0, "draft")
        list_url = "/admin/content/documents/"
        overview = self.client.get("/admin/")
        for kind in ("recipes", "skills", "bookmarks", "papers", "documents"):
            self.assertContains(overview, f'href="/admin/content/{kind}/"')
        self.assertEqual(Client().get(list_url).status_code, 302)
        self.assertEqual(self.client.get("/admin/content/finance/").status_code, 404)
        filters = "?q=%E6%A8%A1%E5%9D%97"
        self.assertRedirects(self.client.get("/admin/?kind=documents&" + filters[1:]), list_url + filters)
        for batch in ("", "&batch=1"):
            page = self.client.get(list_url + filters + batch)
            self.assertContains(page, document.title)
            self.assertContains(page, f'/admin/action/{document.pk}/delete/')
            self.assertNotContains(page, skill.title)
        all_content = self.client.get("/admin/?view=all")
        self.assertContains(all_content, document.title)
        self.assertContains(all_content, skill.title)

        new = self.client.get("/admin/new/documents/")
        self.assertContains(new, "新建文档")
        self.assertContains(new, f'href="{list_url}"')
        editor = self.client.get(f"/admin/edit/{document.pk}/")
        self.assertContains(editor, "编辑文档")
        delete_url = f"/admin/action/{document.pk}/delete/"
        self.assertEqual(self.client.get(delete_url).status_code, 405)
        self.assertRedirects(self.client.post(delete_url, {"base_version": document.version}), list_url)
        self.assertNotContains(self.client.get(list_url), document.title)
        self.assertContains(self.client.get("/admin/content/skills/"), skill.title)

    def test_sidebar_keeps_old_skill_route_and_adds_internal_modules(self):
        from .catalog import module_id

        public = Client()
        self.assertContains(public.get("/skills/"), "<h1>Skills管理</h1>", html=True)
        legacy = write(module_id("skills"), "navigation",
                       {"key": "skills", "title": "Skill", "enabled": True,
                        "position": 71, "external_url": ""}, None, False, 0, "settings")
        home = public.get("/")
        self.assertContains(home, "Skills管理")
        self.assertNotContains(home, ">Skill<")
        current = next(module for module in home.context["nav"] if module.key == "skills")
        self.assertEqual((current.position, current.url), (71, "/skills/"))
        legacy.refresh_from_db()
        self.assertEqual(legacy.draft["title"], "Skill")
        for kind, title in (("knowledge", "知识"), ("project-plans", "项目计划"), ("second-brain", "第二大脑")):
            with self.subTest(kind=kind):
                self.assertContains(home, f'href="/{kind}/"')
                detail = public.get(f"/{kind}/")
                self.assertContains(detail, f"<h1>{title}</h1>", html=True)
                self.assertContains(detail, f'href="/{kind}/" class="nav-entry" aria-current="page"')
                self.assertNotContains(detail, f'/admin/new/{kind}/')
                self.assertEqual(public.get(f"/admin/new/{kind}/").status_code, 302)

    def test_knowledge_has_its_own_home_card_and_respects_navigation_visibility(self):
        from .catalog import module_id

        home = self.client.get("/")
        self.assertContains(home, 'href="/knowledge/"', count=2)
        self.assertContains(home, 'theme-knowledge')
        self.assertContains(self.client.get("/knowledge/"), "暂无已发布的知识条目")
        self.assertContains(self.client.get("/knowledge/?q=概念"), "没有找到匹配的内容")
        write(module_id("knowledge"), "navigation",
              {"key": "knowledge", "title": "知识", "enabled": False,
               "position": 5, "external_url": ""}, None, False, 0, "settings")
        self.assertNotContains(self.client.get("/"), 'href="/knowledge/"')
        self.assertEqual(self.client.get("/knowledge/").status_code, 404)
        self.assertContains(self.client.get("/second-brain/"), "<h1>第二大脑</h1>", html=True)

    def test_new_sections_keep_drafts_private_and_publish_into_only_the_chosen_section(self):
        from .models import Record

        self.client.force_login(get_user_model().objects.create_superuser("section-owner"))
        public = Client()
        self.assertContains(self.client.get("/admin/content/skills/"), "<h1>Skills管理</h1>", html=True)
        for kind, other, title, action in (
                ("knowledge", "second-brain", "测试知识条目", "新建知识条目"),
                ("project-plans", "second-brain", "测试项目计划", "新建计划"),
                ("second-brain", "project-plans", "测试知识笔记", "新建笔记")):
            with self.subTest(kind=kind):
                self.assertContains(self.client.get(f"/{kind}/"), action)
                self.assertContains(self.client.get(f"/admin/new/{kind}/"), "草稿仅管理员可见")
                response = self.client.post(f"/admin/new/{kind}/", {
                    "base_version": 0, "title": title, "category": "验收", "body": "<p>验收正文</p>",
                })
                record = Record.objects.get(kind=kind, title=title)
                editor = f"/admin/edit/{record.pk}/"
                self.assertRedirects(response, editor)
                page = f"/{kind}/{record.pk}/"
                self.assertNotContains(public.get("/"), title)
                self.assertNotContains(public.get(f"/{kind}/"), title)
                self.assertEqual(public.get(page).status_code, 404)
                self.assertEqual(public.get(f"/admin/preview/{record.pk}/").status_code, 302)
                preview = self.client.get(f"/admin/preview/{record.pk}/")
                self.assertRedirects(self.client.post(f"/admin/action/{record.pk}/publish/", {
                    "base_version": record.version, "ticket": preview.context["ticket"],
                }), editor)
                self.assertContains(public.get(f"/{kind}/", {"q": title, "category": "验收"}), title)
                self.assertContains(public.get(page), "验收正文")
                self.assertNotContains(public.get(f"/{other}/"), title)
                self.assertEqual(public.get(f"/{other}/{record.pk}/").status_code, 404)
                record.refresh_from_db()
                self.assertRedirects(self.client.post(f"/admin/action/{record.pk}/unpublish/",
                                                      {"base_version": record.version}), editor)
                self.assertEqual(public.get(page).status_code, 404)
