// The harness's admin panel: signing in, the header, and which view the address shows.
import { html } from "lit";
import { keyed } from "lit/directives/keyed.js";
import { Light, alertBox, api } from "./base.js";
import { FADE_OUT, badge, column, item, stillMotion } from "./parts.js";
import "./runs.js";
import "./agents.js";
import "./policies.js";
import "./sets.js";

const links = [["runs", "Runs"], ["agents", "Agents"], ["policies", "Policies"], ["sets", "Sets"]];

// The panel is columns, as SmartDoc's and SmartSpec's home (the user's choice, 2026-12-25): the
// first lists its sections, choosing one slides in its column, and choosing a row there slides in
// the next (parts.js). The first part of the address is the section; the rest says which columns
// are open, so each can be linked to and Back closes the last.
const here = (view) => (links.some(([v]) => v === view) ? view : "runs");

function route() {
  const path = (location.hash.slice(1) || "runs").split("/").map(decodeURIComponent);
  // The address a run had before runs opened in panels.
  return path[0] === "run" ? ["runs", ...path.slice(1)] : path;
}

// (display: contents, so each section's column sits in the row of columns itself.)
function viewFor([view, ...rest]) {
  switch (here(view)) {
    case "agents": return html`<harness-agents class="contents" .path=${rest}></harness-agents>`;
    case "policies": return html`<harness-policies class="contents" .path=${rest}></harness-policies>`;
    case "sets": return html`<harness-sets class="contents" .path=${rest}></harness-sets>`;
    default: return html`<harness-runs class="contents" .path=${view === "runs" ? rest : []}></harness-runs>`;
  }
}

const about = {
  runs: "Going on, or just ended",
  agents: "By credential set",
  policies: "What the reviewer checks",
  sets: "Credential sets and their tokens",
};

class App extends Light {
  // stopped: how many runs a review stopped in the last day, marked on Runs.
  static properties = { state: { state: true }, path: { state: true }, stopped: { state: true }, failure: { state: true } };

  constructor() {
    super();
    this.state = "loading"; // loading, setup, sign-in or in
    this.path = route();
    this.stopped = 0;
    this.failure = "";
    // Another section: the one shown fades out first, then the new one slides in.
    this.going = false;
    this.onHash = () => {
      this.countHeld();
      const next = route();
      clearTimeout(this.goingTimer);
      if (here(next[0]) === here(this.path[0]) || stillMotion()) {
        this.going = false;
        this.path = next;
        return;
      }
      this.going = true;
      this.chosen = here(next[0]);
      this.requestUpdate();
      this.goingTimer = setTimeout(() => { this.going = false; this.path = route(); }, FADE_OUT);
    };
    this.onSignedOut = () => { this.state = "sign-in"; };
    this.onChanged = () => this.countHeld();
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("hashchange", this.onHash);
    window.addEventListener("harness-signed-out", this.onSignedOut);
    window.addEventListener("harness-changed", this.onChanged);
    this.start();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("hashchange", this.onHash);
    window.removeEventListener("harness-signed-out", this.onSignedOut);
    window.removeEventListener("harness-changed", this.onChanged);
  }

  async start() {
    try {
      const state = await api("/auth/state");
      this.state = state.signed_in ? "in" : state.setup_needed ? "setup" : "sign-in";
      if (this.state === "in") this.countHeld();
    } catch (caught) {
      this.failure = caught.message;
    }
  }

  async countHeld() {
    try {
      const { runs, past = [] } = await api("/api/runs");
      const day = Date.now() - 24 * 3600 * 1000;
      this.stopped = [...runs, ...past].filter((run) => run.status === "stopped" && new Date(run.started).getTime() > day).length;
    } catch { /* the view shows its own error */ }
  }

  async signIn(event) {
    event.preventDefault();
    const form = event.target;
    try {
      if (this.state === "setup") await api("/auth/setup", "POST", { code: form.code.value, password: form.password.value });
      else await api("/auth/login", "POST", { password: form.password.value });
      this.failure = "";
      this.path = route();
      this.state = "in";
      this.countHeld();
    } catch (caught) {
      this.failure = caught.message;
    }
  }

  async signOut() {
    await api("/auth/logout", "POST").catch(() => {});
    this.state = "sign-in";
  }

  render() {
    if (this.state === "loading") return html`<main class="p-6">${alertBox(this.failure)}</main>`;
    if (this.state !== "in") return this.signInView();
    const shown = here(this.path[0]);
    // The section chosen is marked at once, while the one shown fades out.
    const chosen = this.going ? this.chosen : shown;
    const sections = links.map(([view, label]) => item(view, chosen === view, label, about[view],
      view === "runs" && this.stopped ? badge(`${this.stopped} stopped`, "stopped") : ""));
    return html`
      <div class="h-screen flex flex-col">
        <header class="navbar shrink-0 min-h-12 bg-neutral text-neutral-content px-4">
          <a class="font-bold text-lg flex-1" href="#runs">openp41ge harness</a>
          <button class="btn btn-ghost btn-sm" type="button" @click=${() => this.signOut()}>Sign out</button>
        </header>
        <main class="flex-1 min-h-0 flex overflow-x-auto">
          ${column("Sections", sections, "", "w-64")}
          <div class="contents ${this.going ? "harness-going" : ""}">${keyed(shown, viewFor(this.path))}</div>
          <div class="flex-1 min-w-8"></div>
        </main>
      </div>`;
  }

  signInView() {
    const setup = this.state === "setup";
    return html`
      <main class="min-h-screen flex items-center justify-center p-6">
        <form class="card bg-base-100 shadow-md w-full max-w-sm" @submit=${(event) => this.signIn(event)}><div class="card-body">
          <h1 class="card-title text-xl">${setup ? "Set the panel's password" : "Sign in to openp41ge harness"}</h1>
          ${setup ? html`
            <fieldset class="fieldset">
              <legend class="fieldset-legend">Setup code</legend>
              <input class="input w-full" name="code" type="text" autocomplete="off" placeholder="From the panel's log" required autofocus>
            </fieldset>` : ""}
          <fieldset class="fieldset">
            <legend class="fieldset-legend">${setup ? "New password (at least 12 characters)" : "Password"}</legend>
            <input class="input w-full" name="password" type="password" autocomplete=${setup ? "new-password" : "current-password"} required ?autofocus=${!setup}>
          </fieldset>
          ${alertBox(this.failure)}
          <button class="btn btn-primary mt-2" type="submit">${setup ? "Set password" : "Sign in"}</button>
        </div></form>
      </main>`;
  }
}
customElements.define("harness-app", App);
