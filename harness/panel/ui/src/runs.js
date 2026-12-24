// The runs going on, and those ended in the last few minutes, and one run's events: messages,
// thinking, tool calls with each policy's verdict, holds. The harness keeps nothing of them after
// that (the user's rule, 2026-12-24): each agent's record goes to its business (record_to).
// A run opens in a panel over the list (#runs/<set>/<run>), as everywhere in the panel.
import { html } from "lit";
import { Page, alertBox, api } from "./base.js";
import { badge, block, fold, heading, muted, table, verdictTable, when } from "./parts.js";

class Runs extends Page {
  static properties = { path: {} };

  constructor() {
    super();
    this.path = [];
  }

  load() { return api("/api/runs"); }
  refreshEvery() { return 5000; }

  view({ runs }) {
    const [setName, runId] = this.path;
    const open = setName && runId ? [{ hash: `runs/${setName}/${runId}`, title: "Run",
      body: html`<harness-run .set=${setName} .run=${runId} .inPanel=${true}></harness-run>` }] : [];
    return html`
      ${heading("Runs")}
      ${runs.length ? table(["Started", "Agent", "Trigger", "Status", "Actions", "Message"], runs.map((run) => html`
        <tr class="hover:bg-base-200 cursor-pointer ${run.id === runId ? "bg-base-200" : ""}" @click=${() => { location.hash = `runs/${run.set}/${run.id}`; }}>
          <td class="whitespace-nowrap">${when(run.started)}</td>
          <td>${run.set} / ${run.agent}</td>
          <td>${run.trigger}</td>
          <td>${badge(run.status)}</td>
          <td class="text-xs whitespace-nowrap">${run.counts.tool_calls} tools, ${run.counts.held} held, ${run.counts.flagged} flagged</td>
          <td class="text-xs text-base-content/60 max-w-md truncate">${run.first_message}</td>
        </tr>`)) : muted("No runs going on or just ended. Agents run on their schedules; each run's record is kept by its business, not here.")}
      <harness-stack base="runs" .levels=${open}></harness-stack>`;
  }
}
customElements.define("harness-runs", Runs);

// The left border's colour says what kind of event it is.
const borders = {
  user: "border-info", reply: "border-success", tool_call: "border-warning",
  held: "border-error", refused: "border-error", step_limit: "border-error", error: "border-error",
};

/** What the agent's config left out of the record: only its length was kept. */
function notKept(event, field, label) {
  const gone = (event.not_kept ?? []).find((item) => item.field === field);
  return gone ? muted(`${label} not kept (${gone.characters.toLocaleString()} characters).`) : "";
}

function eventView(event, setName, pending) {
  const head = (text) => html`<div class="text-xs text-base-content/60">${when(event.at)} · ${text}</div>`;
  const body = (() => {
    switch (event.type) {
      case "started":
        return html`${head("started")}
          <div class="text-sm">Model ${event.model}. Tools: ${event.tools.join(", ") || "none"}. Policies: ${event.policies.join(", ")}.</div>
          ${fold("System prompt", block(event.system))}`;
      case "user":
        return html`${head("message to the agent")}${block(event.content)}`;
      case "model":
        return html`${head(`model · ${event.usage.prompt_tokens ?? "?"} in, ${event.usage.completion_tokens ?? "?"} out`)}
          ${event.reasoning ? fold("Thinking", block(event.reasoning)) : notKept(event, "reasoning", "Thinking")}
          ${event.content ? block(event.content) : notKept(event, "content", "Text")}
          ${event.tool_calls.length ? muted(`Asks for: ${event.tool_calls.map((c) => c.name).join(", ")}`) : ""}`;
      case "tool_call":
        return html`${head(`tool call · ${event.tool} (${event.kind})`)}
          ${block(JSON.stringify(event.arguments, null, 2))}
          <div class="text-sm">Review: ${badge(event.decision)}</div>
          ${fold("Each policy's verdict", verdictTable(event.review), event.decision !== "allow")}`;
      case "held": {
        const approval = pending.find((a) => a.id === event.approval);
        return html`${head("held for approval")}
          ${approval ? html`<harness-decide .set=${setName} .approval=${approval.id}></harness-decide>` : ""}`;
      }
      case "approval":
        return html`${head("approval")}${badge(event.status)}${event.by ? ` by ${event.by}` : ""}`;
      case "tool_result":
        return html`${head(`result${event.error ? " (error)" : ""}`)}
          ${event.content == null ? notKept(event, "content", "Result")
            : event.content.length > 600 ? fold(`${event.content.length} characters`, block(event.content)) : block(event.content)}`;
      case "reply":
        return html`${head("reply")}${event.content == null ? notKept(event, "content", "Reply") : block(event.content)}
          <div class="text-sm">Review: ${badge(event.decision)}</div>
          ${event.review.length ? fold("Each policy's verdict", verdictTable(event.review), event.decision !== "allow") : ""}`;
      case "refused":
        return html`${head(`refused · ${event.tool}`)}<div class="text-sm text-error">${event.reason}</div>`;
      case "step_limit":
        return head("step limit reached");
      case "error":
        return html`${head("error")}<div class="text-sm text-error">${event.message}</div>`;
      case "ended":
        return html`${head("ended")}${badge(event.status)}`;
      default:
        return head(event.type);
    }
  })();
  return html`<div class="border-l-4 ${borders[event.type] ?? "border-base-300"} pl-3 py-1 my-3">${body}</div>`;
}

class Run extends Page {
  static properties = { set: {}, run: {}, inPanel: {}, sendError: { state: true } };

  constructor() {
    super();
    this.inPanel = false;
    this.sendError = "";
  }

  async load() {
    const [record, { pending }] = await Promise.all([api(`/api/sets/${this.set}/runs/${this.run}`), api("/api/approvals")]);
    return { ...record, pending };
  }

  refreshEvery() { return this.data?.live ? 3000 : 0; }

  // Don't redraw under someone typing a follow-up.
  paused() { return !!this.querySelector("textarea")?.value; }

  async send(event) {
    event.preventDefault();
    const form = event.target;
    try {
      await api(`/api/sets/${this.set}/runs/${this.run}/messages`, "POST", { message: form.message.value });
      form.reset();
      this.sendError = "";
      this.refresh();
    } catch (caught) {
      this.sendError = caught.message;
    }
  }

  view({ run, events, live, pending }) {
    const c = run.counts;
    return html`
      ${this.inPanel
        ? html`<div class="flex flex-wrap items-center gap-3 mb-2"><span class="font-semibold">${run.set} / ${run.agent}</span>${badge(run.status)}</div>`
        : heading(`${run.set} / ${run.agent}`, badge(run.status))}
      ${muted(`Started ${when(run.started)} by ${run.trigger}. ${c.model_calls} model calls, ${c.tool_calls} tool calls, ${c.held} held, `
        + `${c.flagged} flagged, ${c.refused} refused. ${c.prompt_tokens} tokens in, ${c.completion_tokens} out.`)}
      ${alertBox(run.error)}
      <div class="card bg-base-100 shadow-sm my-4"><div class="card-body py-3">
        ${events.map((event) => eventView(event, this.set, pending))}
      </div></div>
      ${live ? html`
        <form class="card bg-base-100 shadow-sm" @submit=${(event) => this.send(event)}><div class="card-body">
          <textarea class="textarea w-full h-28" name="message" placeholder="A follow-up message to the same agent" required></textarea>
          ${alertBox(this.sendError)}
          <div><button class="btn btn-primary" type="submit">Send</button></div>
        </div></form>` : ""}`;
  }
}
customElements.define("harness-run", Run);
