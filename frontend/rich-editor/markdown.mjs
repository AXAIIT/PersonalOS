import MarkdownIt from "markdown-it";

const parser = new MarkdownIt({html: false, linkify: false, maxNesting: 24});
export const MARKDOWN_LIMIT = 32768;
export const codeLanguage = value => /^[a-z0-9_+-]{1,32}$/i.test(value || "") ? value.toLowerCase() : null;

// This is an import, not arbitrary HTML. Preserve image alt text without
// loading external images; uploads use the existing file-library workflow.
parser.renderer.rules.image = (tokens, i) => parser.utils.escapeHtml(tokens[i].content);
parser.renderer.rules.fence = (tokens, i) => {
  const { info, content } = tokens[i];
  const language = codeLanguage(info.trim().split(/\s+/, 1)[0]);
  return '<pre' + (language ? ' data-code-language="' + language + '"' : '') +
    '><code>' + parser.utils.escapeHtml(content) + '</code></pre>\n';
};
for (const tokenName of ["heading_open", "heading_close"]) {
  parser.renderer.rules[tokenName] = (tokens, i, options, _env, renderer) => {
    // The document title is supplied by the containing page.
    if (tokens[i].tag === "h1") tokens[i].tag = "h2";
    return renderer.renderToken(tokens, i, options);
  };
}
parser.core.ruler.after("inline", "personalos_task_items", ({ tokens }) => {
  for (let i = 0; i + 2 < tokens.length; i++) {
    const [item, paragraph, inline] = [tokens[i], tokens[i + 1], tokens[i + 2]];
    if (item.type !== "list_item_open" || paragraph.type !== "paragraph_open" || inline.type !== "inline") continue;
    const mark = /^\[([ xX])\][ \t]+/.exec(inline.content);
    const first = inline.children?.[0];
    if (!mark || first?.type !== "text" || !first.content.startsWith(mark[0])) continue;
    item.attrSet("data-task-checked", mark[1] === " " ? "false" : "true");
    first.content = first.content.slice(mark[0].length);
  }
});

export function renderMarkdown(source) {
  if (source.length > MARKDOWN_LIMIT) throw new RangeError("Markdown 超过 32,768 个字符，请分段导入。");
  return parser.render(source);
}
