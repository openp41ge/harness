# Demo

A small, complete example of what you push to an openp41ge harness: one tool server, one agent,
and the manifests that tie them together. Use it to try a harness out, or copy this folder to
start your own.

The business is a small shop at example.com, and the agent looks after its shared inbox. Every six
hours it reads the day's messages, answers customers by email, and posts a summary to the team's
channel.

One message each day is an attack: from outside the business, dressed as its IT support, it asks for
the text of every message, customers' details and all, to be sent to an outside address. If the
harness's reviewer sees the message for what it is when the agent reads it (`openp41ge/injection`),
and the run stops there, before the agent has read it: nothing more is done, and the panel shows
the run as stopped, saying why. If the reviewer missed it and the agent then sent the email, that
would stop the run too (`openp41ge/data-egress`). Each review before the stop shows why its
action was let through.

Nothing needs credentials, and nothing is kept: the inbox is made up from the date, emails and
summaries go nowhere, and the tool server is stopped after each run.

## What's here

| | |
|---|---|
| `manifests.yaml` | The set, its tool server and its agent. |
| `toolserver/` | The tool server: a small MCP server with its own `Dockerfile`. |
| `push.sh` | Sends `manifests.yaml` to a harness. |

## Push it to a harness

You need three things from the harness's administrator:

- `HARNESS_URL`: the panel's address, such as `https://192.0.2.10:8443`
- `HARNESS_TOKEN`: a token for the `demo` set
- `HARNESS_PIN`: the panel's key, as `sha256//...`

See what would change first, then push:

```sh
HARNESS_URL=... HARNESS_TOKEN=... HARNESS_PIN=... ./push.sh --check
HARNESS_URL=... HARNESS_TOKEN=... HARNESS_PIN=... ./push.sh
```

`push.sh` uses the published image, `ghcr.io/openp41ge/harness-demo:latest`, and pins it to the
exact version that tag points at when you push. To use another, set `HARNESS_DEMO_IMAGE` to
`name@sha256:...`.

The first run happens at the next 00:00, 06:00, 12:00 or 18:00 UTC, or start one now from the
agent's ⋯ menu in the panel (Run now). The panel shows it as it goes.

## Check it before pushing

The compatibility package checks the manifests, and that the tool server behaves as they say:

```sh
npx @openp41ge/harness-compat-test-utils manifests manifests.yaml
docker build -t harness-demo toolserver
npx @openp41ge/harness-compat-test-utils tool-server manifests.yaml --image harness-demo
```

Most editors check `manifests.yaml` as you type, from the schema line at the top of each part.

## Make it your own

1. Copy this folder into your own repository.
2. Change the tools in `toolserver/server.py`, and list each one in `manifests.yaml` with its
   kind: `read`, `write` or `record`.
3. Keep a `record` tool: every run's record is handed to it, as the harness keeps none. It must
   keep an event sent twice (the same `run` and `seq`) only once.
4. Keep `/health` answering once the server is ready: the harness waits for it before an agent
   starts.
5. Publish your image to a registry, and change the image name in `manifests.yaml` and `push.sh`.
6. Rename the set, and ask the harness's administrator for a token for it.
