import { test } from "node:test";
import assert from "node:assert/strict";
import { blocks, inline } from "../src/markdown.js";

test("paragraphs, headings, rules and code", () => {
  const read = blocks("# Notes\n\nThere are\nthree notes now.\n\n---\n\n```json\n{\"a\": 1}\n```");
  assert.deepEqual(read.map((b) => b.type), ["heading", "paragraph", "rule", "code"]);
  assert.equal(read[0].level, 1);
  assert.deepEqual(read[1].content, [{ type: "text", text: "There are three notes now." }]);
  assert.deepEqual(read[3], { type: "code", lang: "json", text: "{\"a\": 1}" });
});

test("an unclosed fence runs to the end, its text as it is", () => {
  assert.deepEqual(blocks("```\n**not bold**\n# not a heading"), [{ type: "code", lang: "", text: "**not bold**\n# not a heading" }]);
});

test("lists, ordered and nested", () => {
  const [list] = blocks("1. first\n2. second\n   - inner\n   - more\n3. third");
  assert.equal(list.type, "list");
  assert.equal(list.ordered, true);
  assert.equal(list.items.length, 3);
  assert.deepEqual(list.items[1].map((b) => b.type), ["paragraph", "list"]);
  assert.equal(list.items[1][1].items.length, 2);
  const [bullets, after] = blocks("- a\n- b\n\nAfter.");
  assert.equal(bullets.items.length, 2);
  assert.equal(after.type, "paragraph");
});

test("quotes and tables", () => {
  const [quote, table] = blocks("> quoted\n> more\n\n| Note | At |\n|---|:-:|\n| one | 06:00 |\n| two | 12:00 |");
  assert.equal(quote.type, "quote");
  assert.deepEqual(quote.blocks[0].content, [{ type: "text", text: "quoted more" }]);
  assert.equal(table.type, "table");
  assert.deepEqual(table.head.map((c) => c[0].text), ["Note", "At"]);
  assert.deepEqual(table.rows.map((r) => r[1][0].text), ["06:00", "12:00"]);
});

test("inline code, strong, emphasis and links", () => {
  assert.deepEqual(inline("Run `now` **twice**, *then* [the log](https://example.com/x)."), [
    { type: "text", text: "Run " },
    { type: "code", text: "now" },
    { type: "text", text: " " },
    { type: "strong", content: [{ type: "text", text: "twice" }] },
    { type: "text", text: ", " },
    { type: "em", content: [{ type: "text", text: "then" }] },
    { type: "text", text: " " },
    { type: "link", content: [{ type: "text", text: "the log" }], href: "https://example.com/x" },
    { type: "text", text: "." },
  ]);
});

test("what isn't Markdown stays text: snake_case, lone stars, HTML", () => {
  assert.deepEqual(inline("save_note and list_notes"), [{ type: "text", text: "save_note and list_notes" }]);
  assert.deepEqual(inline("2 * 3 * 4"), [{ type: "text", text: "2 * 3 * 4" }]);
  assert.deepEqual(inline("<script>alert(1)</script>"), [{ type: "text", text: "<script>alert(1)</script>" }]);
  assert.deepEqual(inline("\\*not em\\*"), [{ type: "text", text: "*not em*" }]);
});

test("an agent's instructions, wrapped in YAML, read as sentences and steps", () => {
  const read = blocks("You look after the shared inbox. Each time\nyou're started:\n\n1. Read every message.\n2. Answer what you can: a customer gets\n   a short reply.\n\nThen reply in one line.");
  assert.deepEqual(read.map((b) => b.type), ["paragraph", "list", "paragraph"]);
  assert.deepEqual(read[0].content, [{ type: "text", text: "You look after the shared inbox. Each time you're started:" }]);
  assert.deepEqual(read[1].items[1][0].content, [{ type: "text", text: "Answer what you can: a customer gets a short reply." }]);
});
