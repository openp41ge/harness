// The policies the reviewer checks actions against, in a column; one opens in the next column
// (#policies/<id>). An id is <namespace>/<name> (the user's rule, 2026-12-26), so it takes two
// parts of the address.
import { html } from "lit";
import { api } from "./base.js";
import { ColumnPage, badge, field, group, item } from "./parts.js";
import { markdown } from "./markdown-view.js";

class Policies extends ColumnPage {
  get id() { return this.path.slice(0, 2).join("/"); }

  load() { return api("/api/overview"); }
  title() { return "Policies"; }
  base() { return "policies"; }

  // The harness's, then each set's own (<set>/<name>, applied with the set; the user's choice, 2026-12-27).
  all({ policies, sets }) { return [...policies, ...sets.flatMap((s) => s.policies ?? [])]; }

  rows(data) {
    const row = (p) => item(`policies/${p.id}`, p.id === this.id, p.id,
      `v${p.version} · reviews ${p.applies_to.join(", ")}${p.base ? " · every agent" : ""}`, badge(p.severity));
    return html`${data.policies.map(row)}${data.sets.filter((s) => s.policies?.length).map((s) => html`
      ${group(`Set ${s.name}'s own`)}${s.policies.map(row)}`)}`;
  }

  levels(data) {
    const policy = this.all(data).find((p) => p.id === this.id);
    return policy ? [{ hash: `policies/${policy.id}`, title: policy.id, width: "w-[40rem]", body: html`
      ${field("Severity", html`${badge(policy.severity)}
        <span class="ml-2">A violation, of any severity, stops the run.</span>`)}
      ${field("Reviews", html`${policy.applies_to.join(", ")} actions`)}
      ${field("Agents", policy.set ? `Only ${policy.set}'s agents that name it have it: it's that set's own.`
        : policy.base ? "Every agent has it." : "Only agents that name it have it.")}
      ${field("Version", String(policy.version))}
      ${field("What the reviewer is told", html`<div class="rounded-box bg-base-300 border border-base-content/15 px-4 py-3">${markdown(policy.text)}</div>`)}` }] : [];
  }
}
customElements.define("harness-policies", Policies);
