// Actions held by a high-severity policy, waiting for someone to approve or refuse them, and those
// decided lately, in a column. One opens in the next column (#approvals/<set>/<approval>), and its
// run in the one after (…/run).
import { html } from "lit";
import { api } from "./base.js";
import { reviewColumn } from "./runs.js";
import { ColumnPage, badge, block, group, item, muted, opener, openers, verdictTable, when } from "./parts.js";

class Approvals extends ColumnPage {
  load() { return api("/api/approvals"); }
  refreshEvery() { return 10000; }
  title() { return "Approvals"; }
  base() { return "approvals"; }

  rows({ pending, recent }) {
    const [, id] = this.path;
    const row = (a) => item(`approvals/${a.set}/${a.id}`, a.id === id, `${a.set} / ${a.agent}`, `${a.tool} · held ${when(a.created)}`, badge(a.status === "pending" ? "waiting" : a.status));
    const decided = recent.filter((a) => a.status !== "pending");
    return html`
      ${group("Waiting")}
      ${pending.length ? pending.map(row) : html`<div class="px-3">${muted("Nothing is waiting for approval.")}</div>`}
      ${decided.length ? html`${group("Decided")}${decided.map(row)}` : ""}`;
  }

  levels({ pending, recent }) {
    const [setName, id, sub, more, index] = this.path;
    const approval = [...pending, ...recent].find((a) => a.set === setName && a.id === id);
    if (!approval) return [];
    const base = `approvals/${approval.set}/${approval.id}`;
    const columns = [{ hash: base, title: `Held: ${approval.tool}`, width: "w-[40rem]", body: approvalPanel(approval, base, sub) }];
    if (sub === "run") {
      const open = more === "review" ? index : "";
      columns.push({ hash: `${base}/run`, title: "Run", width: "w-[56rem]",
        body: html`<harness-run .set=${approval.set} .run=${approval.run} .inPanel=${true} .base=${`${base}/run`} .review=${open} .gone=${base}></harness-run>` });
      if (open) columns.push(reviewColumn(`${base}/run`, approval.set, approval.run, open, base));
    }
    return columns;
  }
}
customElements.define("harness-approvals", Approvals);

function approvalPanel(a, base, sub) {
  const waiting = a.status === "pending";
  return html`
    <div class="flex flex-wrap items-center gap-3">
      <span class="font-semibold">${a.set} / ${a.agent}</span>${badge(waiting ? "waiting" : a.status)}
    </div>
    ${openers(opener("Its run", `${base}/run`, sub === "run", "Everything it's done so far"))}
    <p class="text-sm text-base-content/60 mt-2">Held ${when(a.created)}${waiting ? `, refused if not decided by ${when(a.expires)}` : a.decided_by ? `, ${a.status} by ${a.decided_by}` : ""}.</p>
    ${waiting ? html`<harness-decide .set=${a.set} .approval=${a.id}></harness-decide>` : ""}
    <div class="text-xs font-semibold uppercase tracking-wide text-base-content/45 mt-5 mb-1">Task</div>
    ${block(a.task)}
    <div class="text-xs font-semibold uppercase tracking-wide text-base-content/45 mt-5 mb-1">Action: ${a.tool} (${a.kind})</div>
    ${block(JSON.stringify(a.arguments, null, 2))}
    ${"connections" in a ? html`<div class="text-xs font-semibold uppercase tracking-wide text-base-content/45 mt-5 mb-1">
      Held after it ran, for what it connected to: its result waits for you</div>
      ${a.connections == null ? html`<p class="text-sm">Not kept.</p>` : html`<ul class="text-xs font-mono">${a.connections.map((c) => html`<li>
        ${c.host}:${c.port} · ${c.allowed ? `sent ${c.up} B, received ${c.down} B` : `refused: ${c.reason}`}</li>`)}</ul>`}` : ""}
    <div class="text-xs font-semibold uppercase tracking-wide text-base-content/45 mt-5 mb-2">What the review found</div>
    ${verdictTable(a.verdicts.filter((v) => v.violation !== false))}`;
}
