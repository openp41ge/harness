// Code and files shown line by line, each line wrapped to fit its box: a wrapped part starts under
// the line's own text, two spaces further in, so where each line begins stays plain (the user's
// choice, 2026-12-27). A line is its indent (kept as it is) and its text (wrapped, .harness-line in
// app.css); copying gives the text back as it was, one line a line.
import { html } from "lit";

const parts = (line) => {
  const indent = line.match(/^[ \t]*/)[0];
  return [indent, line.slice(indent.length)];
};

export const codeLines = (text) => String(text ?? "").replace(/\n$/, "").split("\n").map((line) => {
  const [indent, rest] = parts(line);
  return html`<div class="flex">${indent ? html`<span class="whitespace-pre shrink-0">${indent}</span>` : ""}<span class="harness-line min-w-0">${rest}</span></div>`;
});
