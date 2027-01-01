terraform {
  required_version = ">= 1.7.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 7.0, < 8.0"
    }
  }
}
variable "project_id" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{3,19}-niziri-qa$", var.project_id))
    error_message = "Use a separate project whose ID ends in -niziri-qa."
  }
}
variable "region" {
  type    = string
  default = "us-east1"
}
variable "enable_synthetic_resources" {
  type    = bool
  default = false
}
provider "google" {
  project = var.project_id
  region  = var.region
}
locals {
  n = var.enable_synthetic_resources ? 1 : 0
  apis = toset([
    "compute.googleapis.com", "servicenetworking.googleapis.com",
    "sqladmin.googleapis.com", "redis.googleapis.com", "run.googleapis.com",
    "storage.googleapis.com", "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com", "cloudscheduler.googleapis.com",
    "iam.googleapis.com", "logging.googleapis.com"
  ])
  identities = toset(["api", "worker", "cleanup", "migrate", "scheduler", "gateway"])
  secrets = {
    "db-runtime-dsn" = ["api", "worker", "cleanup"]
    "db-admin-dsn"   = ["migrate"]
    "sql-ca"         = ["api", "worker", "cleanup", "migrate"]
    "redis-dsn"      = ["api"]
    "redis-ca"       = ["api"]
    "jwt"            = ["api"]
    "delivery"       = ["api"]
    "gateway"        = ["api", "gateway"]
    "gateway-basic"  = ["gateway"]
  }
  secret_grants = flatten([
    for secret, identities in local.secrets : [
      for identity in identities : { secret = secret, identity = identity }
    ]
  ])
}
resource "google_project_service" "api" {
  for_each           = var.enable_synthetic_resources ? local.apis : toset([])
  service            = each.key
  disable_on_destroy = false
}
resource "google_compute_network" "private" {
  count                   = local.n
  name                    = "niziri-qa"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.api]
}
resource "google_compute_subnetwork" "run" {
  count                    = local.n
  name                     = "niziri-qa-run"
  ip_cidr_range            = "10.82.0.0/24"
  network                  = google_compute_network.private[0].id
  region                   = var.region
  private_ip_google_access = true
}
resource "google_compute_global_address" "services" {
  count         = local.n
  name          = "niziri-qa-services"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 16
  network       = google_compute_network.private[0].id
}
resource "google_service_networking_connection" "private" {
  count                   = local.n
  network                 = google_compute_network.private[0].id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.services[0].name]
}
resource "google_sql_database_instance" "private" {
  count               = local.n
  name                = "niziri-qa-pg18"
  database_version    = "POSTGRES_18"
  region              = var.region
  deletion_protection = true
  depends_on          = [google_service_networking_connection.private]
  settings {
    tier              = "db-custom-1-3840"
    availability_type = "ZONAL"
    disk_size         = 20
    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.private[0].id
      ssl_mode        = "ENCRYPTED_ONLY"
    }
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      transaction_log_retention_days = 7
      backup_retention_settings {
        retained_backups = 7
        retention_unit   = "COUNT"
      }
    }
  }
}
resource "google_sql_database" "synthetic" {
  count    = local.n
  name     = "niziri_synthetic"
  instance = google_sql_database_instance.private[0].name
}
resource "google_redis_instance" "private" {
  count                   = local.n
  name                    = "niziri-qa-cache"
  region                  = var.region
  tier                    = "BASIC"
  memory_size_gb          = 1
  redis_version           = "REDIS_7_2"
  authorized_network      = google_compute_network.private[0].id
  connect_mode            = "PRIVATE_SERVICE_ACCESS"
  auth_enabled            = true
  transit_encryption_mode = "SERVER_AUTHENTICATION"
  depends_on              = [google_service_networking_connection.private]
}
resource "google_storage_bucket" "ephemeral" {
  count                       = local.n
  name                        = "${var.project_id}-niziri-synthetic"
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  depends_on                  = [google_project_service.api]
  versioning {
    enabled = false
  }
  soft_delete_policy {
    retention_duration_seconds = 0
  }
  lifecycle_rule {
    condition {
      age            = 1
      matches_prefix = ["ephemeral-analysis/"]
    }
    action {
      type = "Delete"
    }
  }
}
resource "google_artifact_registry_repository" "images" {
  count         = local.n
  repository_id = "niziri-qa"
  location      = var.region
  format        = "DOCKER"
  depends_on    = [google_project_service.api]
}
resource "google_service_account" "runtime" {
  for_each     = var.enable_synthetic_resources ? local.identities : toset([])
  account_id   = "niziri-qa-${each.key}"
  display_name = "Niziri synthetic ${each.key}"
  depends_on   = [google_project_service.api]
}
resource "google_project_iam_custom_role" "ephemeral" {
  count       = local.n
  role_id     = "niziriSyntheticObjects"
  title       = "Niziri synthetic ephemeral object operations"
  permissions = ["storage.objects.create", "storage.objects.get", "storage.objects.delete"]
  depends_on  = [google_project_service.api]
}
resource "google_storage_bucket_iam_member" "storage" {
  for_each = var.enable_synthetic_resources ? toset(["api", "worker", "cleanup"]) : toset([])
  bucket   = google_storage_bucket.ephemeral[0].name
  role     = google_project_iam_custom_role.ephemeral[0].name
  member   = "serviceAccount:${google_service_account.runtime[each.key].email}"
}
resource "google_secret_manager_secret" "empty" {
  for_each  = var.enable_synthetic_resources ? toset(keys(local.secrets)) : toset([])
  secret_id = "niziri-qa-${each.key}"
  replication {
    auto {}
  }
  depends_on = [google_project_service.api]
}
resource "google_secret_manager_secret_iam_member" "specific" {
  for_each = var.enable_synthetic_resources ? { for grant in local.secret_grants : "${grant.secret}/${grant.identity}" => grant } : {}
  secret_id = google_secret_manager_secret.empty[each.value.secret].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime[each.value.identity].email}"
}
output "database_private_ip" {
  value = local.n == 1 ? google_sql_database_instance.private[0].private_ip_address : null
}
output "redis_private_ip" {
  value = local.n == 1 ? google_redis_instance.private[0].host : null
}
output "redis_tls_port" {
  value = local.n == 1 ? google_redis_instance.private[0].port : null
}
output "bucket" {
  value = local.n == 1 ? google_storage_bucket.ephemeral[0].name : null
}
