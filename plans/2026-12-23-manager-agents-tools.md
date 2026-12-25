# The manager, agents and tool servers

Written 2026-12-23. Where a point was the user's own choice, it says so, with the date. The
reviewer and its policies are in `2026-12-23-policies.md`.

## What it's for

Business-specific agents, such as a customer support agent and a security agent, running on the
same machine but kept apart, each with only the tools and policies it's given (the user's choice,
2026-12-23).

If the reviewer misses a security problem, the damage has to stop at what that agent's container
and its tool servers can reach (the user's aim, 2026-12-23).

## Layout (the user's choice, 2026-12-23)

The harness assumes no particular install (the user's rule, 2026-12-24): each deployment says
where things run, in its own settings (`deploy/settings.example.env`).

- **The harness's host:** the manager, the agents' containers, the tool servers, and the reviewer
  (a model the deployment names, reachable only from the manager).
- **One model server** (vLLM, or any OpenAI-compatible server) for the one model every agent runs
  on, named in the deployment's settings: on the same host or another, reachable only by the
  manager.

```
 you ── chat ──▶ manager ──▶ the main model (a model server)
                   │  ▲
                   │  └──── reviewer (beside the manager)
                   ├──▶ agent containers (one per running agent, no network)
                   └──▶ tool servers (internal network, the manager only)
                              └──▶ GCP and other services, if its config allows
```

## The manager

Plain code, kept small: it receives messages, reads agent configs, starts and stops containers,
checks actions with the reviewer, holds them for approval, calls tool servers, and records
everything. It never runs model output and holds no model.

It's the most powerful piece, because starting containers needs Docker, and Docker access is root
on the host. Hence:

- every container is made from a fixed template in the manager's code. Configs choose tools and
  policies, never images, mounts, networks or privileges;
- later, agents could be started with rootless Podman, to limit even the manager.

## Agents (the user's idea, 2026-12-23)

- **An agent is a config file** (`agents/<id>.yaml`): its name and instructions, its tools, its
  policies. It names no model (the user's choice, 2026-12-24: one model runs, and one reviewer, so
  the manager gives every agent the deployment's model, and a swap moves them all).
- **Configs are kept in git** and mounted read-only. An agent can't change its own tools or
  policies, and every change to an agent's powers is reviewed and on record.
- **Started when needed, like GitLab Runner's autoscaling** (the user's idea, 2026-12-23): on a chat
  message, on a schedule, or later on an event. A new container is made for the work and
  thrown away after it, so nothing a compromised agent does survives into the next task. A follow-up message
  soon after reuses the same container. The manager caps how many run at once.
- **One run at a time, by default** (the user's choice, 2026-12-25): a setting in each agent's
  config, `one_at_a_time`, on unless it says `false`. The manager makes sure nothing of the
  agent's is running before it starts one: no live run, and no container of the agent's left
  from a restart or stuck, which it removes.
- **A sealed container:** no network except its connection to the manager, no Docker socket,
  non-root, read-only except a scratch folder, no privileges.
- **What's kept, and where:** nothing about businesses' runs, by the harness. Its only state is
  its config (the user's rule, 2026-12-24). The manager hands each event of a run to the record
  tool its agent names (`record_to`), out of the model's reach, and the business keeps it where
  and for as long as it decides. Runs and approvals are held in memory only while they go on.

## Credential sets: the outermost boundary

A business is really a set of credentials that keeps it apart, and an agent is assigned to one
set (the user's model, 2026-12-23). Related tools can be grouped into one tool server, but never
across sets (the user's rule, 2026-12-23). The set is therefore the boundary for everything:

- a credential set is a named group of credentials, such as the GCP service account keys for
  a business's logs, with its details (network ranges, allowed hosts);
- an agent is assigned to exactly one set. Its tool servers run with that set's credentials and
  no others, and the manager refuses a config naming another set's tool server. So no agent works
  across sets, and none can carry one set's data into a call made with another's;
- a tool server and its service account belong to exactly one set. The account has access only to
  what its own tools read, so only related tools are grouped;
- each set's tool servers are on an internal network of their own;
- each set's records go to a record tool of that set's own;
- policy text is shared.

```
sets/
  acme/
    set.yaml             # GCP project(s), network ranges, allowed hosts; names of keys, not keys
    agents/log-review.yaml
    tools/logs.yaml
  other/
    ...
policies/                # shared text
```

## Tool servers (the user's choice, 2026-12-23, in place of a jump server)

Each tool, or group of tools, is a service in a container of its own on the harness's host, such as
`gcp-logs`. An agent's config names the tool servers it may use.

- **Only the manager reaches them.** Tool servers sit on an internal network the agents' containers
  aren't on. Each tool call goes agent → manager → reviewer (and you, if it's held) → tool server
  → manager → agent. An agent can't skip the check, because it has no other way out.
- **Each holds only its own credentials.** The GCP service account's key is mounted into
  `gcp-logs` and nowhere else. Agents and the manager never see it.
- **Tools fetch and record; only agents talk to models** (the user's rule, 2026-12-24). A tool
  server never calls a model or does an agent's work: it returns data and stores what it's given,
  so every step of thinking goes through the manager, the reviewer and the record.
- **A few fixed calls, not a shell.** For example, `search_logs(filter, since, until, max_lines)`.
  Every call has limits on time range and output size, secrets masked before anything is
  returned, and its own record.
- **Per agent, enforced twice.** The manager sends only the agent's own tools to the model and
  refuses any other. The tool server is told which agent is asking and checks its own list too.
  Where agents need different access (support logs and security logs), they get separate
  instances of the same tool server, each with its own service account.
- **Outbound traffic:** only a tool server whose config says `egress: true` gets it, on a network
  of its own with nothing else on it; every other tool server, and every agent, has no way out. No
  egress proxy (the user's choice, 2026-12-24, in place of the allowlist proxy first planned): a
  tool server's addresses are fixed in its own code, no tool takes one, and it follows no
  redirects, so it only reaches elsewhere if the code running isn't ours. That risk is met at its
  source instead: tool servers are written with as few dependencies as possible, ideally none (the
  user's choice, 2026-12-24: avoid dependencies, build what we need), rather than gated by another
  container.
- **The protocol:** MCP is worth using, so tool servers follow a standard and the provider layer
  stays close to OpenClaw. A third-party MCP server is still code run on the host: it is read
  and pinned before use, like the models.

### Service accounts: the least needed for one job (the user's rule, 2026-12-23)

Each service account can do one specific job and nothing else. No general permissions.

- **One account per tool server, which groups related tools for one credential set** (the user's
  choice, 2026-12-23): for example `acme-checkout` reads only the checkout service's views. A new
  kind of job gets a new tool server and account, never wider access on an old one.
- **Access to one log view, never the project.** A log view is a saved filter on a log bucket. The
  account's only role is Logs View Accessor on that view, with an IAM condition naming it. No
  project roles, no general log viewer, no other GCP service. Logs needing tighter separation,
  audit logs among them, are copied by a log sink into a bucket of their own, with the view on
  that bucket. (The exact roles for audit logs are to be confirmed when the logs are known.)
- **The tool server narrows it again.** The model never writes a GCP query. Each tool is a
  job-specific call, such as `checkout_errors(since, until, max_lines)`, whose query the tool
  server builds. GCP limits what the account can see; the tool server limits what can be asked.
- **Guardrails beside the grant (optional):**
  - an IAM deny policy on these accounts, denying all but reading log views, so a wider grant
    added by mistake still has no effect;
  - keys that expire (organisation policy), so they're rotated;
  - VPC Service Controls accepting them only from the business's IP (needs an organisation);
  - an alert when one does anything but read its view, or is used from elsewhere.
- **Set up as code, in Terraform** (the user's choice, 2026-12-23): accounts, views, sinks, roles
  and deny policies, run by the user with their own admin access. No tool server's account may
  change IAM. The harness has the module (`terraform/modules/tool-server-access/`); each credential
  set's root, which names the business's projects, views and accounts, is in a private repo of the
  deployment's or the business's own, never here (the user's rule, 2026-12-24).

  - One root per credential set, so a run for one set can never touch another's accounts.
  - The module can only make the narrow grant; it has no input for a project role.
  - No keys in Terraform: a key it made would sit in its state in plain text. Keys are made with
    `gcloud`, straight into the host's secrets folder.
  - State in a GCS bucket in each set's own project, readable only by the user, never in
    git. State and local variable files are ignored.

### Where the keys live

- The keys live on the harness's host rather than a separate jump server, so the host's own
  security matters more. Anyone in the host's `docker` group can read them. Each is kept
  outside home, readable only by root, and mounted only into its own tool server's container. Later, short-lived tokens
  (Workload Identity Federation) could replace the key file.

## The admin panel (the user's choice, 2026-12-23)

A web panel on the business's own network, to review what agents did and to see how they're set
up. Since 2026-12-24 (the user's choice) it doesn't create or change agents: they're YAML in the
deployment's repo, submitted to the harness, and the panel shows each one's config and YAML. Since
2026-12-25 (the user's design) it's a row of columns, each choice opening the next to its right.

- **A container of its own**, not part of the manager. It reads the manager's records, and asks the
  manager for any change (an approval, a follow-up) through a narrow API. No Docker access.
- **On the local network only, signed in with a password for now** (the user's choice,
  2026-12-23). Whoever can make an agent decides what it may reach, so being on the Wi-Fi isn't
  enough.
  - The password's hash (Argon2) is kept on the host, never in the repo. Wrong attempts are
    slowed down, and sessions expire.
  - HTTPS with a certificate the panel makes for itself, trusted once on the user's Mac, so the
    password never crosses the Wi-Fi in plain text.
- **Later, Google sign-in** (the user's first choice, set aside 2026-12-23 for a password):
  - Google only redirects to a public domain over HTTPS (or localhost), so the panel has a
    subdomain of one the user owns (such as `harness.example.com`) whose DNS record points to the
    host's local address: the name only works at home, and nothing is opened to the internet.
  - HTTPS from a Let's Encrypt certificate proved through DNS, so the host is never reachable
    from outside.
  - The panel checks Google's ID token itself and accepts only a fixed list of addresses on the
    user's Workspace domains (checking `hd`). Workspace's two-step verification is
    the second factor. Only signing in needs the internet.
  - The OAuth client is in a GCP project of the harness's own, not a credential set's.
- **Creating agents:** choose the credential set, then only that set's tool servers; the base
  policies are always on, extras added; the model; a schedule. Each save is committed to the config's git repo.
- **Reviewing runs:** what started each run, every message, the model's thinking (shown folded),
  each tool call with the reviewer's verdict for each policy, approvals, timing and tokens.
- **Approvals are given here.**
- Transcripts hold whatever an agent saw, so for agents that see sensitive data the panel's
  records are sensitive too: such an agent's config keeps those results out of the record.
- The panel shows runs only while they go on and for a few minutes after; history is in each
  business's own store and admin pages (the user's rule, 2026-12-24).

## Jobs

A business's own jobs (its tool servers, their config and its cloud accounts) are kept in that
business's or the deployment's own repo, never in the harness (the user's rule, 2026-12-24), so
the harness names no business, host or install. A job's tool server is an image of its own, often
built on the harness's, which the set's config names. The first job, a nightly log review, is
what `keep` and `latest_only` were built for: its agent reads every entry itself, with tools that
only fetch and record, and its record keeps only the ids of what it found.

## Built so far (2026-12-23)

The manager, sealed agent containers, the reviewer's checks and holds, the panel, and a demo tool
server run on the first deployment; see `README.md`. Tested end to end with a local model and the reviewer: tool
calls reviewed per kind, a follow-up in the same container, and a held write refused.

Where the build differs from the design above, for now:

- **Agent configs are kept in the deployment's repo and submitted** (`deploy/submit.sh`, the
  user's choice, 2026-12-24); the host commits each submission to a git repo of its own
  (`$HARNESS_HOME/config`), since it holds no credentials for the deployment's.
- **A business's sets and tool server images can be kept in its own repo** (the user's view,
  2026-12-24: they belong with the business), which the deployment names at a pinned commit in its
  sources file; each deploy builds the images and submits those sets with its own
  (`harness/sources.py`).
- **The manager holds the conversation**, not the agent's container, so the record can't be forged
  from inside it. The container only drives the loop; it matters once tools run code.
- **Replies are flagged, not held**, since they only go to the panel.
- **Not built yet:** agents' memory, limiting the manager's own way out (the manager and the
  panel's published network can still reach the internet; agents can't, nor can tool servers but
  those whose config allows it), a schedule's missed runs
  while the manager is down, and the Anthropic adapter.

## The damage a miss can do

If the reviewer misses something, an agent can still only:

- talk to the manager;
- use the tools its config lists, within each tool server's own limits;
- read what those tool servers' credentials allow.

It can't reach the internet, the host, the other agents, or the record of what it did.

## Open

- Writing data beyond the log review's runs: each new kind gets its own narrow write call and
  policy.
- For Google sign-in later: the panel's domain, who hosts its DNS (the certificate needs an API
  token for it), and which Google accounts may sign in.
- Whether customers talk to the support agent directly. If so, what they write is untrusted, and
  that agent needs tighter tools and replies checked before they're sent.
