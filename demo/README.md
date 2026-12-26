# The demo

A business's config, as small as one can be, kept the way a business keeps its own: in its own
folder (here, of the harness's repo; copy it out to start yours), pushed to a harness through its
config API with its set's own token. The harness installs nothing of its own: this is what's pushed
to try it out, and what checks the whole path does what it should (the user's choice, 2026-12-26).

- `toolserver/`: its tool server, an MCP server with no credentials (`now`, `save_note`,
  `list_notes`, and `record`, which its runs' records are handed to), standing alone: nothing from
  the harness is in it. CI (`.github/workflows/demo.yml`) builds it for Intel and Arm, checks it
  against `manifests.yaml` with `@openp41ge/harness-compat-test-utils`, and on master publishes it
  to `ghcr.io/openp41ge/harness-demo:latest`.
- `manifests.yaml`: the set, its tool server and its agent, which logs the time every six hours
  (made up once if the harness was down when it came due, within two hours).
- `push.sh`: applies the manifests, naming the image by the digest `:latest` has then, so what runs
  is exactly what was pushed:

  ```sh
  HARNESS_URL=https://<panel>:8443 HARNESS_TOKEN=hst_... HARNESS_PIN=sha256//... demo/push.sh [--check]
  ```

The set's token is made by the harness's administrator (`POST .../sets/demo/tokens`). From an
administrator's machine, `deploy/grant.sh <settings file> demo demo/push.sh` makes the set if
needed, a token for that one push, and revokes it after.
