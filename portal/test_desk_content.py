from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from .content import write


@override_settings(STORAGES={**settings.STORAGES, "staticfiles": {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
}})
class DeskContentTest(TestCase):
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
