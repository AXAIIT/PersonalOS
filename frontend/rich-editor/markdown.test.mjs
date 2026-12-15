import test from "node:test";
import assert from "node:assert/strict";
import { renderMarkdown } from "./markdown.mjs";

test("imports GFM-like structures and preserves fenced code language", () => {
  const src = "# 文档内标题\n\n~~删除~~\n\n- [x] 已做\n- [ ] 待做\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n```python\nprint(1 < 2)\n```\n\n---";
  const html = renderMarkdown(src);
  for (const pattern of [/<h2>文档内标题/, /<s>删除/, /data-task-checked="true">已做/,
    /data-task-checked="false">待做/, /<table>/, /<pre data-code-language="python"><code>print\(1 &lt; 2\)/, /<hr>/]) {
    assert.match(html, pattern);
  }
});

test("never emits arbitrary HTML or external images; limits pasted size", () => {
  const html = renderMarkdown('<script>alert(1)</script>\n\n![图示](https://example.com/p.png)\n\n[危险](javascript:alert%281%29)');
  assert.doesNotMatch(html, /<(script|img|a)[\s>]/);
  assert.match(html, /图示/);
  assert.throws(() => renderMarkdown("a".repeat(32769)), RangeError);
});

test("does not interpret escaped markers as tasks", () => {
  const html = renderMarkdown("- \\[x] 普通文字\n\n> - [ ] 嵌套任务");
  assert.match(html, /<li>\[x\] 普通文字/);
  assert.match(html, /<li data-task-checked="false">嵌套任务/);
});
