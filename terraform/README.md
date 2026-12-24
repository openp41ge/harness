# A tool server's Google Cloud account

`modules/tool-server-access/` makes one service account per tool server, with the least it needs for
its one job (the user's rule, 2026-12-23), and only these grants, each named exactly:

- Logs View Accessor on named log views, with a condition naming each view;
- BigQuery Data Viewer on named datasets;
- BigQuery Job User in one project, to run its queries there.

It has no input for anything else. No key is ever made by Terraform (a key in state would sit there
in plain text): make it with `gcloud`, piped straight to the harness's host, into
`$HARNESS_HOME/secrets/<set>/<credential>`.

Each credential set's root (its own state, its business's projects, views and accounts) is kept in
the deployment's or the business's own private repo, never here, using this module:

```hcl
module "log_review" {
  source = "git::<this repo>//terraform/modules/tool-server-access?ref=<version>"

  project_id   = "acme-admin"
  account_id   = "log-review"
  display_name = "Log review"
  description  = "Reads production's function logs."
  log_views    = [{ project = "acme-production", bucket = "_Default", view = "app-functions" }]
}
```
