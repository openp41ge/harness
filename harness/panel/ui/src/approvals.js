// Actions held by a high-severity policy, waiting for someone to approve or refuse them.
import { html } from "lit";
import { Page, api } from "./base.js";
import { badge, block, heading, muted, table, verdictTable, when } from "./parts.js";

class Approvals extends Page {
  load() { return api("/api/approvals"); }
  refreshEvery() { return 10000; }

  view({ pending, recent }) {
    return html`
      ${heading("Approvals")}
      ${pending.length ? pending.map((a) => html`
        <div class="card bg-base-100 shadow-sm mb-4"><div class="card-body">
          <div class="flex flex-wrap items-center gap-3">
            <h2 class="card-title">${a.set} / ${a.agent}</h2>
            <span class="text-sm text-base-content/60">held ${when(a.created)}, refused if not decided by ${when(a.expires)}</span>
          </div>
          <a class="link text-sm" href="#run/${a.set}/${a.run}">Open the run</a>
          <div class="text-sm font-semibold mt-2">Task</div>
          ${block(a.task)}
          <div class="text-sm font-semibold">Action: ${a.tool} (${a.kind})</div>
          ${block(JSON.stringify(a.arguments, null, 2))}
          ${verdictTable(a.verdicts.filter((v) => v.violation !== false))}
          <harness-decide .set=${a.set} .approval=${a.id}></harness-decide>
        </div></div>`) : muted("Nothing is waiting for approval.")}
      <h2 class="text-lg font-semibold mt-8 mb-3">Recent</h2>
      ${table(["Held", "Agent", "Action", "Outcome"], recent.filter((a) => a.status !== "pending").map((a) => html`
        <tr>
          <td class="whitespace-nowrap">${when(a.created)}</td>
          <td>${a.set} / ${a.agent}</td>
          <td>${a.tool}</td>
          <td>${badge(a.status)}${a.decided_by ? ` ${a.decided_by}` : ""}</td>
        </tr>`))}`;
  }
}
customElements.define("harness-approvals", Approvals);
