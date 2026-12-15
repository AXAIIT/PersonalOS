from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from .content import rich_html, version_rich_body, write
from .models import Operation
from .sync import verify_snapshot


class RichMarkdownStructureTests(SimpleTestCase):
    def test_server_keeps_structure_and_drops_active_content(self):
        raw = ('<h4 onclick="run()">小节</h4><p><s>删除</s></p><hr>'
               '<ul><li data-task-checked="true">完成</li><li data-task-checked="x">其他</li></ul>'
               '<pre data-code-language="PYTHON"><code>&lt;x&gt;</code></pre>'
               '<table><tbody><tr><th onclick="bad()">表头</th><td colspan="999999">数值</td></tr></tbody></table>'
               '<script>alert(1)</script><iframe src="https://example.com"></iframe>')
        clean = rich_html(raw)
        for part in ('<h4>小节</h4>', '<s>删除</s>', '<hr/>', '<li data-task-checked="true">',
                     '<li>其他</li>', '<pre data-code-language="python">', '<th>表头</th>', '<td>数值</td>'):
            self.assertIn(part, clean)
        for part in ("onclick", "iframe", "alert", "colspan"):
            self.assertNotIn(part, clean)

    def test_format_guard_is_conditional(self):
        self.assertEqual(version_rich_body({"body": "<p>原稿</p>"}), {"body": "<p>原稿</p>"})
        self.assertEqual(version_rich_body({"strategy_document": "<h4>新版</h4>"})["rich_body_version"], 1)
        with self.assertRaises(ValidationError):
            version_rich_body({"body": "<p>原稿</p>", "rich_body_version": 2})


class RichMarkdownSyncTests(TestCase):
    def test_paired_data_keeps_markup_and_has_compatibility_marker(self):
        draft = {"title": "新版表格", "files": [],
                 "body": "<table><tbody><tr><th>项目</th><td><s>旧值</s></td></tr></tbody></table>"}
        rec = write(uuid4(), "documents", draft, None, False, 0, "draft")
        snapshot = Operation.objects.get(record=rec).data
        self.assertEqual(snapshot["draft"]["rich_body_version"], 1)
        verify_snapshot(snapshot)
        self.assertEqual(snapshot["draft"]["body"], draft["body"])
        snapshot["draft"]["rich_body_version"] = 2
        with self.assertRaises(ValidationError):
            verify_snapshot(snapshot)
