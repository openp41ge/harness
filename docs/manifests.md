# Sets, tool servers and agents

The manifests a business applies to a harness: a Set, its Policies, its ToolServers and its
Agents.

A set is applied all at once, as manifests in the Kubernetes style, several to a file between
`---` lines. Each has `apiVersion: harness.openp41ge.dev/v1`, a `kind`, `metadata` (its `name`,
and `set` for all but the Set) and a `spec`. Start a file with

```yaml
# yaml-language-server: $schema=https://openp41ge.dev/harness/schemas/v1/manifest.schema.json
```

and an editor checks and completes it as it's typed. Names are lower case letters, digits and
dashes, starting with a letter, up to 40 characters.

## Set

```yaml
apiVersion: harness.openp41ge.dev/v1
kind: Set
metadata: {name: example-shop}
spec:
  description: A small shop's back office.
  timezone: Europe/London        # schedules and the run's opening line use it
  # What its agents' reviews should know about the business:
  details: {website: example.com}
  credentials: [registry, logs-reader]
```

`credentials` names the set's secrets, sent separately through the config API. A set's name is
also its policies' namespace, so no set may be named `openp41ge`.

## ToolServer

```yaml
apiVersion: harness.openp41ge.dev/v1
kind: ToolServer
metadata: {name: logs, set: example-shop}
spec:
  image: registry.example.com/shop/logs@sha256:<64 hex digits>
  pull_secret: registry          # its registry login, if private
  tools:                         # each tool it offers, and its kind
    read_entries: read
    record: record
    alert: report
  credentials: [logs-reader]     # mounted read-only at /run/secrets/<name>
  env: {LOG_PROJECT: example-shop-prod}
  egress: [logging.googleapis.com]  # the hosts it may reach; without it, none
  healthcheck: {path: /health}   # 2xx once ready (timeout_seconds: 60)
```

A tool's kind is what its reviews judge it as: `read`, `write`, `network` or `exec`. Two kinds
are never offered to the model: `record`, which the manager hands each event of a run, and
`report`, told when a run stops or fails ([Records and reports](records.html)). Only the tools
listed are offered, whatever else the image serves.

An image pulled from a registry is named by its digest. See
[Writing a tool server](tool-servers.html) for what the image must do.

## Agent

```yaml
apiVersion: harness.openp41ge.dev/v1
kind: Agent
metadata: {name: nightly-check, set: example-shop}
spec:
  name: Nightly check
  instructions: |
    Read last night's error logs for the shop's website and post a summary ...
  tools: [logs]                  # its set's tool servers
  policies: [openp41ge/reconnaissance, example-shop/no-refunds]
  record_to: logs.record         # required: the record tool each event goes to
  report_to: logs.alert          # optional: told when a run stops or fails
  triggers:
    - schedule: {cron: "0 4 * * *", catch_up_window: 2h}
  max_steps: 12                  # model calls a run may make, 1 to 200
  one_at_a_time: true
  latest_only: [logs.read_entries]
  keep: {tool_results: true, connections: true}
```

- `instructions` are the agent's only prompt: say the whole job, as if that's all it's told. A
  schedule has no message of its own.
- `policies` names policies beyond the base ones, which apply to every agent: the harness's own
  (`openp41ge/...`) or its set's own (`<set>/<name>`). See [Policies](policies.html).
- `triggers` holds one schedule: five cron fields, and an optional `catch_up_window` (up to `7d`)
  within which a run missed while the harness was down is made up once.
- `latest_only` lists tools whose older results leave the model's context once a newer one comes,
  so a long read in batches stays within it.
- `keep` says what of each run goes in its record: `reasoning`, `content`, `reply`, `arguments`,
  `connections` (true or false) and `tool_results` (true, false, or a list of tools). Leave out
  what an agent mustn't keep, such as results holding personal data.

## Applying them

Apply all of a set's manifests at once with `PUT /apis/harness.openp41ge.dev/v1/sets/<set>` and
the set's token ([The config API and tokens](config-api.html)). Check them first with
[the compatibility package](compat-package.html).
