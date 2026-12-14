import json
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from zipfile import ZipFile

from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from PIL import Image
import requests

from .content import blob_path, write
from .models import Asset, Change, Operation, PaperNotesGuide, Record, Revision
from .paper_metadata import lookup
from .paper_seed import seed_papers
from .papernotes import import_catalogue, load_catalogue
from .papernotes_guides import parse_guide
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
        back = urlsplit(detail.context["back_url"])
        self.assertEqual(parse_qs(back.query)["page"], ["2"])
        self.assertEqual(back.fragment, f'paper-entry-{detail.context["item"]["id"]}')
        self.assertContains(second, f'id="{back.fragment}"')
        self.assertEqual(parse_qs(urlsplit(detail.context["previous_paper"]["reading_url"]).query)["page"], ["1"])
        self.assertEqual(detail.context["next_paper"]["title"], second.context["page"].object_list[1]["title"])

    def test_paper_feed_batches_keep_filters_and_end_without_page_numbers(self):
        for index in range(49):
            venue = "AAAI" if index < 48 else "ICLR"
            data = {"title": f"Feed {index}", "venue": venue, "year": 2026, "topics": ["优化"]}
            write(uuid4(), "papers", data, data, False, 0, "publish", queue=False)
        first = self.public.get("/papers/", {"view": "time", "venue": "AAAI", "q": "Feed", "order": "oldest"})
        page = BeautifulSoup(first.content, "html.parser")
        next_url = page.select_one("[data-feed-next]")["href"]
        state = parse_qs(urlsplit(next_url).query)
        self.assertEqual(state, {"view": ["time"], "q": ["Feed"], "venue": ["AAAI"],
                                 "order": ["oldest"], "page": ["2"]})
        fragment = self.public.get(next_url + "&batch=1")
        fallback = self.public.get(next_url)
        for response in (first, fragment, fallback):
            self.assertNotContains(response, "下一页")
        fragment_page = BeautifulSoup(fragment.content, "html.parser")
        self.assertIsNone(fragment_page.select_one(".paper-intro"))
        self.assertIsNone(fragment_page.select_one("[data-feed-next]"))
        self.assertEqual(fragment_page.select_one(".paper-list")["start"], "25")
        second_ids = {entry["id"] for entry in fragment_page.select(".paper-entry")}
        self.assertEqual(len(second_ids), 24)
        self.assertTrue(second_ids.isdisjoint(entry["id"] for entry in page.select(".paper-entry")))
        self.assertEqual(second_ids, {entry["id"] for entry in BeautifulSoup(fallback.content, "html.parser").select(".paper-entry")})

    def test_time_view_oldest_and_unknown_year(self):
        for title, year in [("Older", 2024), ("Newer", 2026), ("Unknown", None)]:
            data = {"title": title, "year": year, "source_url": "https://example.org/paper"}
            write(uuid4(), "papers", data, data, False, 0, "publish", queue=False)
        response = self.public.get("/papers/?view=time&order=oldest")
        self.assertContains(response, "按会刊")
        self.assertContains(response, "按年份浏览")
        self.assertContains(response, 'class="facet-trigger"', count=3)
        self.assertEqual([item["title"] for item in response.context["page"].object_list],
                         ["Older", "Newer", "Unknown"])
        self.assertEqual([group["key"] for group in response.context["time_groups"]], ["2026", "2024", "unknown"])
        unknown = self.public.get("/papers/?view=time&year=unknown")
        self.assertEqual([item["title"] for item in unknown.context["page"].object_list], ["Unknown"])

    def test_switch_view_resets_facets_sort_and_page_but_keeps_search(self):
        for index in range(25):
            data = {"title": f"检索论文 {index}", "venue": "AAAI", "year": 2026, "topics": ["多模态"]}
            write(uuid4(), "papers", data, data, False, 0, "publish", queue=False)
        response = self.public.get("/papers/", {"view": "time", "q": "检索", "year": 2026,
                                                  "venue": "AAAI", "topic": "多模态", "order": "oldest", "page": 2})
        links = {tab["key"]: parse_qs(urlsplit(tab["url"]).query) for tab in response.context["tabs"]}
        self.assertEqual(links["all"], {"q": ["检索"]})
        self.assertEqual(links["venue"], {"view": ["venue"], "q": ["检索"]})
        self.assertEqual(links["topic"], {"view": ["topic"], "q": ["检索"]})
        self.assertEqual(links["time"], {"view": ["time"], "q": ["检索"], "year": ["2026"],
                                         "venue": ["AAAI"], "topic": ["多模态"], "order": ["oldest"], "page": ["2"]})

    def test_reader_keeps_edition_and_direction_and_has_only_available_anchors(self):
        aaai = {"venue": "AAAI", "year": 2026, "topics": ["多模态"], "reference_url": "https://example.org/ref"}
        selected = uuid4()
        entry = dict(aaai, title="当前论文", topics=["视觉", "多模态"], metadata_source="示例书目库")
        write(selected, "papers", entry, entry, False, 0, "publish", queue=False)
        for title, venue, year, topic in [("同组论文", "AAAI", 2026, "多模态"), ("其他方向", "AAAI", 2026, "视觉"),
                                           ("其他届次", "AAAI", 2025, "多模态"), ("其他会刊", "CVPR", 2026, "多模态")]:
            data = dict(aaai, title=title, venue=venue, year=year, topics=[topic])
            write(uuid4(), "papers", data, data, False, 0, "publish", queue=False)
        response = self.public.get(f"/papers/{selected}/", {"view": "topic", "topic": "多模态"})
        page = BeautifulSoup(response.content, "html.parser")
        self.assertIn("AAAI 2026", page.select_one(".paper-reader-scope summary").get_text())
        heading = page.select_one(".paper-reading-header")
        self.assertEqual([tag.get_text() for tag in heading.select(".paper-tags li")], ["视觉", "多模态"])
        self.assertIsNone(heading.select_one("dl, a"))
        self.assertNotIn("示例书目库", heading.get_text())
        self.assertEqual(page.select_one("#paper-sources a")["href"], aaai["reference_url"])
        self.assertEqual(page.select_one('.paper-scope-papers [aria-current="page"]').get_text(), "当前论文")
        siblings = page.select(".paper-scope-papers li a")
        self.assertEqual({link.get_text() for link in siblings}, {"当前论文", "同组论文"})
        self.assertEqual(parse_qs(urlsplit(siblings[0]["href"]).query)["topic"], ["多模态"])
        anchors = {link["href"][1:] for link in page.select(".paper-reader-contents a")}
        self.assertEqual(anchors, {"paper-info", "paper-sources", "paper-continuation", "paper-related"})
        self.assertTrue(all(page.find(id=anchor) for anchor in anchors))
        self.assertIsNone(page.select_one(".paper-article"))

    def test_papernotes_snapshot_deduplicates_idempotently_and_does_not_store_notes(self):
        base = "https://papernotes.org/"
        locations = ["ICML2026/model_compression/paper/", "ICML2026/vision/paper-more/",
                     "ICML2026/vision/second/"]
        (self.root / "search_index.json").write_text(json.dumps({"docs": [
            {"location": location, "title": "Paper A", "text": "转载正文不得进入书目"} for location in locations[:2]
        ]}), encoding="utf-8")
        (self.root / "sitemap.xml").write_text("<urlset>" +
            "".join(f"<url><loc>{base}{location}</loc></url>" for location in locations) + "</urlset>", encoding="utf-8")
        (self.root / "ICML2026.html").write_text(
            '<article><h2 id="model_compression">📦 模型压缩 (1) ¶</h2><h2 id="vision">视觉 (2) ¶</h2></article>',
            encoding="utf-8")
        (self.root / "missing-second.html").write_text(
            f'<link rel="canonical" href="{base}{locations[2]}"><article><h1>Paper B</h1></article>', encoding="utf-8")
        items, counts = load_catalogue(self.root, 2026)
        self.assertEqual(counts["ICML"], 3)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["topics"], ["模型压缩", "视觉"])
        self.assertNotIn("text", items[0])
        self.assertEqual(import_catalogue(items)["ICML"], 2)
        self.assertEqual(Record.objects.count(), 0)
        self.assertEqual(import_catalogue(items, apply=True)["ICML"], 2)
        self.assertEqual(import_catalogue(items, apply=True)["ICML"], 0)
        self.assertEqual(Revision.objects.count(), 2)
        self.assertEqual(Change.objects.count(), 2)
        self.assertEqual(Operation.objects.count(), 0)
        article = self.public.get(f"/papers/{Record.objects.get(title='Paper A').pk}/")
        page = BeautifulSoup(article.content, "html.parser")
        source = page.select_one("#paper-sources a")
        self.assertEqual(source.get_text(), source["href"])
        self.assertEqual(source["target"], "_blank")
        self.assertContains(article, "仅收录")
        self.assertNotContains(article, "查看原文")
        self.assertNotContains(article, "转载正文不得进入书目")

    def test_licensed_papernotes_archive_and_site_guide_preserve_live_records(self):
        url = "https://papernotes.org/CVPR2026/new_direction/sample/"
        inline_math = f'<link rel="canonical" href="{url}"><article><h1>R<span>\\(^3\\)</span>-SQL</h1><h2>总结</h2><p>正文</p></article>'
        self.assertIsNotNone(parse_guide(inline_math.encode(), url, r"R\(^3\)-SQL", hosted=True))
        entry = {"title": "Sample Paper", "venue": "CVPR", "year": 2026,
                 "reference_url": url, "metadata_source": "PaperNotes · 书目索引"}
        import_catalogue([entry], apply=True)
        record = Record.objects.get(title=entry["title"])
        snapshot = self.root / "notes.zip"
        root = "Paper-Notes-" + "a" * 40
        with ZipFile(snapshot, "w") as archive:
            archive.writestr(f"{root}/LICENSE", "Creative Commons Attribution-NonCommercial-ShareAlike 4.0\nzhaoyang97")
            archive.writestr(f"{root}/docs/CVPR2026/previous_direction/sample.md",
                             "# Sample Paper\n\n## 实验关键数据\n\n带公式 $x+1$ 的示例。\n\n| 项目 | 结果 |\n|---|---|\n| 测试 | 1 |\n")
        call_command("import_papernotes_guides", snapshot, verbosity=0, stdout=StringIO())
        self.assertFalse(PaperNotesGuide.objects.exists())
        call_command("import_papernotes_guides", snapshot, "--apply", verbosity=0, stdout=StringIO())
        guide = PaperNotesGuide.objects.get(pk=url)
        self.assertEqual(guide.revision, "a" * 40)
        self.assertIn("paper-table-scroll", guide.sections[0]["html"])
        self.assertIn(r"\(x+1\)", guide.sections[0]["html"])
        cached_file = self.root / (sha256(url.encode()).hexdigest() + ".html")
        cached_file.write_text(f'<link rel="canonical" href="{url}"><article><h1>Sample Paper</h1>'
                               '<h2>研究背景</h2><p onclick="bad()">新版详解</p><script>alert(1)</script>'
                               '<img src="https://example.org/chart.jpg" alt="图示"><a href="javascript:bad()">危险链接</a>'
                               '<h2>相关论文</h2><p>同一领域的研究。</p></article>', encoding="utf-8")
        call_command("import_papernotes_guides", snapshot, "--html-cache", self.root, "--apply", verbosity=0, stdout=StringIO())
        guide.refresh_from_db()
        self.assertEqual(guide.revision, "")
        self.assertIn("https://example.org/chart.jpg", guide.sections[0]["html"])
        for unsafe in ("<img", "onclick=", "javascript:", "<script"):
            self.assertNotIn(unsafe, guide.sections[0]["html"])
        record.refresh_from_db()
        self.assertEqual(record.version, 1)
        self.assertEqual(Revision.objects.count(), 1)
        self.assertEqual(Change.objects.count(), 1)
        self.assertEqual(Operation.objects.count(), 0)
        response = self.public.get(f"/papers/{record.pk}/")
        for label in ("有解读", "新版详解", "zhaoyang97", "CC BY-NC-SA 4.0", "#paper-pn-1"):
            self.assertContains(response, label)
        article = BeautifulSoup(response.content, "html.parser")
        self.assertNotContains(response, "PaperNotes 解读")
        self.assertIsNone(article.select_one('.paper-reader-contents a[href="#paper-pn-source"]'))
        self.assertIsNotNone(article.select_one(f'footer.paper-guide-credit a[href="{url}"]'))
        self.assertIsNone(article.select_one('#paper-related, .paper-reader-contents a[href="#paper-related"]'))
        self.assertNotContains(response, "同一领域的研究。")
        self.assertIsNone(article.select_one('#paper-sources, .paper-reader-contents a[href="#paper-sources"]'))
        self.assertContains(self.public.get("/papers/"), "有解读")

    def test_papernotes_backfill_recovers_from_503_and_retries_skipped_requests(self):
        command_path = "portal.management.commands.backfill_papernotes_guides"
        origin = "https://papernotes.org/"
        routes = ["CVPR2026/vision/example-one/", "CVPR2026/vision/example-two/"]
        urls = [origin + path for path in routes]
        titles = ["Example One", "Example Two"]
        import_catalogue([{"title": title, "venue": "CVPR", "year": 2026, "reference_url": url,
                           "metadata_source": "PaperNotes · 书目索引"} for title, url in zip(titles, urls)], apply=True)

        def response(url, body, status=200, headers=None):
            result = requests.Response()
            result.status_code = status
            result.url = url
            result._content = body.encode("utf-8")
            result.headers.update(headers or {})
            return result

        responses = {
            origin + "robots.txt": [response(origin, "User-agent: *\nAllow: /\nCrawl-delay: 1\n")],
            origin + "sitemap.xml": [response(origin, "<urlset>" + "".join(f"<url><loc>{url}</loc></url>" for url in urls) + "</urlset>")],
            origin + "search/search_index.json": [response(origin, json.dumps({"docs": [
                {"location": path, "title": title} for path, title in zip(routes, titles)]}))],
            urls[0]: [response(urls[0], "busy", 503, {"Retry-After": "7"})],
            urls[1]: [requests.ConnectionError("故障")] * 4,
        }
        for title, url in zip(titles, urls):
            responses[url].append(response(url, f'<link rel="canonical" href="{url}"><article>'
                                                f'<h1>{title}</h1><h2>总结</h2><p>正文</p></article>'))

        def request(url, **options):
            event = responses[url].pop(0)
            if isinstance(event, Exception):
                raise event
            return event

        output = StringIO()
        report = self.root / "backfill.json"
        with patch(f"{command_path}.requests.Session") as session, patch(f"{command_path}.sleep") as delay:
            session.return_value.__enter__.return_value.get.side_effect = request
            call_command("backfill_papernotes_guides", "--apply", "--report", report, stdout=output)
        self.assertEqual(set(PaperNotesGuide.objects.values_list("source_url", flat=True)), set(urls))
        self.assertIn("HTTP 503 · 7 秒后重试", output.getvalue())
        self.assertIn("第 2 轮", output.getvalue())
        self.assertIn(7, [args[0] for args, _ in delay.call_args_list])
        self.assertIn("仍需重试 0 篇", output.getvalue())

    def test_paper_reader_formats_urls_and_removes_escaped_source_wrappers(self):
        url = "https://papernotes.org/CVPR2026/vision/render/"
        item = {"title": "Render", "venue": "CVPR", "year": 2026, "reference_url": url,
                "metadata_source": "PaperNotes · 书目索引", "method": "代码 https://example.org/native。"}
        import_catalogue([item], apply=True)
        raw = ("# Render\n\n项目：[项目页](https://example.org/project)\n\n"
               "## 评分\n\n说明。\n\n<!-- RELATED:START -->\n\n<div class=\"related-papers\" markdown=\"1\">\n\n"
               "## 相关论文\n\n- https://example.org/related。\n\n</div>\n\n<!-- RELATED:END -->\n\n"
               "```html\n<div>示例代码</div>\n```")
        guide = parse_guide(raw.encode(), url, "Render")
        PaperNotesGuide.objects.create(source_url=url, source_digest="1" * 64, **guide)
        record = Record.objects.get(title="Render")
        result = self.public.get(f"/papers/{record.pk}/")
        article = BeautifulSoup(result.content, "html.parser").select_one(".paper-reader-main")
        urls = [link["href"] for link in article.select(".paper-reading a[href], #paper-related a[href]")]
        for href in ("https://example.org/native", "https://example.org/project"):
            self.assertIn(href, urls)
        self.assertNotIn("https://example.org/related", urls)
        for link in article.select(".paper-reading a[href], #paper-related a[href]"):
            self.assertEqual(link.get_text(), link["href"])
            self.assertEqual(link["target"], "_blank")
            self.assertIn("noopener", link["rel"])
        self.assertNotIn("RELATED:", article.get_text())
        self.assertNotIn('class="related-papers"', article.get_text())
        self.assertIn("<div>示例代码</div>", article.code.get_text())
        output = StringIO()
        call_command("audit_papernotes_guides", "--integrity", stdout=output)
        report = json.loads(output.getvalue())
        self.assertTrue(report["complete"])
        self.assertEqual((report["valid"], report["missing"], report["invalid"]), (1, 0, 0))
        self.assertEqual(report["sqlite_integrity"], ["ok"])
        PaperNotesGuide.objects.update(sections=[])
        output = StringIO()
        call_command("audit_papernotes_guides", stdout=output)
        report = json.loads(output.getvalue())
        self.assertFalse(report["complete"])
        self.assertEqual(report["invalid_urls"], [url])

    def test_reader_shows_only_local_recommendations_with_nested_papernotes_list(self):
        source_url = "https://papernotes.org/ICML2026/llm_efficiency/sample/"
        duplicate_url = "https://papernotes.org/ICML2026/llm_efficiency/duplicate/"
        source = "PaperNotes · 书目索引"
        common = {"venue": "ICML", "year": 2026, "topics": ["LLM 效率"], "metadata_source": source}
        import_catalogue([
            dict(common, title="Sample", reference_url=source_url),
            dict(common, title="Duplicate", reference_url=duplicate_url),
            dict(common, title="Local recommendation", reference_url="https://papernotes.org/ICML2026/llm_efficiency/local/"),
        ], apply=True)
        PaperNotesGuide.objects.create(
            source_url=source_url, source_digest="1" * 64,
            sections=[{"anchor": "paper-pn-1", "label": "评分", "html":
                       '<ul><li>保留评分</li></ul><div><h2>相关论文</h2><ul>'
                       f'<li><a href="{duplicate_url}">源站论文</a></li></ul></div><p>保留尾注</p>'}],
        )
        record = Record.objects.get(title="Sample")
        page = BeautifulSoup(self.public.get(f"/papers/{record.pk}/").content, "html.parser")
        self.assertEqual([h.get_text() for h in page.select("h2")], ["评分", "同主题论文"])
        self.assertEqual(len(page.select('.paper-reader-contents a[href="#paper-related"]')), 1)
        self.assertIn("保留评分", page.select_one("#paper-pn-1").get_text())
        self.assertIn("保留尾注", page.select_one("#paper-pn-1").get_text())
        links = page.select("#paper-related a")
        self.assertCountEqual([a.get_text() for a in links], ["Duplicate", "Local recommendation"])
        self.assertTrue(all(a["href"].startswith("/papers/") and not a.has_attr("target") for a in links))
        self.assertIsNone(page.select_one(f'a[href="{duplicate_url}"]'))
        self.assertIsNotNone(page.select_one(f'.paper-guide-credit a[href="{source_url}"]'))

    def test_reader_recognizes_previously_imported_mermaid_and_preserves_code(self):
        url = "https://papernotes.org/CVPR2026/vision/diagrams/"
        item = {"title": "Diagrams", "year": 2026, "venue": "CVPR", "reference_url": url,
                "metadata_source": "PaperNotes · 书目索引"}
        import_catalogue([item], apply=True)
        raw = b"# Diagrams\n\n## Method\n\n\x60\x60\x60mermaid\nflowchart LR\n  A --> B\n\x60\x60\x60\n"
        parsed = parse_guide(raw, url, "Diagrams")
        self.assertIn("data-paper-mermaid", parsed["sections"][0]["html"])
        parsed["sections"][0]["html"] = ('<pre><code>%%{init: {}}%%\nflowchart LR\nA --&gt; B</code></pre>'
                                         '<pre><code>print("example")</code></pre>')
        PaperNotesGuide.objects.create(source_url=url, source_digest="1" * 64, **parsed)
        record = Record.objects.get(title="Diagrams")
        article = BeautifulSoup(self.public.get(f"/papers/{record.pk}/").content, "html.parser")
        blocks = article.select(".papernotes-reading pre")
        self.assertTrue(blocks[0].has_attr("data-paper-mermaid"))
        self.assertFalse(blocks[1].has_attr("data-paper-mermaid"))
        frame = self.public.get("/papers/diagram/")
        self.assertIn("default-src 'none'", frame.headers["Content-Security-Policy"])
        self.assertEqual(frame.headers["X-Frame-Options"], "SAMEORIGIN")

    def test_admin_loads_content_batches_with_filters_and_permissions(self):
        items = [{"title": f"Bulk Paper {number:02d}", "venue": "ICLR", "year": 2026,
                  "reference_url": f"https://papernotes.org/ICLR2026/topic/paper-{number}/"}
                 for number in range(45)]
        import_catalogue(items, apply=True)
        first = self.client.get("/admin/content/papers/?q=Bulk")
        second = self.client.get("/admin/content/papers/?q=Bulk&page=2&batch=1")
        self.assertEqual(len(first.context["rows"]), 40)
        self.assertEqual(len(second.context["rows"]), 5)
        self.assertContains(first, 'href="/admin/content/papers/?q=Bulk&amp;page=2" rel="next"')
        self.assertNotContains(first, "下一页")
        self.assertNotContains(second, "后台功能")
        self.assertEqual(self.public.get("/admin/?batch=1").status_code, 302)

    def test_public_and_asset_collections_load_filtered_batches(self):
        for index in range(26):
            data = {"title": f"Skill demo {index}", "category": "示例"}
            write(uuid4(), "skills", data, data, False, 0, "publish", queue=False)
        for index in range(42):
            Asset.objects.create(name=f"Asset doc {index}", digest="1" * 64, size=32)
        for client, route, length in ((self.public, "/skills/?category=示例&q=demo", 24),
                                     (self.client, "/admin/assets/?q=doc", 40)):
            first = BeautifulSoup(client.get(route).content, "html.parser")
            next_url = first.select_one("[data-feed-next]")["href"]
            second = BeautifulSoup(client.get(next_url + "&batch=1").content, "html.parser")
            ids = {e["id"] for e in first.select("[data-feed-items] > [id]")}
            more = {e["id"] for e in second.select("[data-feed-items] > [id]")}
            self.assertEqual(len(ids), length)
            self.assertEqual(len(more), 2)
            self.assertTrue(ids.isdisjoint(more))
            self.assertIsNone(second.select_one("[data-feed-next]"))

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
        self.assertEqual(client.get("/admin/new/papers/").status_code, 403)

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
