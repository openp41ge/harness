// Agents, by credential set, as the deployment submitted them. The panel shows an agent's config
// and never changes it (the user's choice, 2026-12-24): agents are YAML in the deployment's own
// repo, submitted with deploy/submit.sh.
//
// An agent opens in a panel (#agents/<set>/<agent>), and what's about it opens in panels over that
// one: its YAML as submitted (…/yaml), its runs (…/runs, and one run at …/runs/<id>), its approvals
// (…/approvals), its set (…/set) and each of its tool servers (…/tools/<server>).
import { html } from "lit";
import { Page, api } from "./base.js";
import { badge, block, heading, muted, table, when } from "./parts.js";
import { opener } from "./stack.js";
import "./runs.js";

class Agents extends Page {
  static properties = { path: {} };

  constructor() {
    super();
    this.path = [];
  }

  load() { return api("/api/overview"); }

  view(overview) {
    const [setName, agentId] = this.path;
    return html`
      ${heading("Agents")}
      <p class="text-sm text-base-content/60 mb-2">
        Every agent runs on <code>${overview.model}</code>, and its actions are reviewed by <code>${overview.reviewer_model}</code>,
        both set by the deployment.
      </p>
      <p class="text-sm text-base-content/60">Agents come from the deployment's repo, submitted with <code>deploy/submit.sh</code>. Shown here, never changed here.</p>
      ${overview.sets.map((set) => html`
        <h2 class="text-lg font-semibold mt-6 mb-3">${set.name} <span class="text-sm font-normal text-base-content/60">${set.description}</span></h2>
        ${set.agents.length
          ? html`<div class="flex flex-col gap-3">${set.agents.map((agent) => agentRow(set, agent, setName === set.name && agentId === agent.id))}</div>`
          : muted("No agents in this set.")}`)}
      <harness-stack base="agents" .levels=${levels(overview, this.path)}></harness-stack>`;
  }
}
customElements.define("harness-agents", Agents);

// One agent, the page's whole width. Runs start only on schedule (the user's choice, 2026-12-23:
// no ad hoc runs from the panel).
function agentRow(set, agent, open) {
  return html`
    <a class="card card-border bg-base-100 hover:bg-base-200 ${open ? "border-primary" : "border-base-300"}" href="#agents/${set.name}/${agent.id}">
      <div class="card-body py-4 flex-row flex-wrap items-center gap-x-8 gap-y-2">
        <div class="min-w-56">
          <div class="font-semibold">${agent.name}</div>
          <div class="text-sm text-base-content/60">${agent.id}</div>
        </div>
        <div class="text-sm flex-1 min-w-64">
          <div>Tools: ${agent.tools.join(", ") || "none"}</div>
          <div class="text-base-content/60">Extra policies: ${agent.policies.join(", ") || "none"}</div>
        </div>
        <div class="text-sm min-w-48">
          ${agent.schedule ? html`<div>Runs at <code>${agent.schedule.cron}</code></div><div class="text-base-content/60">${set.timezone}</div>`
            : html`<div class="text-base-content/60">No schedule: it doesn't run.</div>`}
        </div>
      </div>
    </a>`;
}

/** The panels the address opens, bottom first. */
function levels(overview, [setName, agentId, sub, item]) {
  const set = overview.sets.find((s) => s.name === setName);
  const agent = set?.agents.find((a) => a.id === agentId);
  if (!agent) return [];
  const base = `agents/${set.name}/${agent.id}`;
  const stack = [{ hash: base, title: agent.name, body: agentPanel(overview, set, agent, base, sub) }];
  switch (sub) {
    case "yaml":
      stack.push({ hash: `${base}/yaml`, title: `${agent.id}.yaml`, body: yamlPanel(agent.yaml, `sets/${set.name}/agents/${agent.id}.yaml`) });
      break;
    case "set":
      stack.push({ hash: `${base}/set`, title: `${set.name}/set.yaml`, body: yamlPanel(set.yaml, `sets/${set.name}/set.yaml`) });
      break;
    case "runs":
      stack.push({ hash: `${base}/runs`, title: `Runs of ${agent.name}`,
        body: html`<harness-agent-runs .set=${set.name} .agent=${agent.id} .base=${`${base}/runs`} .open=${item || ""}></harness-agent-runs>` });
      if (item) stack.push({ hash: `${base}/runs/${item}`, title: "Run", body: html`<harness-run .set=${set.name} .run=${item} .inPanel=${true}></harness-run>` });
      break;
    case "approvals":
      stack.push({ hash: `${base}/approvals`, title: `Approvals for ${agent.name}`,
        body: html`<harness-agent-approvals .set=${set.name} .agent=${agent.id} .base=${base}></harness-agent-approvals>` });
      break;
    case "tools": {
      const server = set.tool_servers.find((t) => t.name === item);
      if (server) stack.push({ hash: `${base}/tools/${server.name}`, title: `Tool server ${server.name}`, body: toolPanel(set, server) });
      break;
    }
  }
  return stack;
}

const row = (label, value) => html`<div class="text-sm font-semibold mt-4">${label}</div><div class="text-sm">${value}</div>`;

/** What the record leaves out, in words. */
function notKept(keep) {
  const gone = Object.entries(keep).filter(([key, value]) => key !== "tool_results" && value === false).map(([key]) => key);
  if (keep.tool_results === false) gone.push("tool results");
  else if (Array.isArray(keep.tool_results)) gone.push(`tool results other than ${keep.tool_results.join(", ") || "none"}`);
  return gone.length ? `Not kept: ${gone.join(", ")}.` : "Everything.";
}

/** Everything the agent's config says, as the manager read it. */
function agentPanel(overview, set, agent, base, sub) {
  const policies = overview.policies.filter((p) => p.base || agent.policies.includes(p.id));
  return html`
    <div class="flex flex-wrap gap-2">
      ${opener("YAML", `${base}/yaml`, sub === "yaml")}
      ${opener("Runs", `${base}/runs`, sub === "runs")}
      ${opener("Approvals", `${base}/approvals`, sub === "approvals")}
      ${opener("Set", `${base}/set`, sub === "set")}
    </div>
    ${row("Id", html`<code>${agent.id}</code> in <code>${set.name}</code>`)}
    ${row("Model", html`<code>${overview.model}</code>, the deployment's, as every agent's`)}
    ${row("Instructions", block(agent.instructions))}
    ${row("Tool servers", agent.tools.length ? html`<div class="flex flex-col gap-1 mt-1">${agent.tools.map((name) => {
      const server = set.tool_servers.find((t) => t.name === name);
      return html`<div><a class="link link-hover" href="#${base}/tools/${name}">${name}</a>
        <span class="text-base-content/60 text-xs">${Object.entries(server?.tools ?? {}).map(([n, k]) => `${n}: ${k}`).join(", ")}</span></div>`;
    })}</div>` : "None.")}
    ${row("Policies", html`<ul class="list-disc ml-5">${policies.map((p) => html`<li>${p.id} (${p.severity}${p.base ? ", every agent" : ""})</li>`)}</ul>`)}
    ${row("Schedule", agent.schedule ? html`<code>${agent.schedule.cron}</code>, ${set.timezone}${block(agent.schedule.message)}` : "None: it doesn't run.")}
    ${row("Limits", `${agent.max_steps} steps a message; waits ${agent.idle_seconds} seconds for a follow-up.`)}
    ${row("Its record goes to", agent.record_to)}
    ${row("Runs", agent.one_at_a_time ? "One at a time: another is refused while one is live." : "Several may run at once.")}
    ${row("Kept in its record", notKept(agent.keep))}
    ${agent.latest_only.length ? row("Only the newest result stays in its context", agent.latest_only.join(", ")) : ""}`;
}

function yamlPanel(text, path) {
  return html`${muted(`${path}, as submitted.`)}${text ? block(text) : muted("The file is empty.")}`;
}

function toolPanel(set, server) {
  return html`
    ${row("Image", html`<code>${server.image}</code>`)}
    ${row("Tools", html`<ul class="list-disc ml-5">${Object.entries(server.tools).map(([name, kind]) => html`<li>${name} (${kind})</li>`)}</ul>`)}
    ${row("Credentials", server.credentials.join(", ") || "None.")}
    ${row("The internet", server.egress ? "Can reach it, through a network of its own." : "Can't reach it: only the manager can reach the tool server.")}
    ${row(`${server.name}.yaml`, html`${muted(`sets/${set.name}/tools/${server.name}.yaml, as submitted.`)}${block(server.yaml)}`)}`;
}

// The agent's runs, newest first; one opens in a panel over this one.
class AgentRuns extends Page {
  static properties = { set: {}, agent: {}, base: {}, open: {} };

  load() { return api("/api/runs"); }
  refreshEvery() { return 5000; }

  view({ runs }) {
    const mine = runs.filter((run) => run.set === this.set && run.agent === this.agent);
    if (!mine.length) return muted("None going on or just ended. Its record is kept by its business, not here.");
    return table(["Started", "Trigger", "Status", "Actions"], mine.map((run) => html`
      <tr class="hover:bg-base-200 cursor-pointer ${run.id === this.open ? "bg-base-200" : ""}" @click=${() => { location.hash = `${this.base}/${run.id}`; }}>
        <td class="whitespace-nowrap">${when(run.started)}</td>
        <td>${run.trigger}</td>
        <td>${badge(run.status)}</td>
        <td class="text-xs whitespace-nowrap">${run.counts.tool_calls} tools, ${run.counts.held} held, ${run.counts.flagged} flagged</td>
      </tr>`));
  }
}
customElements.define("harness-agent-runs", AgentRuns);

// What's been held for approval in the agent's runs: those waiting first, then the decided ones.
class AgentApprovals extends Page {
  static properties = { set: {}, agent: {}, base: {} };

  load() { return api("/api/approvals"); }
  refreshEvery() { return 10000; }

  view({ pending, recent }) {
    const mine = (list) => list.filter((a) => a.set === this.set && a.agent === this.agent);
    const waiting = mine(pending);
    const decided = mine(recent).filter((a) => a.status !== "pending");
    return html`
      ${waiting.length ? waiting.map((a) => html`
        <div class="card card-border border-base-300 mb-3"><div class="card-body py-3">
          <div class="text-sm">${a.tool} (${a.kind}), held ${when(a.created)}</div>
          ${block(JSON.stringify(a.arguments, null, 2))}
          <a class="link text-sm" href="#${this.base}/runs/${a.run}">Open the run</a>
          <harness-decide .set=${a.set} .approval=${a.id}></harness-decide>
        </div></div>`) : muted("Nothing is waiting for approval.")}
      ${decided.length ? html`<div class="text-sm font-semibold mt-4 mb-2">Decided</div>
        ${table(["Held", "Action", "Outcome"], decided.map((a) => html`<tr>
          <td class="whitespace-nowrap">${when(a.created)}</td>
          <td>${a.tool}</td>
          <td>${badge(a.status)}${a.decided_by ? ` ${a.decided_by}` : ""}</td>
        </tr>`))}` : ""}`;
  }
}
customElements.define("harness-agent-approvals", AgentApprovals);
