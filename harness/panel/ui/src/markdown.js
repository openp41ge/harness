// Markdown, read into plain data, for the agent's words in a run (the user's choice, 2026-12-26:
// the AI's responses laid out as Markdown, not in bubbles). Ours, with no dependencies, and never
// HTML: markdown-view.js turns the data into Lit templates, so what a model wrote is only ever text
// in the page, and its links aren't links (the page loads nothing from anywhere else).
//
// Blocks: paragraphs, headings, fenced code, lists (nested by indent), quotes, tables, rules.
// Inline: `code`, **strong**, *emphasis*, [text](url).

const FENCE = /^\s*(```+|~~~+)\s*([\w+-]*)\s*$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const TABLE_RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => inline(cell.trim()));

/** The blocks of a Markdown text: [{ type, ... }]. */
export function blocks(text) {
  const lines = String(text ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let at = 0;
  const starts = (line, next) => FENCE.test(line) || HEADING.test(line) || RULE.test(line) || QUOTE.test(line) || ITEM.test(line)
    || (line.includes("|") && next !== undefined && TABLE_RULE.test(next) && next.includes("-"));
  while (at < lines.length) {
    const line = lines[at];
    if (!line.trim()) { at += 1; continue; }
    let match;
    if ((match = line.match(FENCE))) {
      const close = match[1];
      const body = [];
      at += 1;
      while (at < lines.length && !lines[at].trim().startsWith(close)) body.push(lines[at++]);
      at += 1; // (an unclosed fence runs to the end)
      out.push({ type: "code", lang: match[2], text: body.join("\n") });
    } else if ((match = line.match(HEADING))) {
      out.push({ type: "heading", level: match[1].length, content: inline(match[2]) });
      at += 1;
    } else if (RULE.test(line)) {
      out.push({ type: "rule" });
      at += 1;
    } else if (QUOTE.test(line)) {
      const body = [];
      while (at < lines.length && (match = lines[at].match(QUOTE))) { body.push(match[1]); at += 1; }
      out.push({ type: "quote", blocks: blocks(body.join("\n")) });
    } else if ((match = line.match(ITEM))) {
      const indent = match[1].length;
      const ordered = /\d/.test(match[2]);
      const items = [];
      while (at < lines.length) {
        const here = lines[at].match(ITEM);
        if (!here || here[1].length !== indent || /\d/.test(here[2]) !== ordered) break;
        const body = [here[3]];
        at += 1;
        // What follows, indented past the marker or blank between such lines, belongs to the item.
        while (at < lines.length) {
          const next = lines[at];
          if (!next.trim()) {
            if (at + 1 < lines.length && lines[at + 1].match(/^(\s*)/)[1].length > indent && lines[at + 1].trim()) { body.push(""); at += 1; continue; }
            break;
          }
          const own = next.match(/^(\s*)/)[1].length;
          if (own > indent) { body.push(next.slice(Math.min(own, indent + 2))); at += 1; continue; }
          if (!starts(next, lines[at + 1])) { body.push(next.trim()); at += 1; continue; } // a lazy continuation
          break;
        }
        items.push(blocks(body.join("\n")));
      }
      out.push({ type: "list", ordered, start: ordered ? parseInt(match[2], 10) : 1, items });
    } else if (line.includes("|") && TABLE_RULE.test(lines[at + 1] ?? "") && (lines[at + 1] ?? "").includes("-")) {
      const head = cells(line);
      const rows = [];
      at += 2;
      while (at < lines.length && lines[at].includes("|") && lines[at].trim()) rows.push(cells(lines[at++]));
      out.push({ type: "table", head, rows });
    } else {
      const body = [line.trim()];
      at += 1;
      while (at < lines.length && lines[at].trim() && !starts(lines[at], lines[at + 1])) body.push(lines[at++].trim());
      out.push({ type: "paragraph", content: inline(body.join("\n")) });
    }
  }
  return out;
}

/** The inline pieces of a line: [{ type: "text" | "code" | "strong" | "em" | "link" | "break", ... }]. */
export function inline(text) {
  const out = [];
  let plain = "";
  const flush = () => { if (plain) out.push({ type: "text", text: plain }); plain = ""; };
  let at = 0;
  while (at < text.length) {
    const rest = text.slice(at);
    let match;
    if ((match = rest.match(/^(`+)([\s\S]+?)\1(?!`)/))) {
      flush();
      out.push({ type: "code", text: match[2].replace(/^ (.*) $/, "$1") });
      at += match[0].length;
    } else if ((match = rest.match(/^(\*\*|__)(?=\S)([\s\S]+?\S)\1/))) {
      flush();
      out.push({ type: "strong", content: inline(match[2]) });
      at += match[0].length;
    } else if ((match = rest.match(/^\*(?=[^\s*])([\s\S]*?[^\s*])\*/)) || (!/\w/.test(text[at - 1] ?? "") && (match = rest.match(/^_(?=\S)([\s\S]*?\S)_(?!\w)/)))) {
      flush();
      out.push({ type: "em", content: inline(match[1]) });
      at += match[0].length;
    } else if ((match = rest.match(/^\[([^\]\n]+)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/))) {
      flush();
      out.push({ type: "link", content: inline(match[1]), href: match[2] });
      at += match[0].length;
    } else if ((match = rest.match(/^\\([\\`*_[\]()#+\-.!|>])/))) {
      plain += match[1];
      at += 2;
    } else if ((match = rest.match(/^ {2,}\n|^\\\n/))) {
      flush();
      out.push({ type: "break" });
      at += match[0].length;
    } else {
      plain += text[at] === "\n" ? " " : text[at];
      at += 1;
    }
  }
  flush();
  return out;
}
