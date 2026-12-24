variable "project_id" {
  description = "The project the account lives in."
  type        = string
}

variable "account_id" {
  description = "The account's name, before @ (6 to 30 characters)."
  type        = string
}

variable "display_name" {
  type = string
}

variable "description" {
  type = string
}

variable "log_views" {
  description = "Log views it may read, each named exactly."
  type = list(object({
    project  = string
    location = optional(string, "global")
    bucket   = string
    view     = string
  }))
  default = []
}

variable "bigquery_datasets" {
  description = "BigQuery datasets it may read."
  type = list(object({
    project = string
    dataset = string
  }))
  default = []
}

variable "query_project" {
  description = "The project its BigQuery queries run in, if it runs any."
  type        = string
  default     = null
}
