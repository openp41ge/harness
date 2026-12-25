// Small pieces several views use.
import { html } from "lit";
import { Light, Page, alertBox, api, changed } from "./base.js";

export const when = (iso) => (iso ? new Date(iso).toLocaleString() : "");

// Written out in full so Tailwind keeps them (see app.css).
const tones = {
  allow: "badge-success", finished: "badge-success", approved: "badge-success",
  flag: "badge-warning", idle: "badge-warning", waiting: "badge-warning",
  hold: "badge-error", failed: "badge-error", refused: "badge-error", expired: "badge-error", interrupted: "badge-error",
  running: "badge-info", starting: "badge-info",
};
export const badge = (text, kind = text) => html`<span class="badge badge-sm ${tones[kind] ?? "badge-neutral"}">${text}</span>`;

export const heading = (text, ...after) => html`<div class="flex flex-wrap items-center gap-3 mb-4"><h1 class="text-2xl font-bold">${text}</h1>${after}</div>`;
export const muted = (text) => html`<p class="text-sm text-base-content/60">${text}</p>`;
export const block = (text) => html`<pre class="whitespace-pre-wrap break-words bg-base-200 rounded-box p-3 my-2 text-xs font-mono max-h-96 overflow-auto">${text}</pre>`;

export const fold = (title, body, open = false) => html`
  <details class="collapse collapse-arrow bg-base-200 rounded-box my-2" ?open=${open}>
    <summary class="collapse-title text-sm font-medium min-h-0 py-2">${title}</summary>
    <div class="collapse-content">${body}</div>
  </details>`;

export const table = (headings, rows) => html`
  <div class="overflow-x-auto rounded-box border border-base-300 bg-base-100">
    <table class="table table-sm">
      <thead><tr>${headings.map((t) => html`<th>${t}</th>`)}</tr></thead>
      <tbody>${rows}</tbody>
    </table>
  </div>`;

export function verdictTable(review) {
  if (!review || !review.length) return muted("No policy applies to this kind of action.");
  return table(["Policy", "Severity", "Verdict", "Reason"], review.map((v) => html`<tr>
    <td>${v.policy} v${v.version}</td>
    <td>${v.severity}</td>
    <td>${v.violation === false ? badge("fine", "allow") : v.violation === true ? badge("violation", v.severity === "high" ? "hold" : "flag") : badge("no answer", "hold")}</td>
    <td class="text-xs">${v.rationale}</td>
  </tr>`));
}

// Approve or refuse a held action.
class Decide extends Light {
  static properties = { set: {}, approval: {}, error: { state: true }, busy: { state: true } };

  constructor() {
    super();
    this.error = "";
    this.busy = false;
  }

  async decide(approve) {
    this.busy = true;
    try {
      await api(`/api/sets/${this.set}/approvals/${this.approval}`, "POST", { approve });
      changed();
    } catch (caught) {
      this.error = caught.message;
    } finally {
      this.busy = false;
    }
  }

  render() {
    return html`
      <div class="flex gap-2 mt-2">
        <button class="btn btn-success btn-sm" type="button" ?disabled=${this.busy} @click=${() => this.decide(true)}>Approve</button>
        <button class="btn btn-error btn-sm" type="button" ?disabled=${this.busy} @click=${() => this.decide(false)}>Refuse</button>
      </div>
      ${alertBox(this.error)}`;
  }
}
customElements.define("harness-decide", Decide);

// Columns, as on SmartDoc's and SmartSpec's home (the user's choice, 2026-12-25): choosing a row
// in one slides in the next to its right, and choosing in the last opens a drawer (stack.js).

/** A column: a title along its top, and its rows scrolling under it. */
export const column = (title, body, note = "", classes = "w-96") => html`
  <section class="${classes} shrink-0 h-full flex flex-col border-r border-base-300 bg-base-100" aria-label=${title}>
    <h2 class="px-5 pt-5 pb-2 text-xs font-semibold uppercase tracking-wide text-base-content/60">${title}</h2>
    ${note ? html`<div class="px-5 pb-3 text-xs text-base-content/60">${note}</div>` : ""}
    <div class="flex-1 min-h-0 overflow-y-auto px-2 pb-6">${body}</div>
  </section>`;

/** A row in a column, marked while what it opens is open. */
export const item = (hash, chosen, main, sub = "", end = "") => html`
  <a class="flex items-center gap-3 rounded-box px-3 py-2 my-0.5 ${chosen ? "bg-base-300" : "hover:bg-base-200"}" href="#${hash}"
    aria-current=${chosen ? "true" : "false"}>
    <span class="min-w-0 flex-1">
      <span class="block truncate text-sm font-medium">${main}</span>
      ${sub ? html`<span class="block truncate text-xs text-base-content/60">${sub}</span>` : ""}
    </span>
    ${end}
  </a>`;

/** A heading among a column's rows. */
export const group = (title) => html`<div class="px-3 pt-4 pb-1 text-xs font-semibold text-base-content/60">${title}</div>`;

/** A section's column, and the drawers its rows open. Each says its title, rows and drawers. */
export class ColumnPage extends Page {
  static properties = { path: {} };

  constructor() {
    super();
    this.path = [];
  }

  title() { return ""; }
  base() { return ""; }
  note() { return ""; }
  rows() { return ""; }
  levels() { return []; }

  render() {
    const body = this.data ? html`${alertBox(this.failure)}${this.rows(this.data)}`
      : this.failure ? alertBox(this.failure) : html`<span class="loading loading-spinner m-3"></span>`;
    return html`
      ${column(this.title(), body, this.data ? this.note(this.data) : "", "w-96 harness-column-in")}
      <harness-stack class="contents" base=${this.base()} .levels=${this.data ? this.levels(this.data) : []}></harness-stack>`;
  }
}
