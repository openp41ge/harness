output "email" {
  description = "The account's address, which the tool server's key belongs to."
  value       = google_service_account.default.email
}
