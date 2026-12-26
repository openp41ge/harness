// The runs going on, and those ended in the last few minutes, in a column; one opens in the next
// column as a conversation (#runs/<set>/<run>). The harness keeps nothing of them after that (the user's
// rule, 2026-12-24): each agent's record goes to its business (record_to).
import { html } from "lit";
import { Page, alertBox, api } from "./base.js";
import { ColumnPage, badge, block, fold, heading, item, muted, verdictTable, when } from "./parts.js";

class Runs extends ColumnPage {
  load() { return api("/api/runs"); }
  refreshEvery() { return 5000; }
  title() { return "Runs"; }
  base() { return "runs"; }

  rows({ runs }) {
    const [, runId] = this.path;
    return runs.length ? runs.map((run) => item(`runs/${run.set}/${run.id}`, run.id === runId, `${run.set} / ${run.agent}`,
      `${when(run.started)} · ${run.trigger} · ${run.counts.tool_calls} tools, ${run.counts.held} held`, badge(run.status)))
      : html`<div class="px-3">${muted("No runs going on or just ended. Agents run on their schedules; each run's record is kept by its business, not here.")}</div>`;
  }

  levels() {
    const [setName, runId] = this.path;
    return setName && runId ? [{ hash: `runs/${setName}/${runId}`, title: "Run", width: "w-[56rem]",
      body: html`<harness-run .set=${setName} .run=${runId} .inPanel=${true}></harness-run>` }] : [];
  }
}
customElements.define("harness-runs", Runs);

// A run reads as a conversation (the user's choice, 2026-12-25): messages to the agent on the
// right, the agent on the left, its thinking a card of its own to open, and the run's own notes in
// the middle. Whatever the agent sends goes through a gate, the review's card: a tool call or
// reply is shown posted under its gate only once the review (or the administrator) let it through.

/** What the agent's config left out of the record: only its length was kept. */
function notKept(event, field, label) {
  const gone = (event.not_kept ?? []).find((item) => item.field === field);
  return gone ? html`<div class="text-xs opacity-70 italic">${label} not kept (${gone.characters.toLocaleString()} characters).</div>` : "";
}

const words = (text) => html`<div class="whitespace-pre-wrap break-words text-sm">${text}</div>`;
const code = (value) => html`<pre class="whitespace-pre-wrap break-words text-xs font-mono bg-base-300/60 rounded p-2 mt-1 max-h-72 overflow-auto">${value}</pre>`;
const args = (value) => code(typeof value === "string" ? value : JSON.stringify(value, null, 2));

/** A message in the conversation: side "end" is to the agent, "start" from it or its tools. */
const bubble = (side, who, at, body, tone = "") => html`
  <div class="chat ${side === "end" ? "chat-end" : "chat-start"}">
    <div class="chat-header text-xs opacity-70 mb-1">${who} <time class="ml-1">${when(at)}</time></div>
    <div class="chat-bubble ${tone} max-w-[85%]">${body}</div>
  </div>`;

/** The run's own notes: started, ended, errors. */
const note = (at, body, tone = "text-base-content/60") => html`
  <div class="flex flex-col items-center text-center my-3 text-xs ${tone}">
    <div>${body}</div><time class="opacity-70">${when(at)}</time>
  </div>`;

// Written out in full so Tailwind keeps them (see app.css).
const gateTones = { allow: "border-success", flag: "border-warning", hold: "border-error", refused: "border-error" };
const gateSays = {
  allow: "Allowed: posted.",
  flag: "Flagged: posted, and marked for you to look at.",
  hold: "Held: waits for your approval before it's posted.",
  refused: "Refused: not posted.",
};

/** The review's card, a gate between what the agent sent and its being posted. */
function gate(at, what, decision, review, extra = "") {
  const fine = review?.filter((v) => v.violation === false).length ?? 0;
  return html`
    <div class="mx-auto my-3 w-[92%] rounded-box border-2 border-dashed ${gateTones[decision] ?? "border-base-300"} bg-base-200/60 px-4 py-3">
      <div class="flex flex-wrap items-center gap-2 text-sm">
        <span class="font-semibold">Review</span><span class="opacity-70">${what}</span>
        <span class="ml-auto">${badge(decision)}</span>
      </div>
      <div class="text-xs mt-1">${gateSays[decision] ?? decision}
        ${review?.length ? html`<span class="opacity-70">${fine} of ${review.length} policies found nothing.</span>` : ""}</div>
      ${review ? fold("Each policy's verdict", verdictTable(review), decision !== "allow") : ""}
      ${extra}
      <div class="text-right text-xs opacity-60"><time>${when(at)}</time></div>
    </div>`;
}

/** Where a tool server with egress connected (harness/egress.py), and how much moved. */
const size = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
const netList = (connections) => html`<ul class="text-xs font-mono mt-1 space-y-0.5">${connections.map((c) => html`<li>
  ${c.allowed ? html`${c.host}:${c.port} <span class="opacity-60">· sent ${size(c.up)}, received ${size(c.down)}</span>`
    : html`<span class="text-error">${c.host}:${c.port} · refused: ${c.reason}</span>`}</li>`)}</ul>`;

/** A tool call posted to its tool server, once through the gate. */
const posted = (call, at) => bubble("start", html`Posted to <span class="font-mono">${call.tool}</span> (${call.kind})`, at,
  call.arguments == null ? notKept(call, "arguments", "Arguments") : args(call.arguments), "chat-bubble-neutral");

function conversation(events, setName, pending) {
  const calls = new Map(events.filter((e) => e.type === "tool_call").map((e) => [e.id, e]));
  const helds = new Map(events.filter((e) => e.type === "held").map((e) => [e.approval, e]));
  return events.map((event) => {
    switch (event.type) {
      case "started":
        return note(event.at, html`
          <div>Run started by ${event.trigger} · model ${event.model}</div>
          <div class="w-full max-w-xl text-left">${fold(`${event.tools.length} tools, ${event.policies.length} policies, the system prompt`, html`
            <div class="text-xs mb-1">Tools: ${event.tools.join(", ") || "none"}</div>
            <div class="text-xs mb-1">Policies: ${event.policies.join(", ")}</div>${block(event.system)}`)}</div>`);
      case "user":
        return bubble("end", "To the agent", event.at, event.content == null ? notKept(event, "content", "Message") : words(event.content), "chat-bubble-info");
      case "model": {
        const usage = `${event.usage.prompt_tokens ?? "?"} in, ${event.usage.completion_tokens ?? "?"} out`;
        const thinking = event.reasoning
          ? html`<div class="w-[85%] my-1">${fold(html`<span class="opacity-80">Thinking</span>`, words(event.reasoning))}</div>`
          : notKept(event, "reasoning", "Thinking");
        const sent = event.tool_calls.length
          ? html`${event.content ? words(event.content) : ""}${event.tool_calls.map((call) => html`
              <div class="text-sm mt-1">Sent a tool call: <span class="font-mono">${call.name.replace("__", ".")}</span></div>${args(call.arguments)}`)}`
          : html`<div class="text-sm">Sent a reply, for review.</div>`;
        return html`${thinking}${bubble("start", html`Agent <span class="opacity-60">· ${usage}</span>`, event.at, sent)}`;
      }
      case "tool_call":
        return html`${gate(event.at, html`of <span class="font-mono">${event.tool}</span>`, event.decision, event.review)}
          ${event.decision === "hold" ? "" : posted(event, event.at)}`;
      case "held": {
        const waiting = pending.find((a) => a.id === event.approval);
        return waiting ? html`<div class="mx-auto w-[92%] -mt-2 mb-3 px-4">
          <harness-decide .set=${setName} .approval=${waiting.id}></harness-decide></div>` : "";
      }
      case "approval": {
        const held = helds.get(event.approval);
        const call = calls.get(held?.id);
        const approved = event.status === "approved";
        // Held after it ran, for what it connected to: approved, its result goes on to the agent.
        if (held?.withheld) return note(event.at, html`${badge(event.status)} ${event.by ? `by ${event.by}` : ""}
          · ${approved ? "its result goes on to the agent" : "its result is withheld from the agent"}`);
        return html`${note(event.at, html`${badge(event.status)} ${event.by ? `by ${event.by}` : ""}`)}
          ${approved && call ? posted(call, event.at) : ""}`;
      }
      case "connections_review":
        return gate(event.at, html`of what <span class="font-mono">${event.tool}</span> connected to`, event.decision, event.review,
          event.connections == null ? notKept(event, "connections", "Connections") : netList(event.connections));
      case "tool_result": {
        const call = calls.get(event.id);
        const reached = !("connections" in event) ? ""
          : event.connections == null ? notKept(event, "connections", "Connections")
            : html`<div class="mt-2 text-xs opacity-80">${event.connections.length ? `Connected to ${event.connections.length} while it ran:` : "Connected to nothing while it ran."}</div>
              ${netList(event.connections)}${event.connections_between_calls?.length
                ? html`<div class="mt-2 text-xs text-warning">Opened between calls:</div>${netList(event.connections_between_calls)}` : ""}`;
        return bubble("start", html`<span class="font-mono">${call?.tool ?? "Tool"}</span> returned${event.error ? " an error" : ""}`, event.at,
          html`${event.content == null ? notKept(event, "content", "Result")
            : event.content.length > 600 ? fold(`${event.content.length.toLocaleString()} characters`, words(event.content)) : words(event.content)}${reached}`,
          event.error ? "chat-bubble-error" : "chat-bubble-neutral");
      }
      case "reply":
        return html`${gate(event.at, "of the reply", event.decision, event.review)}
          ${bubble("start", "Agent replied", event.at, event.content == null ? notKept(event, "content", "Reply") : words(event.content),
            event.decision === "allow" ? "chat-bubble-success" : "chat-bubble-warning")}`;
      case "refused":
        return gate(event.at, html`of <span class="font-mono">${event.tool}</span>`, "refused", null, html`<div class="text-xs text-error mt-1">${event.reason}</div>`);
      case "step_limit":
        return note(event.at, "The agent reached its step limit.", "text-error");
      case "error":
        return note(event.at, html`Error: ${event.message}`, "text-error");
      case "ended":
        return note(event.at, html`Run ended ${badge(event.status)}`);
      default:
        return note(event.at, event.type);
    }
  });
}

class Run extends Page {
  static properties = { set: {}, run: {}, inPanel: {} };

  constructor() {
    super();
    this.inPanel = false;
  }

  async load() {
    const [record, { pending }] = await Promise.all([api(`/api/sets/${this.set}/runs/${this.run}`), api("/api/approvals")]);
    return { ...record, pending };
  }

  refreshEvery() { return this.data?.live ? 3000 : 0; }

  // (Nothing to send it: a run comes from its trigger, never a prompt; the user's choice, 2026-12-25.)
  view({ run, events, pending }) {
    const c = run.counts;
    return html`
      ${this.inPanel
        ? html`<div class="flex flex-wrap items-center gap-3 mb-2"><span class="font-semibold">${run.set} / ${run.agent}</span>${badge(run.status)}</div>`
        : heading(`${run.set} / ${run.agent}`, badge(run.status))}
      ${muted(`Started ${when(run.started)} by ${run.trigger}. ${c.model_calls} model calls, ${c.tool_calls} tool calls, ${c.held} held, `
        + `${c.flagged} flagged, ${c.refused} refused. ${c.prompt_tokens} tokens in, ${c.completion_tokens} out.`)}
      ${alertBox(run.error)}
      <div class="card bg-base-100 shadow-sm my-4"><div class="card-body py-3">
        ${conversation(events, this.set, pending)}
      </div></div>`;
  }
}
customElements.define("harness-run", Run);
