// The policies the reviewer checks actions against.
import { html } from "lit";
import { Page, api } from "./base.js";
import { badge, block, fold, heading } from "./parts.js";

class Policies extends Page {
  load() { return api("/api/overview"); }

  view({ policies }) {
    return html`
      ${heading("Policies")}
      ${policies.map((p) => html`
        <div class="card bg-base-100 shadow-sm mb-3"><div class="card-body py-4">
          <div class="flex flex-wrap items-center gap-3">
            <h2 class="card-title text-base">${p.id}</h2>
            ${badge(p.severity, p.severity === "high" ? "hold" : "flag")}
            <span class="text-sm text-base-content/60">v${p.version} · reviews ${p.applies_to.join(", ")}${p.base ? " · every agent" : ""}</span>
          </div>
          ${fold("Text", block(p.text))}
        </div></div>`)}`;
  }
}
customElements.define("harness-policies", Policies);
