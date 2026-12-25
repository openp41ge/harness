// Drawers that slide out over the page from the right, each level on top of the one it was opened
// from (the user's design, 2026-12-24, sized on 2026-12-25): the top one 80% of the window's width,
// its parent 85%, and every level under that 90%, so a strip of each still shows. Clicking a level
// closes the levels opened from it, clicking the page closes them all, and Escape closes the top one.
//
// Each level's width is in app.css, by how many levels are over it (data-above, 0 to 3): the
// panel's content security policy allows no inline styles, so none is set here.
//
// Each level has a hash, the address that shows it, so a level can be linked to and the browser's
// Back goes down a level. Closing goes to the hash of the level below, or `base` for none.
import { html } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { Light } from "./base.js";

// How long a level takes to slide out, as in app.css.
const SLIDE = 180;

class Stack extends Light {
  static properties = { levels: {}, base: {}, leaving: { state: true } };

  constructor() {
    super();
    this.levels = [];
    this.base = "";
    // The first level closing, while it and those over it slide out; the address changes after.
    this.leaving = null;
    this.timer = 0;
    this.onKey = (event) => {
      if (event.key === "Escape" && this.levels.length) this.close(this.levels.length - 1);
    };
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("keydown", this.onKey);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("keydown", this.onKey);
    clearTimeout(this.timer);
  }

  willUpdate(changed) {
    // The address moved on (closed here, or by Back): nothing is leaving any more.
    // Compared by address, as a page redrawing itself hands over new but equal levels.
    const key = this.levels.map((level) => level.hash).join(" ");
    if (key !== this.shown) this.leaving = null;
    this.shown = key;
  }

  /** Closes level `depth` and every level opened from it: they slide out, then the address changes. */
  close(depth) {
    if (this.leaving !== null && this.leaving <= depth) return;
    const go = () => { location.hash = depth > 0 ? this.levels[depth - 1].hash : this.base; };
    clearTimeout(this.timer);
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return go();
    this.leaving = depth;
    this.timer = setTimeout(go, SLIDE);
  }

  render() {
    const count = this.levels.length;
    if (!count) return "";
    // Those staying count only the staying levels over them, so a parent slides back as its
    // children slide out.
    const staying = this.leaving ?? count;
    return html`
      <div class="harness-backdrop fixed inset-0 z-40 bg-black/40 ${this.leaving === 0 ? "harness-leaving" : ""}" @click=${() => this.close(0)}></div>
      ${repeat(this.levels, (level) => level.hash, (level, depth) => {
        const gone = depth >= staying;
        const above = gone ? 0 : staying - 1 - depth;
        return html`
          <section class="harness-level ${gone ? "harness-leaving" : ""} fixed top-0 right-0 h-full max-w-full bg-base-100 z-50 overflow-y-auto"
            data-above=${Math.min(above, 3)} aria-label=${level.title}>
            <div class="sticky top-0 z-10 bg-base-100 border-b border-base-300 px-6 py-3 flex items-center gap-3">
              <h2 class="text-lg font-bold flex-1 truncate">${level.title}</h2>
              <button class="btn btn-sm btn-circle btn-ghost" type="button" aria-label="Close" @click=${() => this.close(depth)}>✕</button>
            </div>
            <div class="px-6 py-4">${level.body}</div>
            ${/* fixed inside a moved level is fixed to that level, so it covers it however it's scrolled */ ""}
            ${above ? html`<div class="fixed inset-0 z-20 cursor-pointer" title="Back to ${level.title}"
              @click=${() => this.close(depth + 1)}></div>` : ""}
          </section>`;
      })}`;
  }
}
customElements.define("harness-stack", Stack);

/** A button that opens a sub panel, marked while it's open. */
export const opener = (label, hash, open) =>
  html`<a class="btn btn-sm ${open ? "btn-primary" : ""}" href="#${hash}">${label}</a>`;
