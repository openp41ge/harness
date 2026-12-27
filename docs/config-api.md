# The config API and tokens

How a business applies its set, sends its secrets, and gets the token it does both with.

The config API is served at `/apis/harness.openp41ge.dev/v1` on the panel's address (HTTPS, port
8443), on the harness's local network only: a service outside that network, such as a hosted CI,
can't reach it, so a business's push runs from a computer on it. Every call takes a token:
`Authorization: Bearer <token>`.

## Tokens

There are two kinds:

- **A set's token** reaches that set alone: applying it, its secrets, reading its manifests and
  the policies. It's made in the admin panel's **Sets** section, with a note of what it's for, and
  shown once, as it's made: the harness keeps only its hash, so it can't be shown again. It
  expires after the time chosen as it's made, up to a year (30 days unless said), and is then
  refused. Keep it where the push runs, never in a repo, make a new one before it expires, and
  revoke it in the panel when it's done with.
- **The admin token** can do everything, including making sets and their tokens. It's made by the
  harness on first start and stays on its host; a deployment's scripts read it over ssh when they
  need it.

For a push run from the deployment's own computer, its `deploy/grant.sh` makes a set's token for
that one push, lasting an hour, and revokes it straight after, so no token is kept at all.

Wrong tokens are slowed down, as wrong passwords are, and every change is logged without values.

## Calls

| Call | Who | What |
| --- | --- | --- |
| `PUT /sets/{set}` | its token | Applies all of the set, all or nothing: the manifests are checked as the manager reads them, and its images pulled. `?dryRun=true` only says what would change; `?prune=true` lets it remove what isn't sent. |
| `GET /sets/{set}` | its token | The set's manifests, as applied. |
| `GET /sets` | any | The sets the token reaches. |
| `PUT /sets/{set}/secrets/{name}` | its token | A credential, up to 64 KiB, mounted read-only into the set's tool servers. Never returned. |
| `GET /sets/{set}/secrets` | its token | Each credential's name, whether it's set and since when. |
| `DELETE /sets/{set}/secrets/{name}` | its token | Removes one. |
| `POST /sets` `{"name"}`, `DELETE /sets/{set}` | admin | Makes or removes a set. |
| `POST /sets/{set}/tokens`, `GET` it, `DELETE .../tokens/{id}` | admin | Issues a set's token (shown once), lists or revokes them. It lasts `days` (1 to 365, 30 unless said) or `hours` (1 to 24), sent as JSON with an optional `label`. |
| `GET /policies`, `GET /policies/{namespace}/{name}` | any | The policies, and one's text. |
| `PUT /policies/{namespace}/{name}`, `DELETE` it | admin | Adds, changes or removes one of the deployment's policies. |

A set's own policies aren't sent here: they're `Policy` manifests in its apply.

## A push

A business's push script sends its secrets, then applies its manifests, given the API's address
and a token. The panel uses its own certificate, so pin its public key, or trust it on the
computer the push runs from.

```sh
api=https://<the panel's address>:8443/apis/harness.openp41ge.dev/v1
auth="Authorization: Bearer $HARNESS_TOKEN"

# Its secrets, from wherever the business keeps them.
curl -fsS -X PUT -H "$auth" --data-binary @registry-login.json \
  "$api/sets/example-shop/secrets/registry"

# Check, then apply, all of its manifests at once.
yaml='Content-Type: application/yaml'
curl -fsS -X PUT -H "$auth" -H "$yaml" --data-binary @manifests.yaml \
  "$api/sets/example-shop?dryRun=true"
curl -fsS -X PUT -H "$auth" -H "$yaml" --data-binary @manifests.yaml \
  "$api/sets/example-shop"
```

The answer says what was added, changed and removed. An apply that would remove something is
refused unless it's given `?prune=true`. Applying a set starts nothing: its agents run when their
triggers fire. The harness's own demo, in its repo under `demo/`, is a complete example.
