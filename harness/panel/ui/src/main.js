// The harness's admin panel: signing in, the header, and which view the address shows.
import { html } from "lit";
import { keyed } from "lit/directives/keyed.js";
import { Light, alertBox, api } from "./base.js";
import "./runs.js";
import "./approvals.js";
import "./agents.js";
import "./policies.js";

const links = [["runs", "Runs"], ["approvals", "Approvals"], ["agents", "Agents"], ["policies", "Policies"]];

// Which header link a view belongs under: a run under Runs, an agent's form under Agents.
const here = (view) => ({ run: "runs", agent: "agents" })[view] ?? (links.some(([v]) => v === view) ? view : "runs");

const route = () => (location.hash.slice(1) || "runs").split("/");

function viewFor([view, a, b]) {
  switch (view) {
    case "run": return html`<harness-run .set=${a} .run=${b}></harness-run>`;
    case "approvals": return html`<harness-approvals></harness-approvals>`;
    // One template for both, so opening the drawer keeps the list as it is.
    case "agents":
    case "agent": return html`<harness-agents .editing=${view === "agent"} .set=${a} .agent=${b}></harness-agents>`;
    case "policies": return html`<harness-policies></harness-policies>`;
    default: return html`<harness-runs></harness-runs>`;
  }
}

class App extends Light {
  static properties = { state: { state: true }, path: { state: true }, held: { state: true }, failure: { state: true } };

  constructor() {
    super();
    this.state = "loading"; // loading, setup, sign-in or in
    this.path = route();
    this.held = 0;
    this.failure = "";
    this.onHash = () => { this.path = route(); this.countHeld(); };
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
      this.held = (await api("/api/approvals")).pending.length;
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
    return html`
      <div class="navbar bg-neutral text-neutral-content px-4 gap-2">
        <span class="font-bold text-lg mr-4">harness</span>
        <ul class="menu menu-horizontal gap-1 flex-1 px-0">
          ${links.map(([view, label]) => html`<li><a href="#${view}" class=${here(this.path[0]) === view ? "bg-neutral-content/15 font-semibold" : "text-neutral-content/75"}>
            ${label}${view === "approvals" && this.held ? html`<span class="badge badge-error badge-sm">${this.held}</span>` : ""}
          </a></li>`)}
        </ul>
        <button class="btn btn-ghost btn-sm" type="button" @click=${() => this.signOut()}>Sign out</button>
      </div>
      <main class="max-w-6xl mx-auto p-6">${keyed(here(this.path[0]) === "agents" ? "agents" : this.path.join("/"), viewFor(this.path))}</main>`;
  }

  signInView() {
    const setup = this.state === "setup";
    return html`
      <main class="min-h-screen flex items-center justify-center p-6">
        <form class="card bg-base-100 shadow-md w-full max-w-sm" @submit=${(event) => this.signIn(event)}><div class="card-body">
          <h1 class="card-title text-xl">${setup ? "Set the panel's password" : "Sign in to harness"}</h1>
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
