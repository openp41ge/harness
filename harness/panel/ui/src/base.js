// What every view shares. Lit's templates put each value in as text, never as HTML, so nothing an
// agent, a model or a tool wrote can run here; Lit's ways round that are banned (tests/test_ui.py).
// Components draw straight onto the page (no shadow DOM), so DaisyUI's styles reach them.
import { LitElement, html } from "lit";

export async function api(path, method = "GET", body) {
  const response = await fetch(path, {
    method,
    headers: { "content-type": "application/json", "x-harness": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path.startsWith("/api/")) {
    window.dispatchEvent(new CustomEvent("harness-signed-out"));
    throw new Error("Sign in first.");
  }
  if (!response.ok) {
    const failure = new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status}).`);
    failure.status = response.status;
    throw failure;
  }
  return data;
}

// Something changed (an approval decided, an agent saved): the page and the header's count refresh.
export const changed = () => window.dispatchEvent(new CustomEvent("harness-changed"));

export class Light extends LitElement {
  createRenderRoot() { return this; }
}

// A view that loads its data, shows it, and optionally loads it again every few seconds.
export class Page extends Light {
  static properties = { data: { state: true }, failure: { state: true } };

  constructor() {
    super();
    this.data = null;
    this.failure = "";
    this.timer = 0;
    this.onChanged = () => this.refresh();
  }

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("harness-changed", this.onChanged);
    this.refresh();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener("harness-changed", this.onChanged);
    clearTimeout(this.timer);
  }

  async refresh() {
    clearTimeout(this.timer);
    if (!(this.data && this.paused())) {
      try {
        this.data = await this.load();
        this.failure = "";
      } catch (caught) {
        // What it shows is gone (a run let go): back to the column it opened from, if it says one.
        if (caught.status === 404 && this.gone) { goTo(this.gone); return; }
        this.failure = caught.message;
      }
    }
    const every = this.refreshEvery();
    if (every && this.isConnected) this.timer = setTimeout(() => this.refresh(), every);
  }

  load() { return Promise.resolve({}); }
  refreshEvery() { return 0; }
  paused() { return false; }

  render() {
    if (!this.data) return this.failure ? alertBox(this.failure) : html`<span class="loading loading-spinner"></span>`;
    return html`${this.failure ? alertBox(this.failure) : ""}${this.view(this.data)}`;
  }
}

/** Go to a column's address in place of the one showing, so Back doesn't return to what's gone. */
export function goTo(hash) {
  history.replaceState(null, "", `#${hash}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

export const alertBox = (text) => (text ? html`<div role="alert" class="alert alert-error alert-soft my-3">${text}</div>` : "");
