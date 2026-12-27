# Writing a tool server

A tool server is a business's own image that gives its agents their tools over MCP: what it must
serve, the container it runs in, its credentials and its way out.

## What it serves

- **MCP over streamable HTTP** at `http://<its host>:8000/mcp`. Only the manager talks to it: an
  agent never reaches a tool server, and the model only sees the tools the manifest lists.
- **A healthcheck** on the same port, at the path its manifest gives (such as `/health`), answered
  2xx once it's ready. A run waits for it (60 seconds unless `timeout_seconds` says otherwise)
  before the agent starts.
- **Each tool listed in its manifest**, with a description the model reads and a valid JSON Schema
  for its input. Tools it serves but the manifest doesn't list are never offered. Called without
  its required arguments, a tool must refuse rather than run.
- **A record tool** (kind `record`) that takes `{run, set, agent, seq, event}` and keeps a repeat
  of the same `run` and `seq` once, and optionally **a report tool** (kind `report`), told when a
  run stops or fails ([Records and reports](records.html)).

Tool servers fetch and record. They never call a model, and never act as an agent: a tool returns
data, and the agent decides what to do with it.

## Its container

Every tool server runs from the harness's own template, which no config can change:

- a read-only file system with a small writable `/tmp` (64 MB), running as an unprivileged user
  (65534), with no capabilities and no new privileges;
- up to 1 GB of memory, 2 CPUs and 128 processes;
- only its set's internal network: no other set's containers, no way out unless it has egress.

It starts when a run needs it and stops when no live run uses it, so nothing of one run is left
in it for the next. What a business keeps between runs goes to its own storage, never the tool
server's memory or disk. Two runs using it at once share it.

## Its environment

It's given its manifest's `env`, and `HARNESS_SET` (its set's name), `HARNESS_MODEL` (the model
agents run on) and `HARNESS_TOOL_PORT` (8000). With egress, `HTTPS_PROXY` and `HTTP_PROXY` point at
the egress relay.

## Credentials

Its manifest's `credentials` name secrets of its set, which the business sends through the config
API. Each is mounted read-only at `/run/secrets/<name>`, in that set's tool servers only. A private
image's registry login is a credential too (`pull_secret`), as JSON:
`{"username": "...", "password": "..."}`. Give each credential the least access its job needs:
a tool server that reads logs gets a credential that can only read those logs.

## Egress

Without `egress`, a tool server has no way out. With it, it lists the hosts it may reach:

```yaml
egress: [logging.googleapis.com, "api.example.com:8443", "*.example.org"]
```

`host` means port 443, `host:port` another port, and `*.domain` any name under one. The tool
server reaches them only through the harness's egress relay, an HTTP CONNECT proxy it's pointed at
with `HTTPS_PROXY` (and `HTTP_PROXY`); most HTTP and gRPC clients follow these, and one that
doesn't can't connect at all. On port 443 the TLS handshake must name the same host. The relay
never reaches the host's own addresses or a cloud's metadata service, and sees only where each
connection goes and how much moves, never what's in it.

Calls to a tool server with egress run one at a time. After each, what it connected to is reviewed
against the call before the agent sees the result: an unexpected host, or more data going out than
the call needs, stops the run.

## Results

What a tool returns is reviewed before the agent reads it, in up to four pieces of 12,000
characters: a longer result stops the run. Return what the job needs, in pages or batches, and
never more personal data than the task calls for.

## Building and naming its image

Build the image in the business's own CI, push it to a registry, and name it in the manifest by
digest (`name@sha256:<64 hex digits>`). The harness pulls it when the set is applied, and refuses
the apply if it can't. Once an apply names a new digest, the old image is removed from the host as
soon as no container uses it. Check the built image with the
[compatibility package](compat-package.html) first.
