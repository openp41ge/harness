# One tool server's service account, and the narrow access it needs for its one job (the user's
# rule, 2026-12-23: the least needed for one specific job, no general permissions). It can be
# given only these, each named exactly:
#   - Logs View Accessor on named log views, with a condition naming each view;
#   - BigQuery Data Viewer on named datasets;
#   - BigQuery Job User in one project, to run its queries there.
# There's no input for any other role. No key is made here (a key in state would sit there in
# plain text): it's made with gcloud, straight onto the harness's host (terraform/README.md).

terraform {
  required_providers {
    google-beta = {
      source = "hashicorp/google-beta"
    }
  }
}

resource "google_service_account" "default" {
  provider     = google-beta
  project      = var.project_id
  account_id   = var.account_id
  display_name = var.display_name
  description  = var.description
}

locals {
  member = "serviceAccount:${google_service_account.default.email}"
  views  = { for view in var.log_views : "${view.project}/${view.bucket}/${view.view}" => view }
}

resource "google_project_iam_member" "log_view" {
  provider = google-beta
  for_each = local.views

  project = each.value.project
  role    = "roles/logging.viewAccessor"
  member  = local.member

  condition {
    title      = "Only the ${each.value.view} log view"
    expression = "resource.name == \"projects/${each.value.project}/locations/${each.value.location}/buckets/${each.value.bucket}/views/${each.value.view}\""
  }
}

resource "google_bigquery_dataset_iam_member" "dataset" {
  provider = google-beta
  for_each = { for dataset in var.bigquery_datasets : "${dataset.project}/${dataset.dataset}" => dataset }

  project    = each.value.project
  dataset_id = each.value.dataset
  role       = "roles/bigquery.dataViewer"
  member     = local.member
}

# Running a query is a project role, but it reaches no data: what a query can read is only
# the datasets above.
resource "google_project_iam_member" "query" {
  provider = google-beta
  count    = var.query_project == null ? 0 : 1

  project = var.query_project
  role    = "roles/bigquery.jobUser"
  member  = local.member
}
