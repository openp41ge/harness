// Agents, by credential set: make a new one, or change one.
import { html } from "lit";
import { keyed } from "lit/directives/keyed.js";
import { Page, alertBox, api, changed } from "./base.js";
import { heading, muted } from "./parts.js";

// The form opens in a drawer on the right (the user's choice, 2026-12-23), at #agent (new) or
// #agent/<set>/<id> (edit), over the list; closing it goes back to #agents.
class Agents extends Page {
  static properties = { editing: {}, set: {}, agent: {} };

  constructor() {
    super();
    this.editing = false;
    this.onKey = (event) => { if (event.key === "Escape" && this.editing) location.hash = "agents"; };
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("keydown", this.onKey);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("keydown", this.onKey);
  }

  load() { return api("/api/overview"); }

  view({ sets }) {
    return html`
      <div class="drawer drawer-end">
        <input id="agent-drawer" type="checkbox" class="drawer-toggle" .checked=${this.editing}
          @change=${(event) => { if (!event.target.checked) location.hash = "agents"; }}>
        <div class="drawer-content">
          ${heading("Agents", html`<a class="btn btn-sm" href="#agent">New agent</a>`)}
          ${sets.map((set) => html`
            <h2 class="text-lg font-semibold mt-6 mb-3">${set.name} <span class="text-sm font-normal text-base-content/60">${set.description}</span></h2>
            ${set.agents.length
              ? html`<div class="flex flex-col gap-3">${set.agents.map((agent) => agentRow(set, agent, this.editing && this.set === set.name && this.agent === agent.id))}</div>`
              : muted("No agents in this set yet.")}`)}
        </div>
        <div class="drawer-side z-40">
          <label for="agent-drawer" aria-label="Close" class="drawer-overlay"></label>
          <div class="bg-base-100 min-h-full w-full max-w-2xl p-6">
            ${this.editing ? keyed(`${this.set}/${this.agent}`, html`<harness-agent-form .set=${this.set} .agent=${this.agent}></harness-agent-form>`) : ""}
          </div>
        </div>
      </div>`;
  }
}
customElements.define("harness-agents", Agents);

// One agent, the page's whole width: what it is, what it may use, and when it runs. Runs start only
// on schedule (the user's choice, 2026-12-23: no ad hoc runs from the panel).
function agentRow(set, agent, open) {
  return html`
    <div class="card card-border bg-base-100 ${open ? "border-primary" : "border-base-300"}">
      <div class="card-body py-4 flex-row flex-wrap items-center gap-x-8 gap-y-2">
        <div class="min-w-56">
          <div class="font-semibold">${agent.name}</div>
          <div class="text-sm text-base-content/60">${agent.id} · ${agent.model}</div>
        </div>
        <div class="text-sm flex-1 min-w-64">
          <div>Tools: ${agent.tools.join(", ") || "none"}</div>
          <div class="text-base-content/60">Extra policies: ${agent.policies.join(", ") || "none"}</div>
        </div>
        <div class="text-sm min-w-48">
          ${agent.schedule ? html`<div>Runs at <code>${agent.schedule.cron}</code></div><div class="text-base-content/60">${set.timezone}</div>`
            : html`<div class="text-base-content/60">No schedule: it doesn't run.</div>`}
        </div>
        <a class="btn btn-sm" href="#agent/${set.name}/${agent.id}">Edit</a>
      </div>
    </div>`;
}

// A new agent, or changes to one. Each save is committed to the config's git history.
class AgentForm extends Page {
  static properties = { set: {}, agent: {}, chosenSet: { state: true }, saveError: { state: true } };

  constructor() {
    super();
    this.chosenSet = "";
    this.saveError = "";
  }

  async load() {
    const [overview, models] = await Promise.all([api("/api/overview"), api("/api/models").then((r) => r.models, () => [])]);
    this.chosenSet = this.set || overview.sets[0]?.name || "";
    return { ...overview, models };
  }

  existing() {
    return this.set && this.agent ? this.data.sets.find((s) => s.name === this.set)?.agents.find((a) => a.id === this.agent) : null;
  }

  async save(event) {
    event.preventDefault();
    const form = new FormData(event.target);
    const existing = this.existing();
    const id = existing ? existing.id : String(form.get("id"));
    const cron = String(form.get("cron")).trim();
    const body = {
      name: String(form.get("name")) || id,
      model: String(form.get("model")),
      instructions: String(form.get("instructions")),
      tools: form.getAll("tools").map(String),
      policies: form.getAll("policies").map(String),
      schedule: cron ? { cron, message: String(form.get("scheduleMessage")) } : null,
      max_steps: Number(form.get("maxSteps")),
      idle_seconds: Number(form.get("idle")),
    };
    try {
      await api(`/api/sets/${this.chosenSet}/agents/${id}`, "PUT", body);
      changed();
      location.hash = "agents";
    } catch (caught) {
      this.saveError = caught.message;
    }
  }

  view({ sets, policies, models }) {
    const existing = this.existing();
    const set = sets.find((s) => s.name === this.chosenSet);
    const field = (label, control, hint = "") => html`
      <fieldset class="fieldset">
        <legend class="fieldset-legend">${label}</legend>
        ${control}
        ${hint ? html`<p class="label whitespace-normal">${hint}</p>` : ""}
      </fieldset>`;
    return html`
      <div class="flex items-center gap-3 mb-2">
        <h2 class="text-xl font-bold flex-1">${existing ? `Edit ${existing.name}` : "New agent"}</h2>
        <a class="btn btn-sm btn-circle btn-ghost" href="#agents" aria-label="Close">✕</a>
      </div>
      <form @submit=${(event) => this.save(event)}><div class="flex flex-col">
        ${field("Credential set", html`
          <select class="select w-full" ?disabled=${!!existing} @change=${(event) => { this.chosenSet = event.target.value; }}>
            ${sets.map((s) => html`<option value=${s.name} ?selected=${s.name === this.chosenSet}>${s.name}</option>`)}
          </select>`, "An agent uses only its set's tool servers and credentials.")}
        <div class="grid gap-x-4 sm:grid-cols-2">
          ${field("Id", html`<input class="input w-full" name="id" type="text" .value=${this.agent || ""} ?disabled=${!!existing}
            placeholder="lower-case-with-dashes" pattern="[a-z][a-z0-9\\-]{0,39}" required>`)}
          ${field("Name", html`<input class="input w-full" name="name" type="text" .value=${existing?.name || ""}>`)}
        </div>
        ${field("Model", html`
          <input class="input w-full" name="model" type="text" list="models" .value=${existing?.model || models[0] || ""} required>
          <datalist id="models">${models.map((m) => html`<option value=${m}></option>`)}</datalist>`)}
        ${field("Instructions", html`<textarea class="textarea w-full h-40" name="instructions" .value=${existing?.instructions || ""}></textarea>`)}
        ${field("Tool servers", set?.tool_servers.length
          ? html`<div class="flex flex-col gap-2">${set.tool_servers.map((t) => html`
              <label class="label text-base-content">
                <input class="checkbox checkbox-sm" type="checkbox" name="tools" value=${t.name} ?checked=${existing?.tools.includes(t.name)}>
                ${t.name} <span class="text-base-content/60">(${Object.entries(t.tools).map(([n, k]) => `${n}: ${k}`).join(", ")})</span>
              </label>`)}</div>`
          : muted("This set has no tool servers."))}
        ${field("Policies", html`<div class="flex flex-col gap-2">${policies.map((p) => html`
          <label class="label text-base-content">
            <input class="checkbox checkbox-sm" type="checkbox" name="policies" value=${p.id}
              ?checked=${p.base || existing?.policies.includes(p.id)} ?disabled=${p.base}>
            ${p.id} <span class="text-base-content/60">(${p.severity}${p.base ? ", always on" : ""})</span>
          </label>`)}</div>`)}
        <div class="grid gap-x-4 sm:grid-cols-2">
          ${field("Schedule (cron, in the set's time zone)", html`<input class="input w-full" name="cron" type="text"
            .value=${existing?.schedule?.cron || ""} placeholder="e.g. 0 4 * * *">`, "Blank: no schedule.")}
          ${field("Most steps per message", html`<input class="input w-full" name="maxSteps" type="number" min="1" max="200" .value=${String(existing?.max_steps ?? 12)}>`)}
        </div>
        ${field("Message it starts with on schedule", html`<textarea class="textarea w-full h-24" name="scheduleMessage" .value=${existing?.schedule?.message || ""}></textarea>`)}
        ${field("Seconds to wait for a follow-up", html`<input class="input w-full max-w-xs" name="idle" type="number" min="0" max="3600" .value=${String(existing?.idle_seconds ?? 300)}>`)}
        ${alertBox(this.saveError)}
        <div class="flex flex-wrap items-center gap-3 mt-4">
          <button class="btn btn-primary" type="submit">Save</button>
          <a class="btn btn-ghost" href="#agents">Cancel</a>
          <span class="text-sm text-base-content/60">Each save is committed to the config's git history.</span>
        </div>
      </div></form>`;
  }
}
customElements.define("harness-agent-form", AgentForm);
