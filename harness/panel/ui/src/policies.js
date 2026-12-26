// The policies the reviewer checks actions against, in a column; one opens in the next column
// (#policies/<id>). An id is <namespace>/<name> (the user's rule, 2026-12-26), so it takes two
// parts of the address.
import { html } from "lit";
import { api } from "./base.js";
import { ColumnPage, badge, block, field, item } from "./parts.js";

class Policies extends ColumnPage {
  get id() { return this.path.slice(0, 2).join("/"); }

  load() { return api("/api/overview"); }
  title() { return "Policies"; }
  base() { return "policies"; }

  rows({ policies }) {
    return policies.map((p) => item(`policies/${p.id}`, p.id === this.id, p.id,
      `v${p.version} · reviews ${p.applies_to.join(", ")}${p.base ? " · every agent" : ""}`, badge(p.severity, p.severity === "high" ? "hold" : "flag")));
  }

  levels({ policies }) {
    const policy = policies.find((p) => p.id === this.id);
    return policy ? [{ hash: `policies/${policy.id}`, title: policy.id, width: "w-[40rem]", body: html`
      ${field("Severity", html`${badge(policy.severity, policy.severity === "high" ? "hold" : "flag")}
        <span class="ml-2">${policy.severity === "high" ? "A violation is held for your approval." : "A violation is flagged, and goes ahead."}</span>`)}
      ${field("Reviews", html`${policy.applies_to.join(", ")} actions`)}
      ${field("Agents", policy.base ? "Every agent has it." : "Only agents that name it have it.")}
      ${field("Version", String(policy.version))}
      ${field("What the reviewer is told", block(policy.text))}` }] : [];
  }
}
customElements.define("harness-policies", Policies);
