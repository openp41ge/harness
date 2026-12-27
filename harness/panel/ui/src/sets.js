// Credential sets and their tokens (the user's choice, 2026-12-27): the sets in a column, one opening
// in the next (#sets/<set>) with its tokens. A token is shown once, as it's made, as other systems
// do: the harness keeps only its hash, so it can't be shown again. A set's token is what its
// business applies its config and sends its secrets with (the config API), for that set alone.
import { html } from "lit";
import { Light, alertBox, api, changed } from "./base.js";
import { ColumnPage, field, item, muted, table, when } from "./parts.js";
import { DEFAULT_DAYS, LIFETIMES, expirySays } from "./expiry.js";

class Sets extends ColumnPage {
  get open() { return this.path[0] ?? ""; }

  load() { return api("/api/sets"); }
  title() { return "Sets"; }
  base() { return "sets"; }

  rows({ sets }) {
    const count = (n) => (n === 1 ? "1 token" : `${n} tokens`);
    return html`<harness-new-set></harness-new-set>
      ${sets.length ? sets.map((s) => item(`sets/${s.name}`, s.name === this.open, s.name, count(s.tokens.length)))
        : html`<div class="px-3">${muted("No sets yet.")}</div>`}`;
  }

  levels({ sets }) {
    const set = sets.find((s) => s.name === this.open);
    return set ? [{ hash: `sets/${set.name}`, title: `Set ${set.name}`, width: "w-[40rem]",
      body: html`<harness-set-tokens .set=${set.name} .tokens=${set.tokens}></harness-set-tokens>` }] : [];
  }
}
customElements.define("harness-sets", Sets);

// Making a set: its name is also its policies' namespace (<set>/<name>).
class NewSet extends Light {
  static properties = { error: { state: true }, busy: { state: true } };

  constructor() {
    super();
    this.error = "";
    this.busy = false;
  }

  async make(event) {
    event.preventDefault();
    const name = event.target.name.value.trim();
    this.busy = true;
    try {
      await api("/api/sets", "POST", { name });
      this.error = "";
      event.target.reset();
      changed();
      location.hash = `sets/${name}`;
    } catch (caught) {
      this.error = caught.status === 422 ? "A set's name is lower case letters, digits and dashes, starting with a letter." : caught.message;
    } finally {
      this.busy = false;
    }
  }

  render() {
    return html`<form class="flex gap-2 px-3 pb-3" @submit=${(e) => this.make(e)}>
        <input class="input input-sm flex-1" name="name" required placeholder="New set, such as example-shop" aria-label="New set's name"
          pattern="[a-z][a-z0-9\\-]{0,39}" title="Lower case letters, digits and dashes, starting with a letter">
        <button class="btn btn-sm" type="submit" ?disabled=${this.busy}>Make set</button>
      </form>
      <div class="px-3">${alertBox(this.error)}</div>`;
  }
}
customElements.define("harness-new-set", NewSet);

// A set's tokens: a new one, shown once, and revoking one.
class SetTokens extends Light {
  static properties = { set: {}, tokens: {}, made: { state: true }, copied: { state: true }, confirming: { state: true },
    error: { state: true }, busy: { state: true } };

  constructor() {
    super();
    this.made = null; // { id, token }, until it's put away
    this.copied = false;
    this.confirming = "";
    this.error = "";
    this.busy = false;
  }

  willUpdate(changedProps) {
    // Another set opened: a token shown for the last one goes.
    if (changedProps.has("set") && changedProps.get("set") !== undefined) this.made = null;
  }

  async issue(event) {
    event.preventDefault();
    this.busy = true;
    try {
      this.made = await api(`/api/sets/${this.set}/tokens`, "POST", { label: event.target.label.value, days: Number(event.target.days.value) });
      this.copied = false;
      this.error = "";
      event.target.reset();
      changed();
    } catch (caught) {
      this.error = caught.message;
    } finally {
      this.busy = false;
    }
  }

  async revoke(id) {
    this.busy = true;
    try {
      await api(`/api/sets/${this.set}/tokens/${id}/revoke`, "POST");
      this.confirming = "";
      this.error = "";
      if (this.made?.id === id) this.made = null;
      changed();
    } catch (caught) {
      this.error = caught.message;
    } finally {
      this.busy = false;
    }
  }

  async copy() {
    try {
      await navigator.clipboard.writeText(this.made.token);
      this.copied = true;
    } catch {
      this.error = "It couldn't be copied: select it and copy it instead.";
    }
  }

  shown() {
    return html`<div role="alert" class="flex flex-col gap-2 rounded-box border border-warning/40 bg-warning/10 p-3 my-3 text-sm">
      <div class="text-warning">New token for ${this.set}${this.made.label ? ` (${this.made.label})` : ""}, until ${when(this.made.expires * 1000)}.
        Copy it now: it's shown only this once, as the harness keeps only its hash.</div>
      <pre class="whitespace-pre-wrap break-all bg-base-300 border border-base-content/15 rounded p-2 text-xs font-mono select-all">${this.made.token}</pre>
      <div class="flex gap-2">
        <button class="btn btn-sm" type="button" @click=${() => this.copy()}>${this.copied ? "Copied" : "Copy"}</button>
        <button class="btn btn-sm btn-ghost" type="button" @click=${() => { this.made = null; }}>Done</button>
      </div>
    </div>`;
  }

  render() {
    const tokens = this.tokens ?? [];
    return html`
      ${muted(html`A set's token applies its config and sends its secrets through the config API
        (<span class="font-mono">/apis/harness.openp41ge.dev/v1/sets/${this.set}</span>), for this set alone.`)}
      ${this.made ? this.shown() : ""}
      ${alertBox(this.error)}
      ${field("New token", html`<form class="flex gap-2" @submit=${(e) => this.issue(e)}>
        <input class="input input-sm flex-1" name="label" maxlength="60" placeholder="What it's for (optional), such as its push"
          aria-label="What the token is for">
        <select class="select select-sm w-auto" name="days" aria-label="How long it lasts">
          ${LIFETIMES.map(([days, label]) => html`<option value=${days} ?selected=${days === DEFAULT_DAYS}>${label}</option>`)}
        </select>
        <button class="btn btn-sm btn-primary" type="submit" ?disabled=${this.busy}>Make token</button>
      </form>`)}
      ${field("Tokens", tokens.length ? table(["Token", "For", "Made", "Expires", ""], tokens.map((t) => html`<tr>
        <td class="font-mono">${t.id}</td>
        <td>${t.label || html`<span class="text-base-content/50">not said</span>`}</td>
        <td class="whitespace-nowrap">${when(t.made * 1000)}</td>
        <td class="whitespace-nowrap ${t.expired ? "text-error" : ""}" title=${when(t.expires * 1000)}>${expirySays(t.expires)}</td>
        <td class="text-right whitespace-nowrap">${this.confirming === t.id
          ? html`<button class="btn btn-xs btn-error" type="button" ?disabled=${this.busy} @click=${() => this.revoke(t.id)}>Revoke ${t.id}</button>
              <button class="btn btn-xs btn-ghost" type="button" @click=${() => { this.confirming = ""; }}>Keep</button>`
          : html`<button class="btn btn-xs btn-ghost" type="button" @click=${() => { this.confirming = t.id; }}>Revoke</button>`}</td>
      </tr>`)) : muted("No tokens: make one for whatever applies this set's config."))}`;
  }
}
customElements.define("harness-set-tokens", SetTokens);
