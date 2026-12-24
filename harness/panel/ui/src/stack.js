// Panels that open over the page from the right, each level on top of the one it was opened from
// (the user's design, 2026-12-24). When a level opens, the ones under it move a little further
// left, so a strip of each still shows. Clicking a level closes the levels opened from it,
// clicking the page closes them all, and Escape closes the top one.
//
// How far a level moves is in app.css, by how many levels are over it (data-above): the panel's
// content security policy allows no inline styles, so none is set here.
//
// Each level has a hash, the address that shows it, so a level can be linked to and the browser's
// Back goes down a level. Closing goes to the hash of the level below, or `base` for none.
import { html } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { Light } from "./base.js";

class Stack extends Light {
  static properties = { levels: {}, base: {} };

  constructor() {
    super();
    this.levels = [];
    this.base = "";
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
  }

  /** Closes level `depth` and every level opened from it. */
  close(depth) {
    location.hash = depth > 0 ? this.levels[depth - 1].hash : this.base;
  }

  render() {
    const count = this.levels.length;
    if (!count) return "";
    return html`
      <div class="fixed inset-0 z-40 bg-neutral/30" @click=${() => this.close(0)}></div>
      ${repeat(this.levels, (level) => level.hash, (level, depth) => {
        const above = count - 1 - depth;
        return html`
          <section class="harness-level fixed top-0 right-0 h-full w-full max-w-2xl bg-base-100 shadow-2xl z-50 overflow-y-auto"
            data-above=${Math.min(above, 6)} aria-label=${level.title}>
            <div class="sticky top-0 z-10 bg-base-100 border-b border-base-300 px-6 py-3 flex items-center gap-3">
              <h2 class="text-lg font-bold flex-1 truncate">${level.title}</h2>
              <button class="btn btn-sm btn-circle btn-ghost" type="button" aria-label="Close" @click=${() => this.close(depth)}>✕</button>
            </div>
            <div class="px-6 py-4">${level.body}</div>
            ${/* fixed inside a moved level is fixed to that level, so it covers it however it's scrolled */ ""}
            ${above ? html`<div class="fixed inset-0 z-20 bg-neutral/10 cursor-pointer" title="Back to ${level.title}"
              @click=${() => this.close(depth + 1)}></div>` : ""}
          </section>`;
      })}`;
  }
}
customElements.define("harness-stack", Stack);

/** A button that opens a sub panel, marked while it's open. */
export const opener = (label, hash, open) =>
  html`<a class="btn btn-sm ${open ? "btn-primary" : ""}" href="#${hash}">${label}</a>`;
