# Config through an API, as Kubernetes' control plane

Written 25 December 2026. Not built yet.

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
  image: ...              # see Images, below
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
    - schedule: { cron: "0 4 * * *", message: "Check last night's logs." }
```

- A Secret is applied separately (`PUT .../secrets/<name>`), never inside a manifest. That keeps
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
- **The admin token** is kept on the host like the manager's, and is never given to a project.
- **The manager would write secrets,** so it gets the secrets folder read-write. It already
  controls Docker, which is root on the host, so this gives it no more than it has.
- **Wrong tokens are slowed down,** as the panel's password is.
- **Every apply, secret change and token change is logged** by the manager, without values.

## Images

A tool server's image must be built from the project's own sources, with nothing downloaded at
run time (the user's rule). Today `sources` names a repo and commit, and the deploy builds the
image on the host and runs its tests with no network. Two ways to do that through the API:

1. **The project uploads its built image** (`docker save`) to its set, and manifests name it by
   digest. The harness loads it, runs its tests with no network, and refuses it if they fail.
   It needs no access to the project's repo. This is the recommended way.
2. **The harness builds it** from a repo and commit the manifest names, as `sources` does. That
   needs a key to each project's repo on the host.

This is open, for the user.

## Steps

1. Manifests: parsing, checking, and mapping today's files onto them. The store, per set, kept in
   the host's config repo.
2. The API: apply, dry run, prune and get, with set and admin tokens, through the panel's port.
3. Secrets through the API.
4. Images through the API, once the user chooses how.
5. `deploy/submit.sh` as a client. The user's deployment moves over; a business's own set moves
   when that business's repo changes.
6. Later: webhook triggers.
