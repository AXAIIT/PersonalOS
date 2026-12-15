import { readFile, readdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const directory = fileURLToPath(new URL(".", import.meta.url));
const output = "../../portal/static/desk/";
const result = await build({
  absWorkingDir: directory,
  entryPoints: ["editor.mjs"],
  outfile: `${output}rich-editor.js`,
  bundle: true,
  format: "iife",
  target: "es2020",
  minify: true,
  metafile: true,
  legalComments: "none",
  banner: { js: "/* Built by frontend/rich-editor/build.mjs. See rich-editor-licenses.txt. */" },
});

const moduleNames = new Set();
for (const input of Object.keys(result.metafile.inputs)) {
  const match = input.match(/(?:^|\/)node_modules\/((?:@[^/]+\/)?[^/]+)\//);
  if (match) moduleNames.add(match[1]);
}
const notices = [];
for (const name of [...moduleNames].sort()) {
  const root = new URL(`node_modules/${name}/`, import.meta.url);
  const files = (await readdir(root)).filter(file => /^licen[cs]e([.-]|$)/i.test(file)).sort();
  if (!files.length) throw new Error(`Missing license for ${name}`);
  const manifest = JSON.parse(await readFile(new URL("package.json", root), "utf8"));
  const licenses = await Promise.all(files.map(file => readFile(new URL(file, root), "utf8")));
  notices.push(`${name} ${manifest.version}\n\n${licenses.map(text => text.trim()).join("\n\n")}`);
}
await writeFile(new URL(`${output}rich-editor-licenses.txt`, import.meta.url), notices.join("\n\n----\n\n") + "\n");
