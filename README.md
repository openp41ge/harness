# The openp41ge harness

Business agents on your own hardware, with local models, kept apart in sealed containers, their
every action checked by a reviewer model, and stopped at the first finding. Read `plans/` first: `2026-12-23-manager-agents-tools.md`
is the design, `2026-12-23-policies.md` the reviewer.

## What runs where

It assumes no particular install, and no model (the user's rules, 2026-12-24). The deployment's
settings name one model, which every agent runs on (no agent names one, so swapping it for a test
is one setting), and the reviewer's. A deployment needs:

- **a host** (Linux, Docker) for the manager (`harness-manager`), the admin panel
  (`harness-panel`, HTTPS on one local address, port 8443), the reviewer (a model of the
  deployment's choice that judges each action against a policy written in plain language, in a
  container the manager reaches over its review network), and the agents' and tool servers'
  containers, which the manager starts;
- **a model server** for the agents' model (vLLM, or any OpenAI-compatible server), on the host
  or elsewhere, which the manager reaches at `HARNESS_MODEL_URL`.

A deployment's own settings and config are kept in a repo of its own, never here: its
settings file (`deploy/settings.example.env` says what goes in it) and its config (credential sets,
their tool servers and agents, as YAML). A business's own sets, tool servers and cloud accounts can
be kept in that business's repo instead (below).

Config comes in one way: the config API, as Kubernetes' control plane (below). Each project's
repo is the source of its sets (the user's choice, 2026-12-24), and the harness keeps only what was
applied to it, its config. If the harness loses it, applying again puts every agent back. The
deployment's own sets are applied by `deploy/submit.sh <settings file>`, which each deploy runs
too: `--check` only says what would change, and nothing is removed from a set unless `--remove` is
given. The panel shows the config, YAML and all, and never changes it.

### The config API

Under `/apis/harness.openp41ge.dev/v1` on the panel's HTTPS port, on the local network only
(`harness/api.py`; the plan is `plans/2026-12-25-config-api.md`). A project applies its set as
manifests, several to a file between `---` lines:

```yaml
apiVersion: harness.openp41ge.dev/v1
kind: Set                 # then a ToolServer for each tool server, and an Agent for each agent
metadata: {name: example-shop}
spec: {description: ..., timezone: Europe/London, details: {...}, credentials: [registry, logs-reader]}
---
apiVersion: harness.openp41ge.dev/v1
kind: ToolServer
metadata: {name: logs, set: example-shop}
spec:
  image: registry.example.com/shop/logs-tool@sha256:...   # by digest, published by the project's CI
  pull_secret: registry      # the set's credential it's pulled with: {"username": ..., "password": ...}
  tools: {read_entries: read, record: record}
  credentials: [logs-reader]
  healthcheck: {path: /health}   # answers 2xx once it's ready; timeout_seconds if not 60
---
apiVersion: harness.openp41ge.dev/v1
kind: Agent
metadata: {name: nightly-check, set: example-shop}
spec:
  instructions: ...
  tools: [logs]
  record_to: logs.record
  triggers: [{schedule: {cron: "0 4 * * *"}}]
```

Each spec holds what that kind's file did (`set.yaml`, `tools/<name>.yaml`, `agents/<name>.yaml`),
and is kept as that file. An agent's `triggers` are its schedule, one for now.

| Call | Who | What |
| --- | --- | --- |
| `PUT /sets/{set}` | its token | Applies all of the set, all or nothing, after the manager's own checks, pulling its images. `?dryRun=true` only says what would change; `?prune=true` lets it remove what isn't sent. Committed to the config's history with the token's id. |
| `GET /sets/{set}` | its token | The set's manifests, as applied. |
| `GET /sets` | any | The sets the token reaches. |
| `PUT /sets/{set}/secrets/{name}` | its token | A credential, up to 64 KiB, mounted read-only into the set's tool servers. Never returned, never committed. |
| `GET /sets/{set}/secrets` | its token | Each credential's name, whether it's set and since when. |
| `DELETE /sets/{set}/secrets/{name}` | its token | Removes one. |
| `POST /sets` `{"name"}`, `DELETE /sets/{set}` | admin | Makes or removes a set: removing one stops its tool servers and takes its secrets and tokens. |
| `POST /sets/{set}/tokens` `{"label", "days"}` or `{"hours"}`, `GET` it, `DELETE .../tokens/{id}` | admin | Issues a set's token, shown once (only its hash is kept), lasting `days` (up to 365, 30 unless said) or `hours` (up to 24); lists or revokes them. |
| `GET /policies`, `GET /policies/{namespace}/{name}` | any | The reviewer's policies, and one's Markdown. |
| `PUT /policies/{namespace}/{name}` (`?dryRun`), `DELETE` it | admin | Adds or changes a policy, or removes one no agent names. |

### Policies

The reviewer's policies are the harness's config too, applied through the API by the admin token
alone, so no set can weaken the rules its agents are checked against. A harness has none until
they're applied: `deploy/submit.sh` applies them on each deploy, before the sets, from
`HARNESS_POLICY_DIRS`, which is the harness's own (`policies/`) unless the deployment names folders
of its own (the user's choice, 2026-12-26). Every policy's id is namespaced, `<namespace>/<name>`,
and it's kept at `<namespace>/<name>.md` (the user's rule, 2026-12-26), so policies from different
places never collide: the harness's own are `openp41ge/...`, and a deployment's take a namespace
of its own, such as `acme/no-customer-data`. Agents name them so (`policies: [openp41ge/reconnaissance]`).

A business's own policies belong to its set (the user's choice, 2026-12-27): `Policy` manifests in
the set's apply, with its own token, from the business's repo, kept in the set's folder
(`policies/<name>.yaml`). The set's name is their namespace, so set `shop`'s `refunds` is
`shop/refunds`; only that set's agents can name it, and only by naming it (a set's policy is never
base). It can only add checks: the harness's base policies always apply, its `openp41ge`
namespace is its own (no set may be named so), and the admin can't put a policy in a set's
namespace, nor make a set named after a namespace its policies use.

    apiVersion: harness.openp41ge.dev/v1
    kind: Policy
    metadata: {name: refunds, set: shop}
    spec:
      version: 1
      severity: high          # a label: any violation stops the run
      applies_to: [write]
      text: |
        # Refunds
        Flag any action that refunds an order. ...

A set's token reaches its own set only: tools come only from its own tool servers, base policies
always apply, and every container is made from the manager's templates, so it can't widen anything
beyond the set. The admin token can do all of it; the manager makes it the first time it starts
(`$HARNESS_HOME/api/admin-token`), and the deployment reads it over ssh, so nobody places it. Wrong
tokens are slowed down, as wrong passwords are, and every change is logged without values.

The panel's Sets section lists the sets, makes new ones, and makes and revokes a set's tokens (the
user's choice, 2026-12-27), each with a note of what it's for. A token is shown once, as it's made,
as other systems do: only its hash is kept. Each expires, after the time chosen as it's made, up to a
year, as GitLab's access tokens (30 days unless said; the user's choice, 2026-12-27); an expired one
is refused as a wrong one is, and listed as expired for a week. For a push run from the deployment's own computer,
`deploy/grant.sh` makes a token for that one push, lasting an hour, and revokes it after, so nothing is kept at all
(the demo goes up so on each deploy).

### Runs come from triggers

Nobody prompts an agent (the user's choice, 2026-12-25: the harness is for automation, and prompts
get in its way). An agent does one thing, said once in its `instructions`, its only prompt, beside
its tools and policies (the user's choice, 2026-12-26). It runs when its trigger fires, and each run
starts with a line from the harness saying what started it and when, in its set's time zone (a
schedule has no message). Nothing starts before then: applying a set starts no container. A run starts the agent's tool servers that
aren't running, waits for each one's healthcheck (an HTTP GET on its port, answered 2xx; every tool
server's config gives one), then starts the agent's own container, which goes once it has answered.
A tool server stops once no live run uses it (the user's choice, 2026-12-26), so nothing of one run
is left in it for the next: what a business keeps between runs goes to its own storage, through its
tool servers, never their memory. Two runs using one tool server at once share it, and it stops
after the last.

An agent can also be started now, from its column in the panel (Run now), as its schedule would
start it: for testing, or when a missed run's catch-up window has passed (the user's choice,
2026-12-26). Nothing is typed to it, and one at a time and draining still hold. Its run's trigger
reads "by hand".

### Deploys and restarts

A deploy drains the manager first (`harness/drain.py`; the user's choice, 2026-12-26): it starts
nothing new, holds schedules that come due, and waits for its live runs to finish, for up to
`HARNESS_DRAIN_SECONDS` (30 minutes). If they don't, the deploy stops and the harness carries on,
unless it's given `--force`.

When the manager starts, it first catches up, from its own running state (`$HARNESS_HOME/state`):
runs held while it drained start; runs a restart cut off anyway (a forced deploy, a crash) are told
to their records as ended, `interrupted`, and start again from their trigger; and a schedule missed
while it was down is made up once, if it came due within its `catch_up_window` (such as `2h`; without
one, a missed run waits for its next time). That state is only the harness's own: what's live, when
schedules fired, what's held. Never anything a run read or said.

### Records are the business's

The harness keeps no businesses' or people's data: no agent's state, no model's response, no tool
call (the user's rule, 2026-12-24, made clear on 2026-12-26: it works for several businesses and
personal tasks, which mustn't reach each other). Its own temporary state it may keep: its config,
and what's running (below). Every agent names a record tool of its own set's (`record_to: server.tool`,
whose kind is `record`), and the manager itself hands it each event of every run (`run`, `set`,
`agent`, `seq` and the `event`, as the agent's `keep` leaves it) before the run goes on. The model
is never offered it. A run's events go over one connection, and an event that fails is tried
again, three times in all, with the same `seq`, so a record tool must keep a repeated `run` and
`seq` once (it may have taken the first and only its answer was lost). An event it still can't take
stops the run, so no action happens unrecorded.

An agent may also name a report tool of its set's (`report_to: server.tool`, whose kind is
`report`; optional, the user's choice, 2026-12-26). When one of its runs stops or fails, the
manager tells it once, as the run ends: `run`, `set`, `agent`, `status` (`stopped` or `failed`),
`trigger`, `started`, `finished`, `stopped` (at what, which tool, which policies), `error` and a
`link` to the run in the panel (`HARNESS_PANEL_URL`, if set). Never what the run read or said. It's
the business that decides who hears and how (email, a chat, a phone); the harness knows nothing
of its people or channels. A report is tried a few times, as a record is; one that still can't be
made is logged, and changes nothing about the run. A run that fails before its tool servers are
ready can't be reported, as the report tool is one of them; the panel and the run log still say.

What it does keep of a run, once the run has ended, is its who, what and when, in a run log beside
its state (`runs.jsonl`): the agent, what started it (by hand from the panel, its schedule, a
catch-up or a restart), when it started and ended, how it ended, the model, its counts, and, if a
review stopped it, when, at what, at which tool and by which policies. Never what it
read or said, nor the reviewer's reasons or error text. The panel lists those runs under Earlier.
`HARNESS_RUN_LOG_DAYS` says how many days each is kept: 30 unless set, 0 for none (the user's
choice, 2026-12-26).
Where the record is kept, for how long and who sees it is the business's to decide, in its own
tool server and accounts. The manager holds a run in memory while it goes on, and for
ten minutes after so the panel can show how it ended; a restart forgets it.

### A business's own repo

A business's agents, tool servers, policies and images belong with that business, beside the code
that talks to its accounts, not in the deployment (the user's view, 2026-12-24). Its repo builds
its tool server images in its own CI and publishes them to a registry, and applies its set itself
through the config API with the set's own token (`PUT .../sets/<set>`), once
`@openp41ge/harness-compat-test-utils` passes, as the demo does (`demo/push.sh`). The deployment
only makes the set and issues its token, once. When an agent goes live is the business's call. (A
deployment pulling businesses' repos at pinned commits and building their images on the host,
`HARNESS_SOURCES`, was retired on 27 December, the user's choice.)

An image the harness pulled is removed once no set's tool server names it and no container is made
from it (`harness/images.py`; the user's choice, 2026-12-27): after an apply, after a tool server
stops, and when the manager starts. So a new digest doesn't leave the old one on the host. Only
images it pulled itself are ever removed (they're listed in its state, `pulled.json`), never one the
host had already, such as a model server's.

## The code

- `harness/manager.py`: the manager's API, for the panel only, with a token.
- `harness/runs.py`: a run's life. The agent's container talks to the manager over a Unix socket;
  the manager holds the conversation, calls the model, has everything into the agent and out of it
  reviewed (each tool call, what each tool returns before the agent reads it, its reply), stops the
  run at any finding and hands every event to the agent's record tool.
- `harness/agent.py`: the agent's side, inside its sealed container: a thin loop.
- `harness/reviewer.py`: one call per policy, in parallel. Any violation, of any severity, or a
  policy it couldn't answer, stops the run at once: the harness makes no approval decisions, so
  nothing is held for a person (the user's choice, 2026-12-26). Each review is told
  the agent's thinking in the run (cut to its most recent 6,000 characters) and, for a tool server
  with egress, the hosts it may reach and what it reached; with thinking, each policy is judged on
  the action alone and with it, and the worse counts, so thinking raises flags but never clears one.
  A tool result is reviewed as a `result` (by `openp41ge/injection`, for instructions planted in
  data) before the agent reads it.
- `harness/launcher.py`: the fixed container templates. Configs never choose mounts, networks or
  privileges; a tool server's config can only list the hosts it may reach (`egress`), which puts it
  on an internal network of its own with the egress relay. Agents never have a way out.
- `harness/egress.py`: the egress relay (`harness-egress`), a tool server's only way out: an HTTP
  CONNECT proxy allowing only its listed hosts, never the host's own or the cloud's metadata
  addresses, and on port 443 only a TLS handshake naming the same host. It sees where each
  connection goes and how much moves, never what's in it, and keeps nothing on disk. Calls to such
  a tool server run one at a time; after each, its connections are reviewed before the agent sees
  the result, and stop the run if they don't fit the call (the user's choices, 2026-12-26).
- `harness/relay.py`: the relays the manager and the panel reach out through. Neither has a way
  out of its own, being only on internal networks: the manager reaches the agents' model server
  through one relay to that one address (`HARNESS_MODEL_URL`'s host and port: over `http`, as a
  relayed `https` address wouldn't match its certificate), and the panel is reached from the local
  network through another, which tells it who connected so wrong passwords are still slowed down
  by the caller's address. Images are pulled by Docker on the host, not the manager.
- `harness/config.py`: policies, credential sets, tool servers and agents.
- `harness/api.py`: the config API: sets applied as manifests, tokens per set, secrets.
  `harness/manifests.py`: manifests, and the config's files they map onto.
- `packages/harness-compat-test-utils/`: an npm package projects check their manifests and tool
  servers with before they reach a harness, with the manifests' JSON Schemas. Its shared cases
  (`cases/manifests.yaml`) are run against the harness's own checks too (`tests/test_compat_cases.py`),
  so the two agree. Staged on npm by GitHub Actions on a `harness-compat-test-utils-v<version>` tag,
  and released once a maintainer approves it there with two-factor.
- `harness/submit.py`: the old submission of the whole config, kept until nothing uses it.
- `harness/provider.py`: the model servers' API (OpenAI-compatible so far).
- `harness/tools.py`: the MCP client for tool servers. The demo's tool server is `demo/toolserver`.
  A business's own tool servers are images of their own, kept with that business. Tool servers
  fetch and record only; they never call a model (the user's rule, 2026-12-24).
- `harness/memory.py`: runs, held in memory only, briefly.
- What a run's record keeps is set per agent (`keep`, `latest_only`), so an agent that reads
  sensitive data can keep none of it. `record_to` says which tool it goes to.
- An agent runs one at a time unless its config says `one_at_a_time: false` (the user's choice,
  2026-12-25): a start while one of its runs is live is refused, and a scheduled one skipped.
  Before each run's container starts, the manager removes any of that agent's containers no live
  run owns, and on starting it removes every agent's container left from before it restarted.
- `harness/panel/`: the panel (password sign-in, its own certificate, a proxy to the manager).
- `harness/panel/ui/`: the panel's page, Lit components styled with Tailwind and DaisyUI (the user's
  choice, 2026-12-23), built by the Dockerfile's first stage into one script and one stylesheet. The
  page loads nothing from anywhere but the panel (the user's rule, 2026-12-23: no CDN, no downloads);
  packages are pinned in `package-lock.json` and installed with their scripts off. To look at it
  outside Docker: `npm ci --ignore-scripts && npm run build` there, then copy `dist/` to
  `harness/panel/static/`. The panel is a row of columns, as SmartDoc's and SmartSpec's home
  (the user's design, 2026-12-25): the sections, then each choice's column to the right, lists
  narrow and pages (a run, an agent, a file) wider (`ColumnPage` in `parts.js`).
- `terraform/`: a module for a tool server's Google Cloud account with only the narrow grants it
  needs (`terraform/README.md`). Each credential set's own root is kept with its deployment.
- `policies/openp41ge/`: the harness's own policies, one file each, with examples both ways: applied on
  setup unless a deployment supplies its own.
- `demo/`: the demo, a business's config as it'd keep it in its own repo: a tool server whose image
  CI publishes (`ghcr.io/openp41ge/harness-demo`), its manifests, and `push.sh`, which applies them
  through the config API with the set's own token. `deploy/grant.sh` runs such a push from an
  administrator's machine with a token made for it and revoked after. Nothing is installed by default.

## On the host

```
$HARNESS_HOME/app       this repo, copied by deploy/deploy.sh
$HARNESS_HOME/config    sets/: a git repo of its own, written only through the config API, each apply committed
$HARNESS_HOME/run       one folder per live run, holding its socket
$HARNESS_HOME/secrets   <set>/<credential>, sent through the config API, mounted read-only into that set's tool servers only
$HARNESS_HOME/api       the config API's admin token, and the hashes of sets' tokens
$HARNESS_HOME/state     the manager's own running state: live runs, when schedules fired, what's held, the images it pulled
$HARNESS_HOME/panel     the password's hash and the panel's certificate
$HARNESS_HOME/manager.env   the manager's token
$HARNESS_HOME/settings.env  the deployment's settings, copied by deploy/deploy.sh
```

## Working on it

- Tests: `python -m pytest` (needs `requirements.lock` installed). They run in the image on every
  deploy, and must pass.
- Deploy: `deploy/deploy.sh <settings file>`, from a computer that can ssh to the host.
- Dependencies are pinned in `requirements.lock`, resolved for arm64, Python 3.12.
  `requirements.txt` lists what's wanted directly.
- In comments and notes, say which choices were the user's, with the date.
