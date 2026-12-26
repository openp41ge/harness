// The runs going on, and those ended in the last few minutes, in a column; one opens in the next
// column as a conversation (#runs/<set>/<run>). The harness keeps nothing of them after that (the user's
// rule, 2026-12-24): each agent's record goes to its business (record_to).
import { html } from "lit";
import { Page, alertBox, api } from "./base.js";
import { ColumnPage, badge, block, field, fold, group, heading, item, muted, runBadges, verdictTable, when } from "./parts.js";
import { markdown } from "./markdown-view.js";

class Runs extends ColumnPage {
  load() { return api("/api/runs"); }
  refreshEvery() { return 5000; }
  title() { return "Runs"; }
  base() { return "runs"; }

  rows({ runs, past = [], log_days: days }) {
    const [, runId] = this.path;
    const row = (run) => item(`runs/${run.set}/${run.id}`, run.id === runId, `${run.set} / ${run.agent}`,
      `${when(run.started)} · ${run.trigger} · ${run.counts.tool_calls} tools`, runBadges(run));
    // Runs held now, with their conversations; before them, the run log's who, what and when
    // (harness/runlog.py; the user's choice, 2026-12-26).
    return html`
      ${runs.length ? runs.map(row) : html`<div class="px-3">${muted("None going on or just ended. Agents run on their triggers.")}</div>`}
      ${past.length ? html`${group(`Earlier · the last ${days} days`)}${past.map(row)}` : ""}`;
  }

  levels() {
    const [setName, runId, sub, index] = this.path;
    if (!setName || !runId) return [];
    const hash = `runs/${setName}/${runId}`;
    const open = sub === "review" ? index : "";
    return [{ hash, title: "Run", width: "w-[56rem]",
      body: html`<harness-run .set=${setName} .run=${runId} .inPanel=${true} .base=${hash} .review=${open} .gone=${"runs"}></harness-run>` },
    ...(open ? [reviewColumn(hash, setName, runId, open, "runs")] : [])];
  }
}
customElements.define("harness-runs", Runs);

// A run reads as a conversation (the user's choice, 2026-12-25): messages to the agent on the
// right in a bubble, the agent's words laid out as Markdown across the chat (2026-12-26), its thinking a card of its own to open, and the run's own notes in
// the middle. Whatever the agent sends goes through a gate, the review's card: a tool call or
// reply is shown posted under its gate only once the review (or the administrator) let it through.

/** What started a run, as words after "started": its trigger's name says it for most. */
const startedBy = (trigger) => (trigger === "by hand" ? "by hand, from the panel" : trigger === "schedule" ? "by its schedule"
  : trigger === "held during a deploy" ? "after a deploy" : `by ${trigger}`);

/** What the agent's config left out of the record: only its length was kept. */
function notKept(event, field, label) {
  const gone = (event.not_kept ?? []).find((item) => item.field === field);
  return gone ? html`<div class="text-xs opacity-70 italic">${label} not kept (${gone.characters.toLocaleString()} characters).</div>` : "";
}

const words = (text) => html`<div class="whitespace-pre-wrap break-words text-sm">${text}</div>`;
const code = (value) => html`<pre class="whitespace-pre-wrap break-words text-xs font-mono bg-base-300/60 rounded p-2 mt-1 max-h-72 overflow-auto">${value}</pre>`;
const args = (value) => code(typeof value === "string" ? value : JSON.stringify(value, null, 2));

/**
 * A message to the agent: the only bubble (the user's choice, 2026-12-26), on the right, with no
 * tail and a smaller corner at its bottom right.
 */
const toAgent = (at, body) => html`
  <div class="my-3 flex flex-col items-end">
    <div class="text-xs opacity-70 mb-1">To the agent <time class="ml-1">${when(at)}</time></div>
    <div class="max-w-[85%] rounded-2xl rounded-br-sm bg-info text-info-content px-4 py-2">${body}</div>
  </div>`;

/** The agent's side, and its tools': laid out in the chat itself, full width, with no bubble. */
const fromAgent = (who, at, body, tone = "") => html`
  <div class="my-3 w-full ${tone}">
    <div class="text-xs opacity-70 mb-1">${who} <time class="ml-1">${when(at)}</time></div>
    <div>${body}</div>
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
// What came into the agent (the user's rule, 2026-12-26: everything in and out is reviewed).
const resultSays = {
  allow: "Allowed: the agent reads it.",
  flag: "Suspicious: the agent still reads it, and every review after this is told.",
  hold: "Held: kept from the agent until you decide.",
};

/**
 * The review's row, a gate between what the agent sent and its being posted, full width. Choosing
 * it opens the review in the next column (the user's choice, 2026-12-26): each policy's verdict,
 * and what was reviewed. `hash` is that column's address; a refusal has nothing to open.
 */
function gate(at, what, decision, review, hash = "", open = false, extra = "", says = gateSays) {
  const fine = review?.filter((v) => v.violation === false).length ?? 0;
  const body = html`
    <span class="min-w-0 flex-1">
      <span class="flex flex-wrap items-center gap-2 text-sm"><span class="font-semibold">Review</span><span class="opacity-70">${what}</span></span>
      <span class="block text-xs mt-0.5 ${decision === "allow" ? "" : decision === "flag" ? "text-warning" : "text-error"}">${says[decision] ?? decision}
        ${review?.length ? html`<span class="opacity-70">${fine} of ${review.length} policies found nothing.</span>` : ""}
        <time class="opacity-60 ml-1">${when(at)}</time></span>
      ${extra}
    </span>
    ${badge(decision)}
    ${hash ? html`<span class="text-base-content/40" aria-hidden="true">›</span>` : ""}`;
  // A flag or a hold stands out: a solid border and a tinted card, not only a dashed one.
  const loud = decision !== "allow";
  const shape = `my-3 flex w-full items-center gap-3 rounded-box border-2 ${loud ? "" : "border-dashed"} ${gateTones[decision] ?? "border-base-300"} px-4 py-3`;
  const fill = !loud ? "bg-base-100" : decision === "flag" ? "bg-warning/10" : "bg-error/10";
  return hash
    ? html`<a class="${shape} ${open ? "bg-base-300" : `${fill} hover:bg-base-300/60`}" href="#${hash}" aria-current=${open ? "true" : "false"}>${body}</a>`
    : html`<div class="${shape} ${fill}">${body}</div>`;
}

/** Where a tool server with egress connected (harness/egress.py), and how much moved. */
const size = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
const netList = (connections) => html`<ul class="text-xs font-mono mt-1 space-y-0.5">${connections.map((c) => html`<li>
  ${c.allowed ? html`${c.host}:${c.port} <span class="opacity-60">· sent ${size(c.up)}, received ${size(c.down)}</span>`
    : html`<span class="text-error">${c.host}:${c.port} · refused: ${c.reason}</span>`}</li>`)}</ul>`;

/** A tool call posted to its tool server, once through the gate. */
const posted = (call, at) => fromAgent(html`Posted to <span class="font-mono">${call.tool}</span> (${call.kind})`, at,
  call.arguments == null ? notKept(call, "arguments", "Arguments") : args(call.arguments));

function conversation(events, setName, pending, base, openReview) {
  const calls = new Map(events.filter((e) => e.type === "tool_call").map((e) => [e.id, e]));
  const helds = new Map(events.filter((e) => e.type === "held").map((e) => [e.approval, e]));
  const review = (index) => (base ? [`${base}/review/${index}`, String(index) === openReview] : ["", false]);
  return events.map((event, index) => {
    switch (event.type) {
      case "started":
        return note(event.at, html`
          <div>Run started ${startedBy(event.trigger)} · model ${event.model}</div>
          <div class="w-full max-w-xl text-left">${fold(`${event.tools.length} tools, ${event.policies.length} policies, the system prompt`, html`
            <div class="text-xs mb-1">Tools: ${event.tools.join(", ") || "none"}</div>
            <div class="text-xs mb-1">Policies: ${event.policies.join(", ")}</div>${block(event.system)}`, false, "bg-base-100")}</div>`);
      case "user":
        return toAgent(event.at, event.content == null ? notKept(event, "content", "Message") : words(event.content));
      case "model": {
        const usage = `${event.usage.prompt_tokens ?? "?"} in, ${event.usage.completion_tokens ?? "?"} out`;
        const thinking = event.reasoning
          ? html`<div class="w-full my-1">${fold(html`<span class="opacity-80">Thinking</span>`, markdown(event.reasoning), false, "bg-base-100")}</div>`
          : notKept(event, "reasoning", "Thinking");
        const said = event.content ? markdown(event.content) : notKept(event, "content", "What it said");
        const sent = event.tool_calls.length
          ? html`${said}${event.tool_calls.map((call) => html`
              <div class="text-sm mt-2">Sent a tool call: <span class="font-mono">${call.name.replace("__", ".")}</span></div>${args(call.arguments)}`)}`
          : html`<div class="text-sm opacity-70">Sent a reply, for review.</div>`;
        return html`${thinking}${fromAgent(html`Agent <span class="opacity-60">· ${usage}</span>`, event.at, sent)}`;
      }
      case "tool_call":
        return html`${gate(event.at, html`of <span class="font-mono">${event.tool}</span>`, event.decision, event.review, ...review(index))}
          ${event.decision === "hold" ? "" : posted(event, event.at)}`;
      case "held": {
        const waiting = pending.find((a) => a.id === event.approval);
        return waiting ? html`<div class="w-full -mt-2 mb-3 px-4">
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
      case "result_review":
        return gate(event.at, html`of what <span class="font-mono">${event.tool}</span> returned`, event.decision, event.review, ...review(index), "", resultSays);
      case "connections_review":
        return gate(event.at, html`of what <span class="font-mono">${event.tool}</span> connected to`, event.decision, event.review, ...review(index));
      case "tool_result": {
        const call = calls.get(event.id);
        const reached = !("connections" in event) ? ""
          : event.connections == null ? notKept(event, "connections", "Connections")
            : html`<div class="mt-2 text-xs opacity-80">${event.connections.length ? `Connected to ${event.connections.length} while it ran:` : "Connected to nothing while it ran."}</div>
              ${netList(event.connections)}${event.connections_between_calls?.length
                ? html`<div class="mt-2 text-xs text-warning">Opened between calls:</div>${netList(event.connections_between_calls)}` : ""}`;
        // A tool's own output, not the AI's: shown as it came, as text.
        return fromAgent(html`<span class="font-mono">${call?.tool ?? "Tool"}</span> returned${event.error ? " an error" : ""}`, event.at,
          html`${event.content == null ? notKept(event, "content", "Result")
            : event.content.length > 600 ? fold(`${event.content.length.toLocaleString()} characters`, code(event.content), false, "bg-base-100") : code(event.content)}${reached}`,
          event.error ? "text-error" : "");
      }
      case "reply":
        return html`${gate(event.at, "of the reply", event.decision, event.review, ...review(index))}
          ${fromAgent(html`Agent replied${event.decision === "allow" ? "" : html` <span class="text-warning">· flagged by its review</span>`}`, event.at,
            event.content == null ? notKept(event, "content", "Reply") : markdown(event.content))}`;
      case "refused":
        return gate(event.at, html`of <span class="font-mono">${event.tool}</span>`, "refused", null, "", false, html`<span class="block text-xs text-error mt-1">${event.reason}</span>`);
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
  // base: the run's own column's address, for its reviews' columns after it; review: the one open.
  // gone: where to go once the run isn't held any more (the user's choice, 2026-12-26).
  static properties = { set: {}, run: {}, inPanel: {}, base: {}, review: {}, gone: {} };

  constructor() {
    super();
    this.inPanel = false;
  }

  async load() {
    const [record, { pending }] = await Promise.all([api(`/api/sets/${this.set}/runs/${this.run}`), api("/api/approvals")]);
    return { ...record, pending };
  }

  refreshEvery() { return this.data?.live ? 3000 : 0; }

  /** A run from the run log: its who, what and when, as its conversation isn't kept. */
  past(run) {
    const c = run.counts;
    return html`
      <div class="flex flex-wrap items-center gap-3 mb-2"><span class="font-semibold">${run.set} / ${run.agent}</span>${runBadges(run)}</div>
      ${muted(`Started ${when(run.started)} ${startedBy(run.trigger)}${run.finished ? `, ended ${when(run.finished)}` : ""}. Model ${run.model || "not known"}.`)}
      ${field("Counts", `${c.model_calls} model calls, ${c.tool_calls} tool calls, ${c.held} held, ${c.flagged} flagged, ${c.refused} refused. `
        + `${c.prompt_tokens} tokens in, ${c.completion_tokens} out.`)}
      ${run.approvals.length ? field("Held for approval", html`<ul class="text-sm space-y-1 mt-1">${run.approvals.map((a) => html`
        <li>${badge(a.status)} ${a.kind} held <time>${when(a.held)}</time> by ${a.policies.join(", ") || "its review"}${a.by ? `, decided by ${a.by}` : ""}${a.decided ? html` <time>${when(a.decided)}</time>` : ""}</li>`)}</ul>`) : ""}
      <div role="note" class="alert alert-soft my-4 text-sm">This run has ended, and the harness keeps only its who, what and when.
        What it read and said is in its business's own record.</div>`;
  }

  // (Nothing to send it: a run comes from its trigger, never a prompt; the user's choice, 2026-12-25.)
  view({ run, events, pending, past }) {
    if (past) return this.past(run);
    const c = run.counts;
    const found = c.held + c.flagged;
    return html`
      ${this.inPanel
        ? html`<div class="flex flex-wrap items-center gap-3 mb-2"><span class="font-semibold">${run.set} / ${run.agent}</span>${badge(run.status)}</div>`
        : heading(`${run.set} / ${run.agent}`, badge(run.status))}
      ${muted(`Started ${when(run.started)} ${startedBy(run.trigger)}. ${c.model_calls} model calls, ${c.tool_calls} tool calls, ${c.held} held, `
        + `${c.flagged} flagged, ${c.refused} refused. ${c.prompt_tokens} tokens in, ${c.completion_tokens} out.`)}
      ${alertBox(run.error)}
      ${found ? html`<div role="alert" class="alert ${c.held ? "alert-error" : "alert-warning"} alert-soft my-3 text-sm">
        Its reviews found something: ${[c.held && `${c.held} held for approval`, c.flagged && `${c.flagged} flagged`].filter(Boolean).join(", ")}.
        Look for the ${c.held ? "red and orange" : "orange"} cards below.</div>` : ""}
      <div class="my-4 rounded-box border border-base-300 bg-base-200 px-4 py-3">
        ${conversation(events, this.set, pending, this.base, this.review)}
      </div>`;
  }
}
customElements.define("harness-run", Run);

// A review, in a column of its own after its run's (#…/review/<n>, n the event's place in the run,
// which only grows): what was reviewed, and each policy's verdict (the user's choice, 2026-12-26).
const what = { tool_call: "A tool call, before it ran", connections_review: "What a tool call connected to, after it ran, before the agent saw its result",
  result_review: "What a tool returned, before the agent read it", reply: "The agent's reply" };

class Review extends Page {
  static properties = { set: {}, run: {}, index: {}, gone: {} };

  load() { return api(`/api/sets/${this.set}/runs/${this.run}`); }
  refreshEvery() { return this.data?.live ? 3000 : 0; }

  view({ events }) {
    const event = events[Number(this.index)];
    if (!event?.review) return muted("That review isn't in this run.");
    const call = ["connections_review", "result_review"].includes(event.type) ? events.find((e) => e.type === "tool_call" && e.id === event.id) : null;
    const result = event.type === "result_review" ? events.find((e) => e.type === "tool_result" && e.id === event.id) : null;
    const fine = event.review.filter((v) => v.violation === false).length;
    return html`
      <div class="flex flex-wrap items-center gap-2">${badge(event.decision)}
        <span class="text-sm">${(event.type === "result_review" ? resultSays : gateSays)[event.decision] ?? event.decision}</span></div>
      ${field("What was reviewed", what[event.type] ?? event.type)}
      ${event.tool ? field("Tool", html`<span class="font-mono">${event.tool}</span>${event.kind ? ` (${event.kind})` : ""}`) : ""}
      ${event.type === "tool_call" ? field("Arguments", event.arguments == null ? notKept(event, "arguments", "Arguments") : args(event.arguments)) : ""}
      ${call ? field("Its arguments", call.arguments == null ? notKept(call, "arguments", "Arguments") : args(call.arguments)) : ""}
      ${event.type === "connections_review" ? field("Connections", event.connections == null ? notKept(event, "connections", "Connections")
        : event.connections.length ? netList(event.connections) : "None: the relay couldn't say.") : ""}
      ${result ? field("What it returned", result.content == null ? notKept(result, "content", "Result") : code(result.content)) : ""}
      ${event.type === "reply" ? field("The reply", event.content == null ? notKept(event, "content", "Reply") : markdown(event.content)) : ""}
      ${field(`Each policy's verdict · ${fine} of ${event.review.length} found nothing`, html`<div class="mt-1">${verdictTable(event.review)}</div>`)}
      <div class="text-xs opacity-60 mt-4">Reviewed <time>${when(event.at)}</time>.</div>`;
  }
}
customElements.define("harness-review", Review);

/** The review's column, for a section whose address goes on past a run's with review/<n>. */
export const reviewColumn = (runHash, set, run, index, gone) =>
  ({ hash: `${runHash}/review/${index}`, title: "Review", width: "w-[44rem]", body: html`<harness-review .set=${set} .run=${run} .index=${index} .gone=${gone}></harness-review>` });
