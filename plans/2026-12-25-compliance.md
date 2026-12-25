# Checking a project's config and tool servers before they reach a harness

Written 25 December 2026. Not built yet.

## What it's for

A project that runs agents on a harness keeps its manifests and builds its tool servers' images in
its own repo (plans/2026-12-25-config-api.md). Today it only learns something's wrong when it
applies to a harness, and a dry run needs the harness's local network. This is a package the
project runs anywhere, in its own CI or on a laptop, to check both before they get there (the
user's idea, 2026-12-25: an npm package to start, not limited to it, published from GitHub Actions).

It checks two things:

1. **Manifests**: that they're what a harness will accept.
2. **Tool servers**: that an image does what its manifest says, its tools and their results.

It never replaces the harness's own checks: an apply is checked again, whatever was checked
before.

## Manifests

- **Their shape, as JSON Schema**, one schema per kind (`Set`, `ToolServer`, `Agent`) under
  `harness.openp41ge.dev/v1`. Editors can use it too, for completion and errors while the YAML is
  typed (`# yaml-language-server: $schema=...`).
- **What a schema can't say**, checked by code: an agent names only its own set's tool servers,
  `record_to` names a tool of kind `record`, tool servers use only the set's credentials, an image
  with a pull secret is named by its digest, a cron expression is valid, one trigger an agent.
- **One source.** The schemas are kept in this repo, beside the Python checks they mirror. A shared
  suite of manifests, each valid or with the error it must give, is run against both the Python
  checks and the package's, so the two can't drift: a change to one fails the tests until the other
  matches.

## Tool servers

Run against the project's image, started as the harness starts it (sealed, as `launcher.py`'s
template), with the set's credentials replaced by whatever the project points it at.

**Its tools**, from the manifest alone:

- the healthcheck answers 2xx within its timeout;
- MCP lists exactly the tools the manifest declares, no more and no fewer;
- each has a description and an input schema that's valid JSON Schema (the model sees both).

**Its results**, also from the manifest alone:

- a call returns text content, and an error is marked as one rather than thrown;
- a call whose arguments don't match the schema is refused cleanly;
- a result over the 20,000 characters the manager passes on is warned about (it would be cut);
- the record tool takes an event, keeps a repeated `run` and `seq` once, and answers within the
  30 seconds the manager waits for it.

**Whether a result is right**, from the project's own examples (optional): a file beside the
manifests of calls to make, each a tool, its arguments, and what its result should contain or that
it's an error. They run against the image, with test credentials or a stand-in for a real account:
the project's choice.

**What it can't prove**: that a `read` tool changes nothing, or that a tool only returns data and
never acts as an agent (the user's rule, 2026-12-24). Those are behaviour, not shape; the policy
reviewer and each tool's kind cover them when it runs.

## The package

- **npm first** (the user's choice, 2026-12-25): `@openp41ge/harness-compat-test-utils` (the
  user's name for it, 2026-12-25), one package holding the schemas and a CLI,
  `check manifests <files>` and `check tool-server <manifest> <image> [--examples <file>]`. The tool
  server check needs Docker where it runs.
- **The schemas at a stable address** too, on the website, for editors and other languages.
- **Others later**, such as a Python package, which could run the harness's own checks with nothing
  to keep in step.
- **Published from GitHub Actions** (the user's choice, 2026-12-25), with npm's trusted publishing
  (the workflow proves who it is to npm, so no token is kept anywhere: nothing placed by hand) and
  provenance, so anyone can see which commit a version was built from. A version is published
  from a tag, and its schemas' `apiVersion` is in its name, so v1 manifests keep a v1 checker.
- **Nothing private in it**: generic examples only, as the rest of this repo.

## Open questions

- GitHub Actions has no credits on the account the user's other repos use: publishing from it waits
  on that, or on openp41ge's own organisation having them.

## Steps

1. The JSON Schemas, and the shared suite run against the Python checks.
2. The package's manifest checks, run against the same suite.
3. The tool server checks: tools, results, the record tool, then the project's examples.
4. The website serving the schemas.
5. Publishing from GitHub Actions, once it can run.
