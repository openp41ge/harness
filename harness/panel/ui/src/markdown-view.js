// Markdown's data (markdown.js) as Lit templates: every word a model wrote goes in as text, never
// HTML. Links show their address beside their text and aren't followed: the page opens nothing a
// model chose.
import { html } from "lit";
import { blocks } from "./markdown.js";
import { codeLines } from "./code-lines.js";

const spans = (pieces) => pieces.map((piece) => {
  switch (piece.type) {
    case "code": return html`<code class="font-mono text-[0.85em] bg-base-300 rounded px-1 py-0.5">${piece.text}</code>`;
    case "strong": return html`<strong class="font-semibold">${spans(piece.content)}</strong>`;
    case "em": return html`<em>${spans(piece.content)}</em>`;
    case "link": return html`<span class="underline decoration-dotted">${spans(piece.content)}</span> <span class="text-xs opacity-60 break-all">(${piece.href})</span>`;
    case "break": return html`<br>`;
    default: return piece.text;
  }
});

const sizes = ["", "text-lg font-semibold mt-4 mb-2", "text-base font-semibold mt-4 mb-2", "text-sm font-semibold mt-3 mb-1",
  "text-sm font-semibold mt-3 mb-1", "text-sm font-medium mt-2 mb-1", "text-sm font-medium mt-2 mb-1"];

function block(b) {
  switch (b.type) {
    case "heading": return html`<div class=${sizes[b.level]} role="heading" aria-level=${b.level}>${spans(b.content)}</div>`;
    case "code": return html`<pre class="text-xs font-mono bg-base-300 border border-base-content/15 rounded-box p-3 my-2 max-h-96 overflow-y-auto">${codeLines(b.text)}</pre>`;
    case "rule": return html`<hr class="my-3 border-base-300">`;
    case "quote": return html`<blockquote class="border-l-2 border-base-content/30 pl-3 my-2 opacity-80">${b.blocks.map(block)}</blockquote>`;
    case "list": return b.ordered
      ? html`<ol class="list-decimal ml-5 my-2 space-y-1" start=${b.start}>${b.items.map((item) => html`<li>${item.map(block)}</li>`)}</ol>`
      : html`<ul class="list-disc ml-5 my-2 space-y-1">${b.items.map((item) => html`<li>${item.map(block)}</li>`)}</ul>`;
    case "table": return html`<div class="overflow-x-auto my-2 rounded-box border border-base-300"><table class="table table-sm">
      <thead><tr>${b.head.map((cell) => html`<th>${spans(cell)}</th>`)}</tr></thead>
      <tbody>${b.rows.map((row) => html`<tr>${row.map((cell) => html`<td>${spans(cell)}</td>`)}</tr>`)}</tbody></table></div>`;
    default: return html`<p class="my-2 first:mt-0 last:mb-0">${spans(b.content)}</p>`;
  }
}

/** A Markdown text, laid out. */
export const markdown = (text) => html`<div class="text-sm leading-relaxed break-words">${blocks(text).map(block)}</div>`;
