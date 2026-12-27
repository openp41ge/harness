# @openp41ge/harness-compat-test-utils

Checks a project's manifests and tool servers against what an
[openp41ge harness](https://github.com/openp41ge/harness) accepts, before they reach one: in the
project's own CI, or on a laptop. A harness checks every apply again whatever was checked before,
so this is for finding out sooner, not instead.

```sh
npx @openp41ge/harness-compat-test-utils manifests harness/          # every YAML file in a folder
npx @openp41ge/harness-compat-test-utils tool-server harness/shop.yaml --name logs \
    --image registry.example.com/shop/logs-tool:candidate --examples harness/logs.examples.yaml
```

The command is `harness-compat` once it's installed (`npm i -D @openp41ge/harness-compat-test-utils`).
It exits 0 when everything passes and 1 when anything fails; `--json` gives the result as JSON.

## Manifests

A project applies each of its sets to a harness's config API as manifests, several to a file
between `---` lines:

```yaml
apiVersion: harness.openp41ge.dev/v1
kind: Set
metadata: {name: example-shop}
spec:
  description: An example shop.
  timezone: Europe/London            # an IANA time zone: the set's schedules run in it
  details: {network: ...}            # what the policy reviewer is told about the business
  credentials: [registry, logs-reader]
---
apiVersion: harness.openp41ge.dev/v1
kind: ToolServer
metadata: {name: logs, set: example-shop}
spec:
  image: registry.example.com/shop/logs-tool@sha256:...   # by digest, as the project's CI published it
  pull_secret: registry              # the set's credential it's pulled with
  tools: {read_entries: read, record: record}
  credentials: [logs-reader]         # mounted read-only at /run/secrets/<name>
  healthcheck: {path: /health}       # timeout_seconds if not 60
  egress: [logging.googleapis.com]   # the hosts it may reach, if any (host, host:port or *.domain)
---
apiVersion: harness.openp41ge.dev/v1
kind: Agent
metadata: {name: nightly-check, set: example-shop}
spec:
  instructions: ...                # its one job: the agent's only prompt
  tools: [logs]
  record_to: logs.record
  triggers:
    - schedule:
        cron: "0 4 * * *"
        catch_up_window: 2h          # made up once if the harness was down when it came due (optional)
```

`harness-compat manifests` checks:

- **their shape**, against the JSON Schemas in `schemas/v1`, also served at
  `https://openp41ge.dev/harness/schemas/v1/` for editors and other languages: a manifest's first
  line `# yaml-language-server: $schema=https://openp41ge.dev/harness/schemas/v1/manifest.schema.json`
  gets it checked and completed as it's typed;
- **what a schema can't say**: an agent names only its own set's tool servers, and policies
  namespaced as `<namespace>/<name>`, of which those in `openp41ge/` must be the harness's own and
  those in its set's namespace (`<set>/<name>`) one of the set's own Policy manifests (a
  deployment's own namespaces are its to check); no set is named `openp41ge`; `record_to` names a tool of kind `record`, and `report_to`, if given, one of kind `report`; tool servers use only their set's
  credentials; an image with a pull secret is named by its digest; a schedule is five cron fields;
  one trigger an agent; a catch-up window is at most 7 days; each set comes with its Set.

Each problem names its rule (`RULES` in `src/manifests.js`). The harness runs the same cases
(`cases/manifests.yaml`) against its own checks, so the two agree.

## Tool servers

A tool server is an image serving MCP over streamable HTTP on port 8000 (at `/mcp`), and its
healthcheck on the same port. `harness-compat tool-server` starts the image as a harness does:
read-only, no privileges, as user 65534, with its manifest's `env` and `HARNESS_SET`,
`HARNESS_MODEL` and `HARNESS_TOOL_PORT`, its credentials at `/run/secrets/<name>`
(`--secret <name>=<file>` for each, or an empty file in its place), and its port published on this
computer only. Docker is needed; `--url <url>` checks one already running instead.

It checks:

- **its healthcheck** answers 2xx within its timeout;
- **its tools**: exactly those its manifest declares, each with a description and an input schema
  that's valid JSON Schema;
- **wrong arguments are refused**: a tool called without its required arguments refuses;
- **its record tool** takes the manager's event (`{run, set, agent, seq, event}`), the same event
  again (the manager sends a repeat when it isn't sure the first arrived; your store should keep it
  once), and the next, each within 30 seconds;
- **your examples**, if you give them: calls with what their results should hold.

```yaml
# logs.examples.yaml
examples:
  - tool: read_entries
    arguments: {since: "1h"}
    expect: {error: false, contains: ["entries"]}     # also: matches: <regular expression>
  - tool: read_entries
    arguments: {since: "forever"}
    expect: {error: true}
```

A result over 48,000 characters is warned about: a harness reviews that much of a result before the
agent reads it, and a longer one stops the run. Return results in pages or batches.

What it can't prove: that a `read` tool changes nothing, or that a tool only returns data and never
acts as an agent. Those are behaviour; a harness's policy reviewer and each tool's kind cover them
as it runs.

## From code

```js
import { checkTexts, checkToolServer, schemas, RULES } from '@openp41ge/harness-compat-test-utils';

const { problems } = checkTexts([yamlText]);
const { ok, checks } = await checkToolServer(spec, { image, examples });
```

## Versions

The package's major version follows the manifests' `apiVersion`: 1.x checks
`harness.openp41ge.dev/v1`.

1.3.0 takes `message` out of a schedule, and refuses it: an agent does one thing, said once in its
`instructions`, its only prompt, and each run starts with a line from the harness saying what
started it and when. Move a schedule's message into the agent's instructions.

1.7.1 warns of tool results over 48,000 characters, the most a harness reviews before a run is
stopped (it warned at 20,000, which was out of date).

1.7.0 adds the `Policy` kind: a set's own policies, `<set>/<name>`, applied with the set and named
only by its own agents. No set may be named `openp41ge`.

1.6.0 adds `report_to` and the tool kind `report`: a tool told when a run stops or fails.

1.5.0 adds the base policy `openp41ge/injection`, which reviews what tools return before an agent
reads it; it needs nothing of a manifest.

1.4.0 makes a tool server's `egress` a list of the hosts it may reach, through the harness's egress
relay alone, and refuses `egress: true`: list the hosts instead (`logging.googleapis.com`,
`db.example.com:5432`, `*.example.com`). Each call's connections go in its record, unless an agent's
`keep` says `connections: false`.
