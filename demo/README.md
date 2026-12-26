# Demo

A small, complete example of what you push to an openp41ge harness: one tool server, one agent,
and the manifests that tie them together. Use it to try a harness out, or copy this folder to
start your own.

The agent wakes every six hours, asks its tool server for the time, saves a note of it, and says
how many notes it has. Nothing needs credentials, and nothing is kept once the tool server stops,
which it does after each run, so each run starts with no notes.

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

The first run happens at the next 00:00, 06:00, 12:00 or 18:00 UTC. The harness's panel shows it.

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
