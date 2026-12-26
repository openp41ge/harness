// Agents, by credential set, as the deployment submitted them. The panel shows an agent's config
// and never changes it (the user's choice, 2026-12-24): agents are YAML in the deployment's own
// repo, submitted with deploy/submit.sh.
//
// An agent opens in a column (#agents/<set>/<agent>), and what's about it in columns after that
// one: its YAML as submitted (…/yaml), its runs (…/runs, and one run at …/runs/<id>), its approvals
// (…/approvals), its set (…/set) and each of its tool servers (…/tools/<server>).
import { html } from "lit";
import { Page, api } from "./base.js";
import { ColumnPage, badge, block, runBadges, field, group, item, muted, opener, openers, table, when } from "./parts.js";
import { markdown } from "./markdown-view.js";
import { reviewColumn } from "./runs.js";
import { describeCron, describeSeconds } from "./cron.js";

/** A schedule in plain language, with its time zone ("Every day at 04:00, UTC"), or its cron line. */
function runsWhen(schedule, timezone) {
  const said = describeCron(schedule.cron);
  return said ? `${said}, ${timezone}` : `runs at ${schedule.cron}, ${timezone}`;
}

class Agents extends ColumnPage {
  load() { return api("/api/overview"); }
  title() { return "Agents"; }
  base() { return "agents"; }

  rows(overview) {
    const [setName, agentId] = this.path;
    return overview.sets.map((set) => html`
      ${group(set.name)}
      ${set.agents.length ? set.agents.map((agent) => item(`agents/${set.name}/${agent.id}`, setName === set.name && agentId === agent.id, agent.name,
        agent.schedule ? `${agent.id} · ${runsWhen(agent.schedule, set.timezone)}` : `${agent.id} · no schedule`))
        : html`<div class="px-3">${muted("No agents in this set.")}</div>`}`);
  }

  levels(overview) { return levels(overview, this.path); }
}
customElements.define("harness-agents", Agents);

/** The columns the address opens after the list, first to last. */
function levels(overview, [setName, agentId, sub, item, more, index]) {
  const set = overview.sets.find((s) => s.name === setName);
  const agent = set?.agents.find((a) => a.id === agentId);
  if (!agent) return [];
  const base = `agents/${set.name}/${agent.id}`;
  const menu = html`<harness-agent-menu .set=${set.name} .agent=${agent.id} .name=${agent.name} .base=${base}></harness-agent-menu>`;
  const columns = [{ hash: base, title: agent.name, width: "w-[36rem]", menu, body: agentPanel(overview, set, agent, base, sub, item) }];
  switch (sub) {
    case "yaml":
      columns.push({ hash: `${base}/yaml`, title: `${agent.id}.yaml`, width: "w-[40rem]", body: yamlPanel(agent.yaml, `sets/${set.name}/agents/${agent.id}.yaml`) });
      break;
    case "set":
      columns.push({ hash: `${base}/set`, title: `${set.name}/set.yaml`, width: "w-[40rem]", body: yamlPanel(set.yaml, `sets/${set.name}/set.yaml`) });
      break;
    case "runs":
      columns.push({ hash: `${base}/runs`, title: `Runs of ${agent.name}`, width: "w-96",
        body: html`<harness-agent-runs .set=${set.name} .agent=${agent.id} .base=${`${base}/runs`} .open=${item || ""}></harness-agent-runs>` });
      if (item) {
        const hash = `${base}/runs/${item}`;
        const open = more === "review" ? index : "";
        columns.push({ hash, title: "Run", width: "w-[56rem]", body: html`<harness-run .set=${set.name} .run=${item} .inPanel=${true} .base=${hash} .review=${open} .gone=${base}></harness-run>` });
        if (open) columns.push(reviewColumn(hash, set.name, item, open, base));
      }
      break;
    case "approvals":
      columns.push({ hash: `${base}/approvals`, title: `Approvals for ${agent.name}`, width: "w-[36rem]",
        body: html`<harness-agent-approvals .set=${set.name} .agent=${agent.id} .base=${base}></harness-agent-approvals>` });
      break;
    case "tools": {
      const server = set.tool_servers.find((t) => t.name === item);
      if (server) columns.push({ hash: `${base}/tools/${server.name}`, title: `Tool server ${server.name}`, width: "w-[36rem]", body: toolPanel(set, server) });
      break;
    }
  }
  return columns;
}

const row = field;

/** What the record leaves out, in words. */
function notKept(keep) {
  const gone = Object.entries(keep).filter(([key, value]) => key !== "tool_results" && value === false).map(([key]) => key);
  if (keep.tool_results === false) gone.push("tool results");
  else if (Array.isArray(keep.tool_results)) gone.push(`tool results other than ${keep.tool_results.join(", ") || "none"}`);
  return gone.length ? `Not kept: ${gone.join(", ")}.` : "Everything.";
}

/** Everything the agent's config says, as the manager read it. */
function agentPanel(overview, set, agent, base, sub, open) {
  const policies = overview.policies.filter((p) => p.base || agent.policies.includes(p.id));
  return html`
    ${openers(
      opener("Runs", `${base}/runs`, sub === "runs", "Going on or just ended"),
      opener("Approvals", `${base}/approvals`, sub === "approvals", "Actions held for a person to decide"),
      opener("YAML", `${base}/yaml`, sub === "yaml", `sets/${set.name}/agents/${agent.id}.yaml, as submitted`),
      opener("Set", `${base}/set`, sub === "set", `${set.name}: its set.yaml`),
    )}
    ${row("Id", html`<code>${agent.id}</code> in <code>${set.name}</code>`)}
    ${row("Instructions", html`<div class="rounded-box bg-base-300/60 px-4 py-3">${markdown(agent.instructions)}</div>`)}
    ${row("Tool servers", agent.tools.length ? openers(...agent.tools.map((name) => {
      const server = set.tool_servers.find((t) => t.name === name);
      return opener(name, `${base}/tools/${name}`, sub === "tools" && open === name, Object.entries(server?.tools ?? {}).map(([n, k]) => `${n}: ${k}`).join(", "));
    })) : "None.")}
    ${row("Policies", html`<ul class="list-disc ml-5">${policies.map((p) => html`<li>${p.id} (${p.severity}${p.base ? ", every agent" : ""})</li>`)}</ul>`)}
    ${row("Schedule", agent.schedule ? html`${runsWhen(agent.schedule, set.timezone)}
      <div class="text-xs opacity-60 mt-1"><code>${agent.schedule.cron}</code>${agent.schedule.catch_up_window
        ? ` · missed while the harness is down: made up once, within ${describeSeconds(agent.schedule.catch_up_window)}`
        : " · missed while the harness is down: waits for the next time"}</div>` : "None: it runs only when started by hand.")}
    ${row("Limits", `${agent.max_steps} steps a run; it ends once the agent answers.`)}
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
    ${row("The internet", server.egress.length
      ? html`Only these hosts, through the harness's egress relay, which records each connection:
        <ul class="list-disc ml-5 font-mono text-xs mt-1">${server.egress.map((host) => html`<li>${host}</li>`)}</ul>`
      : "Can't reach it: only the manager can reach the tool server.")}
    ${row(`${server.name}.yaml`, html`${muted(`sets/${set.name}/tools/${server.name}.yaml, as submitted.`)}${block(server.yaml)}`)}`;
}

// The agent's runs, newest first; one opens in the next column.
class AgentRuns extends Page {
  static properties = { set: {}, agent: {}, base: {}, open: {} };

  load() { return api("/api/runs"); }
  refreshEvery() { return 5000; }

  view({ runs, past = [], log_days: days }) {
    const ours = (run) => run.set === this.set && run.agent === this.agent;
    const row = (run) => item(`${this.base}/${run.id}`, run.id === this.open, when(run.started),
      `${run.trigger} · ${run.counts.tool_calls} tools`, runBadges(run));
    const mine = runs.filter(ours);
    const before = past.filter(ours);
    if (!mine.length && !before.length) return muted(days ? `None in the last ${days} days.` : "None going on or just ended.");
    return html`${mine.map(row)}${before.length ? html`${group(`Earlier · the last ${days} days`)}${before.map(row)}` : ""}`;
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
