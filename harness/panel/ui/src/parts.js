// Small pieces several views use.
import { html } from "lit";
import { repeat } from "lit/directives/repeat.js";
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

/** A run's badges in a list: what its reviews found, if anything, then its status. */
export const runBadges = (run) => html`<span class="flex shrink-0 items-center gap-1">
  ${run.counts.held ? badge(`${run.counts.held} held`, "hold") : ""}${run.counts.flagged ? badge(`${run.counts.flagged} flagged`, "flag") : ""}${badge(run.status)}</span>`;

export const heading = (text, ...after) => html`<div class="flex flex-wrap items-center gap-3 mb-4"><h1 class="text-2xl font-bold">${text}</h1>${after}</div>`;
export const muted = (text) => html`<p class="text-sm text-base-content/60">${text}</p>`;
export const block = (text) => html`<pre class="whitespace-pre-wrap break-words bg-base-200 rounded-box p-3 my-2 text-xs font-mono max-h-96 overflow-auto">${text}</pre>`;

export const fold = (title, body, open = false, tone = "bg-base-200") => html`
  <details class="collapse collapse-arrow ${tone} rounded-box my-2" ?open=${open}>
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
// or a button in one slides in the next column to its right, and the row of them scrolls sideways
// to show it. A list is a narrow column; a page (a run, an agent, a file) a wider one, as wide as
// its content needs. There are no drawers (the user's choice, 2026-12-25): every level is a column.

const listTitle = "px-5 pt-5 pb-2 text-xs font-semibold uppercase tracking-wide text-base-content/60";

/** A column of rows: a title along its top, and its rows scrolling under it. */
export const column = (title, body, note = "", classes = "w-96") => html`
  <section class="${classes} shrink-0 h-full flex flex-col border-r border-base-300 bg-base-100" aria-label=${title}>
    <h2 class=${listTitle}>${title}</h2>
    ${note ? html`<div class="px-5 pb-3 text-xs text-base-content/60">${note}</div>` : ""}
    <div class="flex-1 min-h-0 overflow-y-auto px-2 pb-6">${body}</div>
  </section>`;

/**
 * A level's column: { hash, title, body, width, menu }, width a class written out in full (Tailwind
 * keeps only those), menu what its ⋯ menu holds, by its head's close button. (Tailwind
 * keeps only those), wide for a page. Closing it goes back to `back`, the address of the one before.
 */
export const pageColumn = (level, back, going = false) => html`
  <section class="${level.width ?? "w-[40rem]"} max-w-[92vw] shrink-0 h-full flex flex-col border-r border-base-300 bg-base-100 harness-column-in ${going ? "harness-column-out" : ""}"
    aria-label=${level.title}>
    <div class="flex items-center gap-2 px-5 pt-4 pb-2">
      <h2 class="flex-1 truncate text-sm font-semibold">${level.title}</h2>
      ${level.menu ?? ""}
      <a class="btn btn-xs btn-circle btn-ghost" href="#${back}" aria-label="Close" title="Close">✕</a>
    </div>
    <div class="flex-1 min-h-0 overflow-y-auto px-5 pb-8">${level.body}</div>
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

/**
 * A row in a page that opens the next column, full width and shaped as a list's rows are (the
 * user's choice, 2026-12-26), marked while what it opens is open, with what's in it underneath.
 */
export const opener = (label, hash, open, sub = "") => html`
  <a class="flex items-center gap-3 rounded-box px-3 py-2 ${open ? "bg-base-300" : "bg-base-200/60 hover:bg-base-200"}" href="#${hash}"
    aria-current=${open ? "true" : "false"}>
    <span class="min-w-0 flex-1">
      <span class="block truncate text-sm font-medium">${label}</span>
      ${sub ? html`<span class="block truncate text-xs text-base-content/60">${sub}</span>` : ""}
    </span>
    <span class="text-base-content/40" aria-hidden="true">›</span>
  </a>`;

/** Rows that open columns, one under another. */
export const openers = (...rows) => html`<div class="flex flex-col gap-1 mt-2">${rows}</div>`;

/** A labelled section of a page: its title, small and grey so what it says stands out (the user's choice, 2026-12-26). */
export const field = (label, value) => html`<div class="text-xs font-semibold uppercase tracking-wide text-base-content/45 mt-5 mb-1">${label}</div><div class="text-sm">${value}</div>`;

// An agent's ⋯ menu, in its column's head. Run now isn't a page's main action, so it isn't a bright
// button (the user's choice, 2026-12-26): it's in the menu, and asks first in a dialog. It starts
// the agent as its schedule would (for testing, or when a missed run's catch-up window has passed);
// nothing is typed, its job being in its instructions. The run opens in the next column.
class AgentMenu extends Light {
  static properties = { set: {}, agent: {}, name: {}, base: {}, error: { state: true }, busy: { state: true } };

  constructor() {
    super();
    this.error = "";
    this.busy = false;
    // A click anywhere else closes the menu.
    this.onClick = (event) => { if (!this.contains(event.target)) this.querySelector("details")?.removeAttribute("open"); };
  }

  connectedCallback() {
    super.connectedCallback();
    document.addEventListener("click", this.onClick);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    document.removeEventListener("click", this.onClick);
  }

  ask() {
    this.querySelector("details")?.removeAttribute("open");
    this.error = "";
    this.querySelector("dialog")?.showModal();
  }

  async start() {
    this.busy = true;
    this.error = "";
    try {
      const { run } = await api(`/api/sets/${this.set}/agents/${this.agent}/run`, "POST");
      this.querySelector("dialog")?.close();
      location.hash = `${this.base}/runs/${run.id}`;
      changed();
    } catch (caught) {
      this.error = caught.message;
    } finally {
      this.busy = false;
    }
  }

  render() {
    return html`
      <details class="dropdown dropdown-end">
        <summary class="btn btn-xs btn-circle btn-ghost list-none" aria-label="More" title="More">⋯</summary>
        <ul class="menu dropdown-content z-20 mt-1 w-40 rounded-box border border-base-300 bg-base-200 p-1 shadow">
          <li><button type="button" @click=${() => this.ask()}>Run now</button></li>
        </ul>
      </details>
      <dialog class="modal" @close=${() => { this.error = ""; }}>
        <div class="modal-box">
          <h3 class="text-base font-semibold">Run ${this.name} now?</h3>
          <p class="mt-2 text-sm text-base-content/70">It starts as its schedule would, with its instructions, its tools and its
            policies. Its schedule carries on as before.</p>
          ${alertBox(this.error)}
          <div class="modal-action">
            <form method="dialog"><button class="btn btn-sm btn-ghost" ?disabled=${this.busy}>Cancel</button></form>
            <button class="btn btn-sm btn-primary" type="button" ?disabled=${this.busy} @click=${() => this.start()}>
              ${this.busy ? "Starting…" : "Run now"}</button>
          </div>
        </div>
        <form method="dialog" class="modal-backdrop"><button aria-label="Close">close</button></form>
      </dialog>`;
  }
}
customElements.define("harness-agent-menu", AgentMenu);

/** A heading among a column's rows. */
export const group = (title) => html`<div class="px-3 pt-4 pb-1 text-xs font-semibold text-base-content/60">${title}</div>`;

// How long a column takes to fade out, as in app.css.
export const FADE_OUT = 140;
export const stillMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * A section's column of rows, and the columns its rows open (levels(), first to last). The row of
 * columns scrolls to show the last when the address changes, and Escape closes the last.
 */
export class ColumnPage extends Page {
  static properties = { path: {} };

  constructor() {
    super();
    this.path = [];
    this.shown = [];
    this.scrolledTo = null;
    this.fading = 0; // the timer while columns fade out
    this.faded = false; // they have: the new ones come in
    this.onKey = (event) => {
      if (event.key !== "Escape" || !this.shown.length || event.target.closest?.("input, textarea")) return;
      // Escape closes an open dialog or menu first, not the column under it.
      if (document.querySelector("dialog[open]")) return;
      const menu = document.querySelector("details.dropdown[open]");
      if (menu) { menu.removeAttribute("open"); return; }
      location.hash = this.shown.length > 1 ? this.shown[this.shown.length - 2].hash : this.base();
    };
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("keydown", this.onKey);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("keydown", this.onKey);
  }

  title() { return ""; }
  base() { return ""; }
  note() { return ""; }
  rows() { return ""; }
  levels() { return []; }

  updated() {
    // Once a new address's columns are drawn, bring the last into view.
    const key = `${this.path.join("/")} ${this.shown.map((level) => level.hash).join(" ")}`;
    if (!this.data || key === this.scrolledTo) return;
    this.scrolledTo = key;
    const row = this.closest("main");
    requestAnimationFrame(() => row?.scrollTo({ left: row.scrollWidth, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }));
  }

  render() {
    const body = this.data ? html`${alertBox(this.failure)}${this.rows(this.data)}`
      : this.failure ? alertBox(this.failure) : html`<span class="loading loading-spinner m-3"></span>`;
    const next = this.data ? this.levels(this.data) : [];
    // The columns staying are those the old and new addresses share, from the left. Those after
    // them fade out first, and only then do the new ones slide in (the user's choice, 2026-12-25:
    // a column shouldn't just vanish).
    let staying = 0;
    while (staying < next.length && staying < this.shown.length && next[staying].hash === this.shown[staying].hash) staying++;
    let levels = next;
    if (this.shown.length > staying && !this.faded && !stillMotion()) {
      if (!this.fading) this.fading = setTimeout(() => { this.fading = 0; this.faded = true; this.requestUpdate(); }, FADE_OUT);
      levels = [...next.slice(0, staying), ...this.shown.slice(staying)];
    } else {
      this.faded = false;
      this.shown = next;
      staying = next.length;
    }
    return html`
      ${column(this.title(), body, this.data ? this.note(this.data) : "", "w-96 harness-column-in")}
      ${repeat(levels, (level) => level.hash, (level, index) => pageColumn(level, index ? levels[index - 1].hash : this.base(), index >= staying))}`;
  }
}
