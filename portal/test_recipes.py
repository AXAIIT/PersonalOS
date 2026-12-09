from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from PIL import Image

from .content import write
from .models import Asset, Operation, Record
from .recipe_data import recipe_for
from .recipe_import import parse_page
from .recipe_kitchen import MANUAL_SOURCE, PANTRY_CHOICES, display_line, manual_line, shopping_key, shopping_lines
from .recipe_text import EXAMPLE
from .sync import state, token, transfer_out


@override_settings(STORAGES={**settings.STORAGES, "staticfiles": {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
}})
class RecipeWorkflowTest(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(DATA_ROOT=root, MEDIA_ROOT=root / "files"))
        self.client.force_login(get_user_model().objects.create_superuser("cook", password="test-only"))
        self.visitor = Client()

    def draft(self):
        editable = self.client.post("/admin/new/recipes/", {
            "base_version": "0", "title": "番茄炒蛋", "servings": 2, "serving_unit": "人", "total": 15,
            "ingredient-TOTAL_FORMS": 4, "ingredient-INITIAL_FORMS": 0,
            "ingredient-0-name": "鸡蛋", "ingredient-0-amount": "1", "ingredient-0-unit": "个",
            "ingredient-1-name": "鸡蛋", "ingredient-1-amount": "2", "ingredient-1-unit": "个",
            "ingredient-2-name": "番茄", "ingredient-2-amount": "1/2", "ingredient-2-unit": "个",
            "ingredient-3-name": "小葱", "ingredient-3-raw": "少许", "ingredient-3-optional": "on",
            "step-TOTAL_FORMS": 2, "step-INITIAL_FORMS": 0,
            "step-0-text": "炒蛋", "step-0-seconds": 30, "step-0-ORDER": 2,
            "step-1-text": "切番茄", "step-1-ORDER": 1,
        })
        self.assertEqual(editable.status_code, 302, editable.context and editable.context["form"].errors)
        return Record.objects.get(kind="recipes", title="番茄炒蛋")

    def publish(self, record):
        preview = self.client.get(f"/admin/preview/{record.id}/")
        self.assertFalse(preview.context.get("publish_blocker"))
        self.client.post(f"/admin/action/{record.id}/publish/", {
            "base_version": record.version, "ticket": preview.context["ticket"],
        })
        record.refresh_from_db()
        self.assertIsNotNone(record.live)

    def test_empty_catalogue_disables_facets_and_labels_food_input(self):
        page = self.visitor.get("/recipes/")
        self.assertContains(page, 'name="category" disabled')
        self.assertContains(page, 'name="tag" disabled')
        self.assertContains(page, "我有这些食材")
        self.assertContains(page, "（用逗号或顿号分隔）")
        self.assertNotContains(page, 'name="max_time"')
        self.assertContains(page, "暂无已发布的菜谱")

    def test_editor_search_servings_and_legacy(self):
        legacy_data = {"title": "旧版菜谱", "ingredients": "盐 适量", "steps": "试味", "servings": "两小碗"}
        legacy = write(uuid4(), "recipes", legacy_data, legacy_data, False, 0, "publish")
        self.assertContains(self.visitor.get(f"/recipes/{legacy.id}/"), "盐 适量")
        self.assertContains(self.client.get(f"/admin/edit/{legacy.id}/"), "盐 适量")
        record = self.draft()
        self.assertEqual(self.visitor.get(f"/recipes/{record.id}/").status_code, 404)
        self.publish(record)
        result = self.visitor.get("/recipes/", {"q": "番茄", "have": "西红柿、鸡蛋"})
        self.assertContains(result, "食材齐全")
        self.assertNotContains(result, "旧版菜谱")
        detail = self.visitor.get(f"/recipes/{record.id}/?servings=4&mode=cook")
        ingredients = BeautifulSoup(detail.content, "html.parser").select(".recipe-ingredients li")
        self.assertIn("鸡蛋 4 个", [row.get_text(" ", strip=True) for row in ingredients])
        self.assertContains(detail, "data-timer=\"30\"")
        self.assertEqual([row["text"] for row in detail.context["steps"]], ["切番茄", "炒蛋"])
        self.assertEqual(recipe_for(record.live)["servings"], 2)

    def test_catalogue_fuzzy_title_ranking_and_metadata_filters(self):
        entries = [("芹菜炒牛肉", "肉菜", "牛肉、快炒"), ("青瓜炒牛肉", "肉菜", "牛肉、黄瓜"),
                   ("清炒生菜", "素菜", "青菜")]
        for title, category, tags in entries:
            data = {"title": title, "category": category, "tags": tags}
            write(uuid4(), "recipes", data, data, False, 0, "publish")
        for query, first in [("芹菜牛肉", "芹菜炒牛肉"), ("芹菜抄牛肉", "芹菜炒牛肉"),
                             ("牛肉，芹菜", "芹菜炒牛肉"), ("黄瓜炒牛肉", "青瓜炒牛肉")]:
            with self.subTest(query=query):
                page = self.visitor.get("/recipes/", {"q": query})
                self.assertEqual(page.context["items"][0]["title"], first)
                self.assertNotContains(page, "清炒生菜")
        page = self.visitor.get("/recipes/", {"category": "肉菜", "tag": "黄瓜", "max_time": 1})
        self.assertEqual([item["title"] for item in page.context["items"]], ["青瓜炒牛肉"])

    def test_catalogue_automatic_pagination_keeps_filtered_fallback(self):
        for number in range(25):
            data = {"title": f"家常菜 {number}", "category": "主菜"}
            write(uuid4(), "recipes", data, data, False, 0, "publish")
        page = self.visitor.get("/recipes/", {"category": "主菜"})
        html = BeautifulSoup(page.content, "html.parser")
        self.assertEqual(len(html.select(".recipe-grid > li")), 24)
        self.assertTrue(html.select_one("[data-feed-sentinel]").has_attr("hidden"))
        fallback = html.select_one("[data-feed-next]")
        self.assertFalse(fallback.has_attr("hidden"))
        self.assertEqual(fallback["rel"], ["next"])
        second = self.visitor.get(fallback["href"] + "&batch=1")
        html = BeautifulSoup(second.content, "html.parser")
        self.assertEqual(len(html.select(".recipe-grid > li")), 1)
        self.assertEqual(second.context["category"], "主菜")
        self.assertIsNone(html.select_one("[data-feed-next]"))

    def test_private_week_snapshot_and_repeatable_generation(self):
        record = self.draft()
        self.publish(record)
        today = timezone.localdate().isoformat()
        reply = self.client.post("/recipes/plan/", {
            "action": "add", "recipe": record.id, "date": today, "meal": "dinner", "target": 4,
        })
        self.assertEqual(reply.status_code, 302)
        entry = Record.objects.get(kind="recipe_plan")
        write(record.pk, record.kind, record.draft, None, True, record.version, "delete")
        self.assertContains(self.client.get(f"/recipes/plan/?week={today}"), "来源暂不可打开")
        self.assertEqual(self.visitor.get(f"/recipes/plan/?week={today}").status_code, 302)
        source = {"start": today, "end": today}
        uri = "/recipes/shopping/"
        preview = self.client.get(uri, source).context["preview"]
        self.assertIn("鸡蛋 6 个", [row["label"] for row in preview["rows"]])
        reply = self.client.post(uri, {"action": "confirm", "ticket": preview["ticket"]})
        item = Record.objects.get(kind="recipe_list")
        self.assertEqual(reply.status_code, 302)
        self.assertEqual(self.visitor.get(reply.url).status_code, 302)
        egg = next(row for row in item.draft["lines"] if row["name"] == "鸡蛋")
        self.client.post(uri, {"action": "status", "list": item.id, "row": egg["id"],
                               "base_version": item.version, "status": "bought"})
        stale = self.client.post(uri, {"action": "confirm", "ticket": preview["ticket"]})
        self.assertContains(stale, "清单已变化")
        self.client.post(uri, {"action": "confirm", "ticket": stale.context["preview"]["ticket"]})
        item.refresh_from_db()
        self.assertEqual(item.version, 2)
        self.assertEqual(next(row for row in item.draft["lines"] if row["id"] == egg["id"])["status"], "bought")
        self.assertIsNone(entry.live)

    def test_menu_entry_publication_and_numbered_meals(self):
        record = self.draft()
        data = record.draft
        data["recipe"]["steps"] = []
        record = write(record.pk, record.kind, data, None, False, record.version, "draft")
        self.assertContains(self.client.get(f"/admin/preview/{record.id}/"), "至少填写一条食材和一个步骤")
        data["menu_only"] = True
        record = write(record.pk, record.kind, data, None, False, record.version, "draft")
        self.publish(record)
        page = self.visitor.get(f"/recipes/{record.id}/")
        self.assertContains(page, "制作步骤待补充")
        self.assertNotContains(page, "开始做饭")
        self.assertContains(self.visitor.get("/recipes/", {"have": "番茄、鸡蛋"}), "食材待核对")

        uri = "/recipes/plan/?mode=meals"
        self.assertEqual(self.visitor.get(uri).status_code, 302)
        for _ in range(2):
            self.assertEqual(self.client.post(uri, {"mode": "meals", "action": "slot-add"}).status_code, 302)
        first, second = Record.objects.filter(kind="recipe_meal").order_by("draft__number")
        self.assertContains(self.client.get(uri), "第 1 餐")
        self.assertContains(self.client.get(uri), "第 2 餐")
        self.assertEqual(self.client.post(uri, {"mode": "meals", "action": "add", "recipe": record.id,
                                              "slot": first.id, "target": 4}).status_code, 302)
        entry = Record.objects.get(kind="recipe_plan")
        self.assertNotIn("date", entry.draft)
        self.assertFalse(entry.live)
        preview = self.client.get("/recipes/shopping/", {"slot": first.id})
        self.assertContains(preview, "食材可能尚未录全")
        self.assertContains(preview, "鸡蛋 6 个")
        self.assertNotContains(self.client.get("/recipes/plan/"), "番茄炒蛋</a>")
        self.assertEqual(self.client.post(uri, {"mode": "meals", "action": "edit", "id": entry.pk,
                                              "base_version": entry.version, "slot": second.id,
                                              "target": 4}).status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.draft["slot"], str(second.id))
        self.assertContains(self.client.post(uri, {"mode": "meals", "action": "slot-delete", "slot": second.id,
                                                 "base_version": second.version}), "请先移除这一餐里的菜品")

    def test_old_peer_defers_numbered_meal_and_manual_list_operations(self):
        slot = write(uuid4(), "recipe_meal", {"title": "第 1 餐", "number": 1}, None, False, 0, "draft")
        manual = write(shopping_key(MANUAL_SOURCE), "recipe_list", {
            "title": "自选采购清单", "source": MANUAL_SOURCE, "lines": [manual_line("盐")],
        }, None, False, 0, "draft")
        peer = Mock()
        transfer_out(peer, {"fields": {}, "release": settings.RELEASE,
                            "private_recipe_kinds": ["recipe_plan", "recipe_list"]})
        self.assertEqual(Operation.objects.get(record=slot).state, "waiting")
        self.assertEqual(Operation.objects.get(record=manual).state, "waiting")
        peer.request.assert_not_called()

    def test_active_meal_numbers_close_gaps_and_dont_reuse_ids(self):
        uri = "/recipes/plan/?mode=meals"
        slots = [write(uuid4(), "recipe_meal", {"title": f"第 {number} 餐", "number": number},
                       None, False, 0, "draft") for number in (13, 14, 15)]
        page = self.client.get(uri)
        self.assertEqual([slot["title"] for slot in page.context["slots"]], ["第 1 餐", "第 2 餐", "第 3 餐"])

        def remove(slot):
            reply = self.client.post(uri, {"action": "slot-delete", "mode": "meals", "slot": slot.pk,
                                           "base_version": slot.version})
            self.assertEqual(reply.status_code, 302)

        first, middle, last = slots
        remove(middle)
        record = self.draft()
        self.publish(record)
        self.client.post(uri, {"mode": "meals", "action": "add", "recipe": record.pk, "slot": last.pk})
        shopping = self.client.get("/recipes/shopping/", {"slot": last.pk})
        self.assertEqual(shopping.context["preview"]["title"], "第 2 餐 · 采购清单")
        reply = self.client.post(uri, {"mode": "meals", "action": "slot-add"}, follow=True)
        newest = reply.context["active_slot"]
        self.assertEqual(newest["title"], "第 3 餐")
        self.assertNotIn(newest["id"], [slot.pk for slot in slots])
        remove(Record.objects.get(pk=newest["id"]))
        remove(first)
        entry = Record.objects.get(kind="recipe_plan", draft__slot=str(last.pk))
        self.client.post(uri, {"mode": "meals", "action": "delete", "id": entry.pk, "base_version": entry.version})
        remove(last)
        reply = self.client.post(uri, {"mode": "meals", "action": "slot-add"}, follow=True)
        self.assertEqual(reply.context["active_slot"]["title"], "第 1 餐")
        self.assertEqual(Record.objects.filter(kind="recipe_meal", deleted=True).count(), 4)

    def test_calendar_shows_day_agenda_and_cross_month_shopping(self):
        record = self.draft()
        self.publish(record)
        plan_url = "/recipes/plan/"
        shopping_url = "/recipes/shopping/"
        for date_string, meal in [("2028-02-29", "lunch"), ("2028-03-01", "dinner")]:
            page = self.client.get(plan_url, {"week": date_string})
            picker = BeautifulSoup(page.content, "html.parser").select_one("#plan-pick")
            selected_date = picker.select_one('input[type="hidden"][name="date"]')["value"]
            self.assertEqual(selected_date, date_string)
            self.assertEqual(picker.select_one("time")["datetime"], date_string)
            self.assertIsNone(picker.select_one('input[type="date"]'))
            response = self.client.post(plan_url, {"action": "add-many", "recipes": record.pk,
                                                   "date": selected_date, "meal": meal})
            self.assertEqual(response.status_code, 302)
        page = self.client.get(plan_url, {"week": "2028-02-29"})
        calendar = page.context["calendar"]
        self.assertEqual(calendar["month"], date(2028, 2, 1))
        self.assertEqual(calendar["navigation"][1]["date"], date(2028, 3, 1))
        tiles = {tile["date"]: tile for tile in calendar["days"]}
        self.assertEqual(tiles[date(2028, 2, 29)]["titles"], ["番茄炒蛋"])
        self.assertFalse(tiles[date(2028, 3, 1)]["current"])
        self.assertEqual([group["label"] for group in page.context["agenda"] if group["entries"]], ["午餐"])

        page = self.client.get(shopping_url, {"month": "2028-03-01", "start": "2028-02-29", "end": ""})
        self.assertIsNone(page.context["preview"])
        page = self.client.get(shopping_url, {"start": "2028-02-29", "end": "2028-03-01"})
        source = {"start": "2028-02-29", "end": "2028-03-01"}
        self.assertEqual(page.context["preview"]["source"], source)
        self.assertIn("鸡蛋 6 个", [row["label"] for row in page.context["preview"]["rows"]])
        saved = self.client.post(shopping_url, {"action": "confirm", "ticket": page.context["preview"]["ticket"]},
                                 follow=True)
        self.assertEqual(saved.context["active_list"].draft["source"], source)
        self.assertContains(saved, 'id="shopping-list"')
        self.assertContains(self.client.get(shopping_url, {"start": "2028-02-29", "end": "2028-04-01"}), "最多 31 天")
        last = self.client.get(plan_url, {"week": "2100-12-31"})
        self.assertIsNone(last.context["calendar"]["navigation"][1]["date"])
        self.assertEqual(last.context["picked"], date(2100, 12, 31))

    def test_plan_defaults_to_today_and_shopping_shows_saved_lists(self):
        today = timezone.localdate().isoformat()
        page = self.client.get("/recipes/plan/")
        self.assertEqual(page.context["picked"].isoformat(), today)
        self.assertContains(page, f'start={today}&amp;end={today}#shopping-preview')
        page = self.client.get("/recipes/shopping/")
        self.assertContains(page, "已保存的清单")
        self.assertNotContains(page, "按日期采购")
        self.assertNotContains(page, 'type="date"')
        shopping = BeautifulSoup(page.content, "html.parser")
        calendar = shopping.select_one("#shopping-range")
        self.assertIsNotNone(calendar.select_one(f'button[data-calendar-date="{today}"][aria-pressed="true"]'))
        self.assertEqual(calendar.select_one('button[type="submit"]').get_text(strip=True), "预览日期范围")
        self.assertNotContains(page, "按菜谱采购")
        self.assertEqual(page.context["start"].isoformat(), today)
        self.assertEqual(page.context["end"].isoformat(), today)
        pantry = BeautifulSoup(self.visitor.get("/recipes/").content, "html.parser").select(".recipe-pantry li")
        self.assertEqual([item.strong.get_text() for item in pantry], ["小葱", "蒜", "姜", "蚝油", "盐", "白糖", "花生油"])
        self.assertTrue(all(item.span.get_text() == "佐料" for item in pantry))

    def test_editor_image_and_local_text_import(self):
        path = "/admin/recipes/import-text/"
        reply = self.client.post(path, {"text": EXAMPLE})
        self.assertEqual(reply.status_code, 200)
        fields = reply.json()["fields"]
        self.assertEqual(fields["servings"], 2)
        self.assertEqual(fields["ingredients"][0]["amount"], "2")
        self.assertEqual(fields["steps"][0]["text"], "打散鸡蛋，番茄切块。")
        self.assertFalse(Record.objects.filter(kind="recipes").exists())
        error = self.client.post(path, {"text": "菜名：示例\n食材：\n鸡蛋 | 2"})
        self.assertEqual(error.status_code, 400)
        self.assertIn("第 3 行", error.json()["error"])
        self.assertEqual(self.visitor.post(path, {"text": EXAMPLE}, HTTP_ACCEPT="application/json").status_code, 401)
        editor = BeautifulSoup(self.client.get("/admin/new/recipes/").content, "html.parser")
        placeholder = editor.select_one("[data-text-import-input]")
        self.assertEqual(placeholder.get_text().strip(), "")
        self.assertTrue(placeholder["placeholder"].startswith("菜名："))
        self.assertIsNotNone(editor.select_one('[data-image-upload="body"]'))

        image_bytes = BytesIO()
        Image.new("RGB", (4, 4), "red").save(image_bytes, "PNG")
        upload = "/admin/recipes/images/"
        saved = self.client.post(upload, {"image": SimpleUploadedFile("photo.png", image_bytes.getvalue())})
        self.assertEqual(saved.status_code, 201)
        self.assertEqual(Asset.objects.get(pk=saved.json()["id"]).mime, "image/png")
        self.assertEqual(self.visitor.get(saved.json()["url"]).status_code, 404)
        broken = self.client.post(upload, {"image": SimpleUploadedFile("fake.png", b"fake")})
        self.assertEqual(broken.status_code, 400)
        self.assertEqual(Asset.objects.count(), 1)

    def test_multiple_recipe_categories_find_same_recipe(self):
        record = self.draft()
        data = {**record.draft, "category": "素菜、快手菜", "tags": "番茄、鸡蛋"}
        write(record.pk, "recipes", data, data, False, record.version, "publish")
        for category in ("素菜", "快手菜"):
            page = self.visitor.get("/recipes/", {"category": category})
            self.assertEqual([item["id"] for item in page.context["items"]], [record.pk])
            self.assertCountEqual(page.context["items"][0]["category_list"], ["素菜", "快手菜"])
        self.assertContains(self.client.get("/admin/new/recipes/"), 'value="快手菜"')

    def test_shopping_preview_does_not_save_and_saved_list_can_be_deleted(self):
        recipe = self.draft()
        self.publish(recipe)
        url = "/recipes/shopping/"
        page = self.client.get(url, {"recipe": recipe.pk})
        self.assertFalse(Record.objects.filter(kind="recipe_list").exists())
        self.client.post(url, {"action": "confirm", "ticket": page.context["preview"]["ticket"]})
        saved = Record.objects.get(kind="recipe_list")
        self.assertContains(self.client.get(url), "删除清单")
        request = {"action": "delete-list", "list": saved.pk, "base_version": saved.version}
        self.assertContains(self.client.post(url, {**request, "base_version": 0}), "内容已有新版本")
        self.assertRedirects(self.client.post(url, request), url)
        saved.refresh_from_db()
        self.assertTrue(saved.deleted)
        self.assertNotContains(self.client.get(url), str(saved.pk))
        self.assertFalse(Record.objects.get(pk=recipe.pk).deleted)

    @override_settings(PROFILE="local")
    def test_pantry_cards_and_bulk_meal_plan(self):
        recipe = self.draft()
        self.publish(recipe)
        salt = next(key for key, name in PANTRY_CHOICES.items() if name == "盐")
        plan_url = "/recipes/plan/"
        shopping_url = "/recipes/shopping/"
        pantry = BeautifulSoup(self.client.get("/recipes/").content, "html.parser")
        plan_link = pantry.select_one('[aria-label="盐加入餐单"]')["href"]
        purchase_link = pantry.select_one('[aria-label="盐加入采购"]')["href"]
        plan = self.client.get(plan_link)
        self.assertContains(plan, f'value="{salt}" checked')
        cards = BeautifulSoup(plan.content, "html.parser")
        self.assertIsNone(cards.select_one(".recipe-pick-seasoning .recipe-plan-thumb"))
        self.assertIsNotNone(cards.select_one(".recipe-pick-choice:not(.recipe-pick-seasoning) .recipe-plan-thumb"))
        self.assertContains(self.client.get(purchase_link), "自选采购清单")
        guest = self.visitor.get(purchase_link, REMOTE_ADDR="192.0.2.1")
        self.assertEqual(guest.status_code, 302)

        values = {"action": "add-many", "date": "2028-02-29", "meal": "lunch"}
        failed = self.client.post(plan_url, {**values, "recipes": [recipe.pk, uuid4()]})
        self.assertContains(failed, "来源菜谱已经删除或尚未同步")
        self.assertFalse(Record.objects.filter(kind="recipe_plan").exists())
        added = self.client.post(plan_url, {**values, "recipes": [recipe.pk, salt, salt]}, follow=True)
        self.assertEqual([item["title"] for item in added.context["entries"]], ["番茄炒蛋", "盐"])
        self.assertNotContains(added, "已加入 2 项")
        meal = self.client.post(plan_url, {"action": "slot-add", "mode": "meals"}, follow=True)
        slot = meal.context["active_slot"]["id"]
        added = self.client.post(plan_url, {"action": "add-many", "mode": "meals", "slot": slot,
                                              "recipes": [recipe.pk, salt]}, follow=True)
        self.assertTrue(all("date" not in item for item in added.context["entries"]))
        preview = self.client.get(shopping_url, {"slot": slot}).context["preview"]
        self.assertIn("盐", [row["name"] for row in preview["seasonings"]])
        self.assertNotIn("盐", [row["name"] for row in preview["rows"]])

        post = {"action": "add-seasoning", "seasoning": salt}
        for _ in range(2):
            saved = self.client.post(shopping_url, post, follow=True)
            self.assertContains(saved, "自选采购清单")
            self.assertEqual([row["name"] for row in saved.context["lines"]], ["盐"])
        manual = Record.objects.get(kind="recipe_list", pk=shopping_key(MANUAL_SOURCE))
        self.assertEqual(manual.version, 1)
        self.assertTrue(manual.draft["lines"][0]["manual"])
        self.client.post(shopping_url, {"action": "confirm", "ticket": preview["ticket"]})
        added = self.client.post(shopping_url, {**post, "list": shopping_key({"slot": str(slot)})}, follow=True)
        self.assertTrue(any(row["name"] == "盐" and row["manual"] for row in added.context["lines"]))
        self.assertNotContains(added, 'type="date"')

    @override_settings(PROFILE="local")
    def test_archive_meal_batch_keeps_history_and_starts_numbering_again(self):
        browser = Client(HTTP_HOST="localhost")
        browser.force_login(get_user_model().objects.get(username="cook"))
        plan = "/recipes/plan/?mode=meals"
        history = "/recipes/plan/?mode=history"
        shopping = "/recipes/shopping/"
        recipe = self.draft()
        self.publish(recipe)
        for _ in range(2):
            current = browser.post(plan, {"action": "slot-add", "mode": "meals"}, follow=True)
            self.assertNotContains(current, "餐次已保存。")
        first, second = current.context["slots"]
        browser.post(plan, {"action": "add", "recipe": recipe.pk, "slot": first["id"]})
        entry = Record.objects.get(kind="recipe_plan")
        preview = browser.get(shopping, {"slot": first["id"]}).context["preview"]
        browser.post(shopping, {"action": "confirm", "ticket": preview["ticket"]})
        token = current.context["batch_version"]
        closed = browser.post(plan, {"action": "archive", "batch_version": token}, follow=True)
        self.assertFalse(closed.context["slots"])
        self.assertFalse(closed.context["entries"])
        past = browser.get(history)
        batch = past.context["archive"]
        self.assertEqual(batch["count"], 2)
        self.assertEqual([item["id"] for item in past.context["slots"]], [first["id"], second["id"]])
        self.assertContains(past, recipe.title)
        self.assertNotContains(past, 'id="plan-pick"')
        self.assertNotContains(past, "使用最新配方")
        archived_list = shopping_key({"slot": str(first["id"])})
        self.assertEqual(past.context["archived_list"], archived_list)
        self.assertContains(past, f'href="{shopping}?list={archived_list}#shopping-list"')
        current_list = write(shopping_key(MANUAL_SOURCE), "recipe_list", {
            "title": "自选采购清单", "source": MANUAL_SOURCE, "lines": [manual_line("姜")],
        }, None, False, 0, "draft")
        current_shopping = browser.get(shopping)
        self.assertEqual([item["id"] for item in current_shopping.context["records"]], [current_list.pk])
        self.assertNotContains(current_shopping, str(archived_list))
        archived_shopping = browser.get(shopping, {"list": archived_list})
        self.assertEqual(archived_shopping.context["active_list"].pk, archived_list)
        self.assertTrue(archived_shopping.context["lines"])
        self.assertNotContains(archived_shopping, "已保存的清单")
        past_shopping = browser.get(shopping, {"slot": first["id"]})
        self.assertEqual(past_shopping.context["preview"]["source"], preview["source"])
        self.assertContains(past_shopping, "返回排餐历史")
        deleted = browser.post(plan, {"action": "delete", "id": entry.pk, "base_version": entry.version})
        self.assertContains(deleted, "已归档的餐单可以查看")
        self.assertEqual(Record.objects.get(pk=entry.pk).version, entry.version)
        browser.post(plan, {"action": "add", "recipe": recipe.pk, "slot": first["id"]})
        self.assertEqual(Record.objects.filter(kind="recipe_plan").count(), 1)

        new = browser.post(plan, {"action": "slot-add", "mode": "meals"}, follow=True)
        self.assertEqual([slot["title"] for slot in new.context["slots"]], ["第 1 餐"])
        self.assertNotEqual(new.context["active_slot"]["id"], first["id"])
        stale = browser.post(plan, {"action": "archive", "batch_version": token})
        self.assertContains(stale, "当前排餐已变化")
        new = browser.get(plan)
        self.assertEqual(len(new.context["slots"]), 1)
        self.assertEqual(browser.get(history).context["archive"]["id"], batch["id"])

    @override_settings(PROFILE="local")
    def test_shopping_bulk_statuses_are_atomic(self):
        url = "/recipes/shopping/"
        first, second = manual_line("鸡蛋"), manual_line("花生油")
        saved = write(shopping_key(MANUAL_SOURCE), "recipe_list", {
            "title": "自选采购清单", "source": MANUAL_SOURCE, "lines": [first, second],
        }, None, False, 0, "draft")
        page = self.client.get(url, {"list": saved.pk})
        self.assertContains(page, "更新状态", count=1)
        self.assertNotContains(page, "根据来源更新")
        self.assertNotContains(page, "复制待买项")
        self.assertContains(page, "2 项待买")
        values = {"action": "statuses", "list": saved.pk, "base_version": saved.version}
        payload = {f"status-{first['id']}": "bought", f"status-{second['id']}": "home"}
        bad = self.client.post(url, {**values, **payload, f"status-{second['id']}": "invalid"},
                                HTTP_ACCEPT="application/json")
        self.assertEqual(bad.status_code, 400)
        saved.refresh_from_db()
        self.assertEqual([row["status"] for row in saved.draft["lines"]], ["pending", "pending"])
        page = self.client.post(url, {**values, **payload}, follow=True)
        self.assertContains(page, "0 项待买")
        saved.refresh_from_db()
        self.assertEqual(saved.version, 2)
        self.assertEqual([row["status"] for row in saved.draft["lines"]], ["bought", "home"])
        stale = self.client.post(url, {**values, "selections": f'{{"{first["id"]}":"pending"}}'},
                                  HTTP_ACCEPT="application/json")
        self.assertEqual(stale.status_code, 409)
        saved_page = self.client.post(url, {**values, "base_version": 2, "selections": f'{{"{first["id"]}":"pending"}}'},
                                       HTTP_ACCEPT="application/json")
        self.assertEqual(saved_page.json(), {"version": 3, "statuses": {first["id"]: "pending", second["id"]: "home"}})

    def test_meal_purchase_omits_calendar_and_automatic_seasoning(self):
        plan_url = "/recipes/plan/?mode=meals"
        shopping_url = "/recipes/shopping/"
        recipe = self.draft()
        data = recipe.draft
        ingredient = data["recipe"]["ingredients"][0]
        for name, raw, group in [("水", "", "主料"), ("耗油", "", ""), ("", "盐少许", ""),
                                 ("米酒", "", "佐料")]:
            data["recipe"]["ingredients"].append({**ingredient, "id":str(uuid4()), "name":name, "raw":raw,
                                                     "group":group, "amount":"", "unit":""})
        recipe = write(recipe.pk, recipe.kind, data, None, False, recipe.version, "draft")
        self.publish(recipe)
        self.client.post(plan_url, {"mode": "meals", "action": "slot-add"})
        slot = Record.objects.get(kind="recipe_meal")
        source = {"slot": str(slot.pk)}
        self.client.post(plan_url, {"mode": "meals", "action": "add", "recipe": recipe.pk, **source})
        old_rows = [{**manual_line("花生油"), "manual":False}, manual_line("盐")]
        saved = write(shopping_key(source), "recipe_list", {"title": "第 1 餐 · 采购清单", "source": source,
                      "lines": old_rows, "include_optional": True}, None, False, 0, "draft")
        old = self.client.get(shopping_url, {"list": saved.pk})
        self.assertNotContains(old, 'type="date"')
        self.assertEqual([row["name"] for row in old.context["lines"]], ["盐"])
        preview_page = self.client.get(shopping_url, source)
        self.assertNotContains(preview_page, 'type="date"')
        self.assertNotContains(preview_page, "按日期采购")
        self.assertNotContains(preview_page, 'id="shopping-range"')
        preview = preview_page.context["preview"]
        self.assertEqual(preview["source"], source)
        self.assertEqual({row["name"] for row in preview["rows"]}, {"鸡蛋", "番茄"})
        self.assertFalse(preview["removed"])
        response = self.client.post(shopping_url, {"action": "confirm", "ticket": preview["ticket"],
                                                  "optional": "on"}, follow=True)
        self.assertNotContains(response, 'type="date"')
        saved.refresh_from_db()
        self.assertEqual(saved.draft["source"], source)
        self.assertEqual({row["name"] for row in saved.draft["lines"]}, {"鸡蛋", "番茄", "盐"})

        preview = self.client.get(shopping_url, source).context["preview"]
        self.assertFalse(preview["include_seasonings"])
        self.assertEqual({row["name"] for row in preview["seasonings"]}, {"小葱", "耗油", "盐少许", "米酒"})
        response = self.client.post(shopping_url, {"action": "confirm", "ticket": preview["ticket"],
                                                  "seasonings": "on"}, follow=True)
        self.assertNotContains(response, 'type="date"')
        saved.refresh_from_db()
        self.assertTrue(saved.draft["include_seasonings"])
        self.assertEqual({row["name"] for row in response.context["lines"]},
                         {"鸡蛋", "番茄", "盐", "小葱", "耗油", "盐少许", "米酒"})
        refresh = self.client.get(shopping_url, {"list": saved.pk, "refresh": "1"})
        self.assertTrue(refresh.context["preview"]["include_seasonings"])
        self.assertContains(refresh, 'name="seasonings" checked')
        self.client.post(shopping_url, {"action": "confirm", "ticket": refresh.context["preview"]["ticket"]})
        saved.refresh_from_db()
        self.assertFalse(saved.draft.get("include_seasonings"))
        self.assertEqual({row["name"] for row in saved.draft["lines"]}, {"鸡蛋", "番茄", "盐"})

    def test_legacy_meal_order_at_limit_keeps_existing_id(self):
        old = write(uuid4(), "recipe_meal", {"title": "第 9999 餐", "number": 9999}, None, False, 0, "draft")
        page = self.client.post("/recipes/plan/?mode=meals", {"mode": "meals", "action": "slot-add"}, follow=True)
        self.assertEqual([(slot["id"], slot["title"]) for slot in page.context["slots"]],
                         [(old.pk, "第 1 餐"), (page.context["active_slot"]["id"], "第 2 餐")])

    @override_settings(PROFILE="local")
    def test_logged_in_front_workbench_saves_plans_and_lists(self):
        recipe = self.draft()
        self.publish(recipe)
        hidden_recipe = write(uuid4(), "recipes", {**recipe.draft, "title": "仅后台菜谱"}, None, False, 0, "draft")
        browser = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1")
        plan_url, shopping_url = "/recipes/plan/", "/recipes/shopping/"
        self.assertContains(browser.get("/recipes/"), f'href="{plan_url}"')
        self.assertContains(browser.get(f"/recipes/{recipe.pk}/"), f'{plan_url}?recipe={recipe.pk}')
        browser.force_login(get_user_model().objects.get(username="cook"))
        page = browser.get(plan_url)
        self.assertContains(page, 'id="main-content"')
        self.assertNotContains(page, hidden_recipe.title)
        self.assertIn("no-store", page["Cache-Control"])
        token = browser.cookies[settings.CSRF_COOKIE_NAME].value

        date_string = "2026-12-08"
        entry = {"action": "add", "date": date_string, "meal": "dinner", "recipe": recipe.pk}
        self.assertEqual(browser.post(plan_url, entry).status_code, 403)
        self.assertEqual(browser.post(plan_url, {**entry, "csrfmiddlewaretoken": token},
                                      HTTP_ORIGIN="https://outside.example").status_code, 403)
        self.assertContains(browser.post(plan_url, {**entry, "csrfmiddlewaretoken": token, "recipe": hidden_recipe.pk}),
                            "来源菜谱已经删除或尚未同步")
        self.assertEqual(browser.post(plan_url, {**entry, "csrfmiddlewaretoken": token}).url,
                         plan_url + "?week=" + date_string)
        self.assertContains(self.client.get("/recipes/plan/", {"week": date_string}), "番茄炒蛋")

        self.assertIsNone(browser.get(shopping_url, {"recipe": hidden_recipe.pk}).context["preview"])
        self.publish(hidden_recipe)
        retiring = browser.get(shopping_url, {"recipe": hidden_recipe.pk}).context["preview"]
        write(hidden_recipe.pk, hidden_recipe.kind, hidden_recipe.draft, None, False, hidden_recipe.version, "unpublish")
        rejected = browser.post(shopping_url, {"action": "confirm", "ticket": retiring["ticket"],
                                               "csrfmiddlewaretoken": token})
        self.assertContains(rejected, "来源菜谱已删除或尚未同步")
        preview = browser.get(shopping_url, {"start": date_string, "end": date_string}).context["preview"]
        result = browser.post(shopping_url, {"action": "confirm", "ticket": preview["ticket"],
                                            "csrfmiddlewaretoken": token})
        self.assertEqual(result.status_code, 302)
        self.assertTrue(result.url.startswith(shopping_url + "?list="))
        self.assertContains(self.client.get("/recipes/shopping/"), "2026-12-08 至 2026-12-08")

    def test_desk_recipe_navigation_retains_creation_without_meal_tools(self):
        listing = self.client.get("/admin/", {"kind": "recipes"})
        self.assertContains(listing, 'href="/admin/new/recipes/"')
        self.assertContains(listing, "新建菜谱")
        for path in ("/admin/recipes/plan/", "/admin/recipes/shopping/"):
            self.assertNotContains(listing, path)
            self.assertEqual(self.client.get(path).status_code, 404)
            self.assertEqual(self.client.post(path, {"action": "slot-add"}).status_code, 404)
        self.assertContains(self.client.get("/admin/new/recipes/"), "<h1>新建菜谱</h1>", html=True)
        recipe = self.draft()
        preview = self.client.get(f"/admin/preview/{recipe.id}/?page=1")
        self.assertNotContains(preview, "加入餐单")
        self.assertNotContains(preview, "生成采购清单")

    def test_recipe_creation_is_visible_from_catalogue_and_content_management(self):
        recipe_editor = "/admin/new/recipes/"
        selector = f'.page-heading a[href="{recipe_editor}"]'
        page = BeautifulSoup(self.visitor.get("/recipes/").content, "html.parser")
        self.assertEqual(page.select_one(selector).get_text(strip=True), "新建菜谱")
        login = self.visitor.get(recipe_editor)
        self.assertRedirects(login, "/admin/login/?next=/admin/new/recipes/")
        login = self.visitor.post(login.url, {"username": "cook", "password": "test-only", "next": recipe_editor})
        self.assertRedirects(login, recipe_editor)
        self.draft()
        page = BeautifulSoup(self.client.get("/admin/").content, "html.parser")
        self.assertEqual(page.select_one(selector).get_text(strip=True), "新建菜谱")

    def test_front_workspace_blocks_guest_writes_even_with_valid_csrf_on_loopback(self):
        browser = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1")
        browser.get("/admin/login/")
        csrf = browser.cookies[settings.CSRF_COOKIE_NAME].value
        plan = "/recipes/plan/?mode=meals"
        shopping = "/recipes/shopping/"
        for profile in ("local", "test", "peer-local", "peer-test"):
            with self.subTest(profile=profile), override_settings(PROFILE=profile):
                for url in (plan, shopping):
                    denied = browser.get(url)
                    self.assertEqual(denied.status_code, 302)
                    self.assertEqual(parse_qs(urlsplit(denied.url).query)["next"], [url])
                post = browser.post(plan, {"action": "slot-add", "mode": "meals", "csrfmiddlewaretoken": csrf})
                self.assertEqual(post.status_code, 302)
                post = browser.post(shopping, {"action": "statuses", "csrfmiddlewaretoken": csrf},
                                    HTTP_ACCEPT="application/json")
                self.assertEqual(post.status_code, 401)
                self.assertIn("/admin/login/", post.json()["login_url"])
        self.assertFalse(Record.objects.filter(kind__in=["recipe_meal", "recipe_plan", "recipe_list"]).exists())

    def test_import_parsers_and_endpoint_keep_source_unpublished(self):
        candidates = parse_page(b'''<script type="application/ld+json">
          {"@graph":[{"@type":"Recipe","name":"Egg","recipeYield":"2 servings","totalTime":"PT15M",
          "recipeIngredient":["3 eggs"],"recipeInstructions":[{"@type":"HowToSection",
          "itemListElement":[{"@type":"HowToStep","text":"Cook"}]}]}]}
          </script>''')
        self.assertEqual(candidates[0]["steps"], [{"text": "Cook"}])
        self.assertEqual((candidates[0]["servings"], candidates[0]["total"]), (2, 15))
        self.assertEqual(parse_page(b'''<div itemscope itemtype="https://schema.org/Recipe">
            <h1 itemprop="name">Soup</h1><p itemprop="recipeIngredient">Salt</p></div>''')[0]["title"], "Soup")
        with patch("portal.recipe_views.import_url", return_value=(candidates, "https://example.org/egg")):
            url = "/admin/recipes/import/"
            self.assertEqual(self.visitor.post(url, {"url": "https://example.org/egg"}).status_code, 302)
            self.assertEqual(self.client.post(url, {"url": "https://example.org/egg"}).json()["recipes"], candidates)
            self.assertFalse(Record.objects.exists())

    def test_exact_weight_merge_and_volume_separation(self):
        rows = [{"id": str(uuid4()), "name": "面粉", "amount": amount, "unit": unit, "raw": "", "optional": False}
                for amount, unit in (("500", "克"), ("1", "千克"), ("1/2", "汤匙"))]
        results = shopping_lines([("meal", {"title": "饼", "servings": 1, "ingredients": rows}, 1)])
        self.assertEqual([display_line(row)["label"] for row in results], ["面粉 1.5 千克", "面粉 0.5 汤匙"])

    def test_old_peer_defers_new_fields(self):
        record = self.draft()
        peer = Mock()
        transfer_out(peer, {"fields": {"recipes": ["title", "ingredients"]}, "release": settings.RELEASE})
        self.assertEqual(Operation.objects.get(record=record).state, "waiting")
        peer.request.assert_not_called()

    @override_settings(PROFILE="peer-test", RECIPE_SYNC_WRITES=True)
    def test_peer_validates_private_snapshot_and_receipt(self):
        record = self.draft()
        recipe = recipe_for(record.draft)
        request = {"epoch": str(state().epoch), "op": str(uuid4()), "base": 0, "action": "draft",
                   "release": settings.RELEASE, "data": {"id": str(uuid4()), "kind": "recipe_plan",
                   "draft": {"title": "鸡蛋", "date": date(2026, 12, 7).isoformat(), "meal": "dinner",
                             "target": 4, "recipe": {"recipe_id": str(record.pk), "title": "鸡蛋",
                             "ingredients": recipe["ingredients"], "servings": 2, "serving_unit": "人"}},
                   "live": None, "deleted": False}}
        headers = {"Authorization": "Bearer " + token()}
        first = self.visitor.post("/sync/v1/push/", request, content_type="application/json", headers=headers)
        self.assertEqual(first.json(), {"version": 1})
        self.assertEqual(self.visitor.post("/sync/v1/push/", request, content_type="application/json",
                                           headers=headers).json(), {"version": 1})
        request["op"], request["data"]["id"], request["data"]["live"] = str(uuid4()), str(uuid4()), request["data"]["draft"]
        self.assertEqual(self.visitor.post("/sync/v1/push/", request, content_type="application/json",
                                           headers=headers).status_code, 400)
