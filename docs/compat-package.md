# The compatibility package

`@openp41ge/harness-compat-test-utils` checks a business's manifests and tool servers against what
a harness accepts, before they reach one.

A harness checks every apply again whatever was checked before, so the package is for finding out
sooner, in a business's own CI or on a laptop. Passing it is the gate for bringing a business's
manifests in line: no one needs to look at the changes first.

```sh
# Every YAML file in a folder:
npx @openp41ge/harness-compat-test-utils manifests harness/

# A tool server's image, started as a harness starts it:
npx @openp41ge/harness-compat-test-utils tool-server harness/shop.yaml \
    --name logs --image registry.example.com/shop/logs:candidate \
    --examples harness/logs.examples.yaml
```

Installed (`npm i -D @openp41ge/harness-compat-test-utils`), the command is `harness-compat`. It
exits 0 when everything passes and 1 when anything fails; `--json` gives the result as JSON. Its
major version follows the manifests' `apiVersion`: 1.x checks `harness.openp41ge.dev/v1`.

## Manifests

`harness-compat manifests` checks each manifest against the JSON Schemas (also served at
[openp41ge.dev/harness/schemas/v1/](https://openp41ge.dev/harness/schemas/v1/manifest.schema.json)),
then what a schema can't say:

- an agent names only its own set's tool servers;
- policies are namespaced: those in `openp41ge/` must be the harness's own, and those in the set's
  namespace one of its own `Policy` manifests;
- `record_to` names a tool of kind `record`, and `report_to`, if given, one of kind `report`;
- tool servers use only their set's credentials, and an image with a pull secret is named by its
  digest;
- a schedule is five cron fields, one trigger an agent, a catch-up window at most 7 days;
- each set comes with its Set, and no set is named `openp41ge`.

Each problem names its rule. The harness runs the same shared cases against its own checks, so
the two agree.

## Tool servers

`harness-compat tool-server` starts the image as a harness does (read-only, no privileges, as user
65534, with its manifest's `env`, its credentials at `/run/secrets/<name>` from `--secret
<name>=<file>`, and its port published on this computer only), or checks one already running with
`--url`. Docker is needed to start an image. It checks:

- its healthcheck answers 2xx within its timeout;
- it offers exactly the tools its manifest declares, each with a description and a valid input
  schema;
- a tool called without its required arguments refuses;
- its record tool takes an event, the same event again, and the next;
- your examples, if you give them: calls with what their results should hold.

```yaml
# logs.examples.yaml
examples:
  - tool: read_entries
    arguments: {since: "1h"}
    # also: matches: <regular expression>
    expect: {error: false, contains: ["entries"]}
  - tool: read_entries
    arguments: {since: "forever"}
    expect: {error: true}
```

A result over 48,000 characters is warned about, as a harness stops a run for one.

What it can't prove is behaviour: that a `read` tool changes nothing, or that a tool only returns
data. A harness's reviews and each tool's kind cover those as it runs.

## From code

```js
import { checkTexts, checkToolServer, schemas, RULES }
  from '@openp41ge/harness-compat-test-utils';

const { problems } = checkTexts([yamlText]);
const { ok, checks } = await checkToolServer(spec, { image, examples });
```
