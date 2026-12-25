// The policies the reviewer checks actions against, in a column; one opens in the next column
// (#policies/<id>).
import { html } from "lit";
import { api } from "./base.js";
import { ColumnPage, badge, block, item } from "./parts.js";

class Policies extends ColumnPage {
  load() { return api("/api/overview"); }
  title() { return "Policies"; }
  base() { return "policies"; }

  rows({ policies }) {
    const [id] = this.path;
    return policies.map((p) => item(`policies/${p.id}`, p.id === id, p.id,
      `v${p.version} · reviews ${p.applies_to.join(", ")}${p.base ? " · every agent" : ""}`, badge(p.severity, p.severity === "high" ? "hold" : "flag")));
  }

  levels({ policies }) {
    const policy = policies.find((p) => p.id === this.path[0]);
    return policy ? [{ hash: `policies/${policy.id}`, title: policy.id, width: "w-[40rem]", body: html`
      <div class="flex flex-wrap items-center gap-3">
        ${badge(policy.severity, policy.severity === "high" ? "hold" : "flag")}
        <span class="text-sm text-base-content/60">Version ${policy.version}. Reviews ${policy.applies_to.join(", ")}.
          ${policy.base ? "Every agent has it." : "Only agents that name it have it."}
          ${policy.severity === "high" ? "A violation is held for your approval." : "A violation is flagged, and goes ahead."}</span>
      </div>
      ${block(policy.text)}` }] : [];
  }
}
customElements.define("harness-policies", Policies);
