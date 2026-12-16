# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# Opt-in Agent Assist Companion Agent infrastructure (disabled by default).

locals {
  agent_assist_runtime_enabled = var.enable_agent_assist && trimspace(var.agent_assist_conversation_profile_id) != ""
}

resource "google_project_service_identity" "dialogflow_sa" {
  count      = var.enable_agent_assist ? 1 : 0
  provider   = google-beta
  project    = var.project_id
  service    = "dialogflow.googleapis.com"
  depends_on = [google_project_service.dialogflow_googleapis_com]
}

resource "google_pubsub_topic" "agent_assist_companion_events" {
  count      = var.enable_agent_assist ? 1 : 0
  name       = "agent-assist-companion-events"
  project    = var.project_id
  depends_on = [google_project_service.pubsub_googleapis_com]
}

resource "google_pubsub_subscription" "agent_assist_companion_sub" {
  count                      = var.enable_agent_assist ? 1 : 0
  name                       = "agent-assist-companion-sub"
  topic                      = google_pubsub_topic.agent_assist_companion_events[0].name
  project                    = var.project_id
  ack_deadline_seconds       = 60
  retain_acked_messages      = false
  message_retention_duration = "86400s"
}

resource "google_pubsub_topic_iam_member" "dialogflow_pubsub_publisher" {
  count   = var.enable_agent_assist ? 1 : 0
  project = var.project_id
  topic   = google_pubsub_topic.agent_assist_companion_events[0].name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${google_project_service_identity.dialogflow_sa[0].email}"
}

resource "google_pubsub_subscription_iam_member" "banking_service_pubsub_subscriber" {
  count        = var.enable_agent_assist ? 1 : 0
  project      = var.project_id
  subscription = google_pubsub_subscription.agent_assist_companion_sub[0].name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:${google_service_account.banking_service_account.email}"
}

resource "google_pubsub_subscription_iam_member" "banking_service_pubsub_viewer" {
  count        = var.enable_agent_assist ? 1 : 0
  project      = var.project_id
  subscription = google_pubsub_subscription.agent_assist_companion_sub[0].name
  role         = "roles/pubsub.viewer"
  member       = "serviceAccount:${google_service_account.banking_service_account.email}"
}

resource "google_project_iam_member" "dialogflow_sa_aiplatform" {
  count   = var.enable_agent_assist ? 1 : 0
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_project_service_identity.dialogflow_sa[0].email}"
}

resource "google_project_iam_member" "banking_sa_dialogflow_admin" {
  count   = var.enable_agent_assist ? 1 : 0
  project = var.project_id
  role    = "roles/dialogflow.admin"
  member  = "serviceAccount:${google_service_account.banking_service_account.email}"
}
