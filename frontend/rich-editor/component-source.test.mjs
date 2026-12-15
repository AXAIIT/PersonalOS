import test from "node:test";
import assert from "node:assert/strict";

import { parseComponentSource } from "./component-source.mjs";

const definitions = {
  title: { label: "标题", default: "旧标题", maxLength: 12 },
  url: { label: "来源链接", default: "", type: "url", maxLength: 80 },
  index: { label: "指数", default: "csi", type: "select", options: { csi: "沪深300", ndx: "纳指" } },
  spending: { label: "生活费", default: "10000", type: "number", min: "0", max: "1000000", step: "1" },
  rate: { label: "实际回报率", default: "2.5", type: "number", min: "-99", max: "100", step: "0.001" },
};

const source = object => parseComponentSource(JSON.stringify(object), definitions);

test("typed source uses canonical values, supports defaults and normalizes numeric inputs", () => {
  assert.deepEqual({...source({title: "  新图  ", index: "ndx", spending: 25000, rate: ".001",
    url: "https://example.org/来源"})}, {title: "新图", index: "ndx", spending: "25000", rate: ".001",
    url: "https://example.org/来源"});
  assert.deepEqual({...source({title: "旧标题", index: "", spending: 10000, rate: 2.5})}, {});
  assert.equal(source({rate: "-98.999"}).rate, "-98.999");
  assert.equal(source({title: "<b>文字</b>"}).title, "<b>文字</b>");
});

test("reject invalid JSON, wrong root and unknown keys instead of partially applying updates", () => {
  for (const raw of ["", "[]", "null", "42", "undefined", '{"title":"新","onclick":"alert(1)"}',
    '{"__proto__":{"url":"https://evil.example"}}', '{"constructor":"bad"}', '{"title":""} \n' + " ".repeat(65536)]) {
    assert.throws(() => parseComponentSource(raw, definitions));
  }
});

test("reject wrong types, unknown choices, incorrect steps and excess length", () => {
  for (const values of [{spending: 1.1}, {rate: "2.5001"}, {rate: -99.001}, {rate: "1e0"},
    {rate: false}, {index: []}, {index: "nikkei"}, {title: "1234567890123"}, {title: "\uD800"},
    {title: { html: "bad" }}]) {
    assert.throws(() => source(values));
  }
  assert.doesNotThrow(() => source({title: "😀".repeat(12)}));
});

test("HTTPS citations do not accept other schemes, relative URLs, credentials or ambiguous syntax", () => {
  for (const url of ["//example.org", "javascript:alert(1)", "data:text/html,<script>", "https:///example.org",
    "https://user:pw@example.org", "http://example.org", "https://bad\r\n.example.org", "https://example.org\\x",
    "https://%65xample.org", "https://user@example.org"]) {
    assert.throws(() => source({url}));
  }
});
