// The harness's docs as web pages, for openp41ge.dev/docs/harness/ (the user's choice, 2026-12-27):
// each Markdown page here becomes <page>.html beside a copy of <page>.md, which tools and AI agents
// can read as it is. Rendered with the panel's own Markdown parser, so nothing is downloaded.
//
//   node docs/build.mjs <out folder>
//
// The website copies the folder in (openp41ge/apps, apps/openp41ge/site/docs/harness), and the Docs
// workflow fails until what it serves is what this builds.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { blocks } from "../harness/panel/ui/src/markdown.js";

const HERE = dirname(fileURLToPath(import.meta.url));
// In the order the pages are read.
const PAGES = ["index", "how-it-works", "manifests", "reviews", "policies", "records", "tool-servers", "config-api", "compat-package", "running"];
const SITE = "https://openp41ge.dev";
const SOURCE = "https://github.com/openp41ge/harness/blob/master/docs";

const escape = (text) => String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const plain = (pieces) => pieces.map((p) => (p.type === "text" || p.type === "code" ? p.text : p.content ? plain(p.content) : "")).join("");
const slug = (text) => text.toLowerCase().replace(/[`'’]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

function spans(pieces) {
  return pieces.map((p) => {
    switch (p.type) {
      case "code": return `<code>${escape(p.text)}</code>`;
      case "strong": return `<strong>${spans(p.content)}</strong>`;
      case "em": return `<em>${spans(p.content)}</em>`;
      case "link": return `<a href="${escape(p.href)}">${spans(p.content)}</a>`;
      case "break": return "<br>";
      default: return escape(p.text);
    }
  }).join("");
}

function html(list) {
  return list.map((b) => {
    switch (b.type) {
      case "heading": {
        const text = spans(b.content);
        return b.level === 1 ? `<h1>${text}</h1>` : `<h${b.level} id="${slug(plain(b.content))}">${text}</h${b.level}>`;
      }
      case "code": return `<pre><code${b.lang ? ` class="language-${escape(b.lang)}"` : ""}>${escape(b.text)}</code></pre>`;
      case "rule": return "<hr>";
      case "quote": return `<blockquote>${html(b.blocks)}</blockquote>`;
      case "list": {
        const items = b.items.map((item) => `<li>${item.length === 1 && item[0].type === "paragraph" ? spans(item[0].content) : html(item)}</li>`).join("");
        return b.ordered ? `<ol${b.start !== 1 ? ` start="${b.start}"` : ""}>${items}</ol>` : `<ul>${items}</ul>`;
      }
      case "table": return `<div class="table"><table><thead><tr>${b.head.map((c) => `<th>${spans(c)}</th>`).join("")}</tr></thead>`
        + `<tbody>${b.rows.map((r) => `<tr>${r.map((c) => `<td>${spans(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
      default: return `<p>${spans(b.content)}</p>`;
    }
  }).join("\n");
}

const pages = PAGES.map((name) => {
  const text = readFileSync(join(HERE, `${name}.md`), "utf8");
  const parsed = blocks(text); // (fenced code only: the parser has no indented code)
  const title = plain(parsed.find((b) => b.type === "heading" && b.level === 1).content);
  const summary = plain(parsed.find((b) => b.type === "paragraph").content);
  return { name, text, parsed, title, summary };
});

function page({ name, parsed, title, summary }) {
  const file = name === "index" ? "" : `${name}.html`;
  const nav = pages.map((p) => `<li><a href="${p.name === "index" ? "./" : `${p.name}.html`}"${p.name === name ? ' aria-current="page"' : ""}>${escape(p.name === "index" ? "Overview" : p.title)}</a></li>`).join("");
  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${escape(name === "index" ? "The openp41ge harness · docs" : `${title} · the openp41ge harness`)}</title>
  <meta name="description" content="${escape(summary)}">
  <link rel="canonical" href="${SITE}/docs/harness/${file}">
  <link rel="alternate" type="text/markdown" href="${name}.md" title="This page as Markdown">
  <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/docs/docs.css">
</head>
<body>
  <header class="top"><a class="brand" href="/">openp41ge</a> <a href="/docs/">Docs</a> <span aria-hidden="true">/</span> <a href="./">Harness</a></header>
  <div class="layout">
    <nav aria-label="The harness's docs"><ul>${nav}</ul></nav>
    <main>
${html(parsed)}
      <footer>This page as <a href="${name}.md">Markdown</a> · <a href="${SOURCE}/${name}.md">its source</a> · the harness on <a href="https://github.com/openp41ge/harness">GitHub</a></footer>
    </main>
  </div>
</body>
</html>
`;
}

const out = process.argv[2];
if (!out) { console.error("Usage: node docs/build.mjs <out folder>"); process.exit(64); }
mkdirSync(out, { recursive: true });
for (const p of pages) {
  writeFileSync(join(out, `${p.name}.md`), p.text);
  writeFileSync(join(out, p.name === "index" ? "index.html" : `${p.name}.html`), page(p));
}
console.log(`${pages.length} pages written to ${out}.`);
