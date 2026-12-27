# Config through an API, as Kubernetes' control plane

Written 25 December 2026. Steps 1 to 5 built on 25 December (`harness/api.py`,
`harness/manifests.py`, `deploy/submit.sh` as its client); not deployed yet. As built:

- The admin token can do whatever a set's token can, so the deployment's own client applies its
  sets with it. It's still never given to a project.
- `deploy/submit.sh` never removes a set: sets it doesn't have are left alone, as they may be
  another project's. `--remove` lets it prune within each of its sets.
- A pull secret is JSON, `{"username": ..., "password": ...}`, such as a GitLab deploy token's.
- Applying a set stops its tool servers no longer in it; removing a set stops all of them, and is
  refused while it has runs going on.
- Secrets are files readable by the tool server's user (as keys placed by hand were), in a folder
  of each set's that only the harness's user can open.

## What it's for

Other projects submit their agents, tool servers and triggers to the harness as YAML through an
API, so their automation runs here. This works like `kubectl apply` against a Kubernetes control
plane (the user's view, 2026-12-25).

Each project's repo holds its own YAML, and that repo is the source of truth. The harness keeps
only the copy applied to it, which is its config and its only state (the user's rule, 2026-12-24).
If the harness is replaced, each project applies its YAML again.

The panel still shows config and never changes it (the user's choice, 2026-12-24). The API is a
separate way in, with tokens of its own.

## The user's choices (2026-12-25)

- **A token per set.** A set acts as a Kubernetes namespace. A project's token can apply to its
  own sets only. It can never touch another set, the policies, or the harness's own settings.
  - An admin token creates sets, and issues and revokes their tokens.
  - Only hashes of tokens are kept.
- **Local network only.** The API is served on the panel's HTTPS port, under `/apis/`, and called
  from an administrator's computer or a runner on the same network. Nothing is opened to the internet.
- **Secrets go through the API, as Kubernetes' Secrets do.** A project sends its tool servers'
  credentials, such as service account keys, to its own set.
  - They are write-only: the API never returns one, and only says whether it's there and when it
    was set.
  - Each is kept on the host as a file readable only by its owner, and mounted read-only into the
    tool servers of its own set, as today.
- **Nothing is placed by hand** (the user's rule: automation comes first, and the harness is run
  AI first). Every set, token, secret and image arrives through the API or the deploy, so the
  harness can be rebuilt by applying projects' YAML again, with no one at the host.
- **Tool servers' images come from a registry**, such as GitLab's container registry for a
  project kept on GitLab. The project's CI builds and publishes its image, and the harness pulls it.
- **Manifests use `apiVersion`, `kind`, `metadata` and `spec`.** Several can go in one file,
  separated by `---`. They are versioned from the start, as `harness.openp41ge.dev/v1`.

## Manifests

```yaml
apiVersion: harness.openp41ge.dev/v1
kind: Set
metadata: { name: example-shop }
spec:
  description: ...
  timezone: Europe/London
  details: ...            # what the reviewer is told about this business
  credentials: [logs-reader]
---
apiVersion: harness.openp41ge.dev/v1
kind: ToolServer
metadata: { name: logs, set: example-shop }
spec:
  image: registry.example.com/shop/logs-tool@sha256:...   # by digest, see Images
  pull_secret: registry   # the set's credential the harness pulls it with
  tools: { read_entries: read, record: record }
  credentials: [logs-reader]
  egress: true
  env: { ... }
---
apiVersion: harness.openp41ge.dev/v1
kind: Agent
metadata: { name: nightly-check, set: example-shop }
spec:
  instructions: ...
  tools: [logs]
  record_to: logs.record
  one_at_a_time: true
  keep: { ... }
  triggers:
    - schedule: { cron: "0 4 * * *" }   # no message since 2026-12-26: the job is in instructions
```

- A secret is sent separately (`PUT .../secrets/<name>`), never inside a manifest. That keeps
  keys out of the YAML kept in projects' repos, so a project keeps its keys in its own secret
  store, such as its CI's.
- Triggers replace today's `schedule`. Only `schedule` exists at first. A `webhook` trigger comes
  later, letting a project start an agent from its own automation with its set's token.
- Today's files (`set.yaml`, `tools/`, `agents/`) map one to one onto these. They stay accepted
  while projects move over, then go.

## The API

All of it is under `/apis/harness.openp41ge.dev/v1`, with a bearer token.

| Call | Who | What |
| --- | --- | --- |
| `PUT /sets/{set}` | its token | Applies every manifest of the set, all or nothing, after the same checks as today. `?dryRun=true` says what would change and changes nothing. Anything of the set not sent is removed only with `?prune=true`. |
| `GET /sets/{set}` | its token, admin | The set's manifests, as applied, so they can be exported or compared. |
| `PUT /sets/{set}/secrets/{name}` | its token | Sets a credential: its bytes, up to 64 KiB. |
| `GET /sets/{set}/secrets` | its token, admin | Each credential's name, whether it's set, and when. Never its value. |
| `DELETE /sets/{set}/secrets/{name}` | its token | Removes one. |
| `POST /sets`, `DELETE /sets/{set}` | admin | Creates or removes a set. Removing one stops its tool servers and deletes its secrets. |
| `POST /sets/{set}/tokens`, `DELETE .../tokens/{id}` | admin | Issues a set's token, shown once, or revokes one. |

Each apply is committed to the host's config repo, as submissions are now, with the set and the
token's id in the commit, so every change to an agent's powers is on record. Secrets are never
committed.

`deploy/submit.sh` becomes a client of this API, so there is one way in.

## Security

- **A set's token can change what that set's agents may do,** and plant its keys. It can't widen
  anything beyond the set: tools come only from the set's own tool servers, the base policies are
  always on, and every container is made from the manager's fixed templates.
- **The admin token** is made by the manager the first time it starts, kept on the host like the
  manager's own, and read by the deployment over SSH, so no one places it. It's never given to a
  project.
- **A registry is trusted for what it serves.** An image is named by its digest, so the harness runs
  exactly what the set's token applied: a tag moved on in the registry changes nothing here. A
  registry, or a project's CI, that's compromised can still publish a bad image, but it only runs
  once a set's token applies its digest, and only with that set's tools and credentials.
- **The manager would write secrets,** so it gets the secrets folder read-write. It already
  controls Docker, which is root on the host, so this gives it no more than it has.
- **Wrong tokens are slowed down,** as the panel's password is.
- **Every apply, secret change and token change is logged** by the manager, without values.

## Images

A project's CI builds its tool server's image from its own sources and publishes it to a
registry, such as GitLab's for a project on GitLab (the user's choice, 2026-12-25). Its manifest
names the image by digest, and the set's pull credential, a secret like any other.

When a set is applied, the manager pulls each image it doesn't have, checks the digest, and starts
the tool server from it. If the pull fails, the apply fails and nothing changes. Images are pulled
by the host's Docker, which so needs to reach the registry; agents and tool servers still can't
reach the internet unless their config allows it.

This replaces `sources` building images on the host, retired on 27 December (the user's choice):
a business builds, publishes and applies its own.

## Steps

1. Manifests: parsing, checking, and mapping today's files onto them. The store, per set, kept in
   the host's config repo.
2. The API: apply, dry run, prune and get, with set and admin tokens, through the panel's port.
3. Secrets through the API.
4. Images pulled from registries, by digest, with each set's pull credential.
5. `deploy/submit.sh` as a client. The user's deployment moves over; a business's own set moves
   when that business's repo changes.
6. Later: webhook triggers.

## Triggers, later

Not to build yet (the user's view, 2026-12-25: only speculating on what other triggers could
exist). What's agreed so far:

- **One trigger an agent, in all** (the user's choice, 2026-12-25): a schedule or another kind,
  never two. `triggers` stays a list, so other kinds sit beside `schedule` without a new format.
- **Kinds to come** (the user's ideas): `after`, when another agent's run ends (finished, failed or
  either), such as a failure starting an agent that reviews it; and `webhook`, a project's own
  automation starting an agent through the API with its set's token.
- For `after`, still to decide: what the new run is told of the one that ended (facts only, such
  as its id, outcome and error, with the record read through the business's own tool, is the
  likeliest). Whatever's decided: the same set only, and no loops (a chain that comes back round
  is refused when applied).
