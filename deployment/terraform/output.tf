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

output "banking_interaction_artifacts_bucket" {
  value = google_storage_bucket.banking_interaction_artifacts.name
}

output "ccai_insights_artifacts_bucket" {
  value = google_storage_bucket.ccai_insights_artifacts.name
}

output "load_balancer_ip" {
  value       = var.deploy_cloud_run_services ? google_compute_global_address.lb_ip[0].address : null
  description = "The static IP address of the external load balancer."
}

output "region" {
  value = var.region
}

output "datastream_psc_network_attachment" {
  description = "Network attachment used by the managed Datastream PSC interface."
  value       = google_compute_network_attachment.datastream_psc.id
}

output "datastream_psc_subnet_cidr" {
  description = "Dedicated source range allocated to managed Datastream PSC interfaces."
  value       = google_compute_subnetwork.datastream_psc_subnet.ip_cidr_range
}

output "datastream_psc_private_connection" {
  description = "Terraform-managed Datastream PSC private connectivity resource."
  value       = google_datastream_private_connection.psc_connection.id
}

output "alloydb_iam_group_users" {
  description = "IAM groups reconciled as AlloyDB database groups by the release controller."
  value = distinct(concat(
    [for member in keys(local.db_iam_support_members) : split(":", member)[1] if split(":", member)[0] == "group"],
    [for member in keys(local.db_iam_viewer_members) : split(":", member)[1] if split(":", member)[0] == "group"],
  ))
}

output "docai_splitter_processor_id" {
  value       = google_document_ai_processor.master_splitter.id
  description = "The ID of the Document AI Master Splitter processor."
}

output "docai_w2_processor_id" {
  value       = google_document_ai_processor.w2_extractor.id
  description = "The ID of the Document AI W-2 Extractor processor."
}

output "docai_paystub_processor_id" {
  value       = google_document_ai_processor.paystub_extractor.id
  description = "The ID of the Document AI Paystub Extractor processor."
}

output "docai_bank_statement_processor_id" {
  value       = google_document_ai_processor.bank_statement_extractor.id
  description = "The ID of the Document AI Bank Statement Extractor processor."
}

output "banking_service_uri" {
  value = var.deploy_cloud_run_services == true ? google_cloud_run_v2_service.banking_service[0].urls[0] : null
}

output "banking_ui_uri" {
  value = var.deploy_cloud_run_services == true ? google_cloud_run_v2_service.banking_ui[0].urls[0] : null
}

output "cx_agent_studio_voice_agent_deployment_name" {
  description = "Configured CES voice-agent deployment promoted with the application release."
  value       = var.cx_agent_studio_voice_agent_deployment_name
}

output "gecx_location" {
  description = "CES location for the configured voice-agent deployment."
  value       = var.gecx_location
}

output "real_time_analytics_agent_name" {
  description = "Stable Gemini Data Analytics agent resource name deployed by the manual Cloud Build trigger."
  value       = "projects/${var.project_id}/locations/us/dataAgents/real-time-analytics"
}

output "gemini_enterprise_app_name" {
  description = "Gemini Enterprise app resource name when enabled for the environment."
  value       = try(google_discovery_engine_search_engine.gemini_enterprise["app"].name, null)
}

output "gemini_enterprise_console_url" {
  description = "Admin console URL for the Gemini Enterprise app. The dashboard exposes the generated end-user web app URL."
  value = var.gemini_enterprise_app == null ? null : (
    "https://console.cloud.google.com/gemini-enterprise/locations/us/engines/${var.gemini_enterprise_app.engine_id}/overview/dashboard?project=${var.project_id}"
  )
}

output "gemini_enterprise_web_url" {
  description = "Generated end-user web console URL for the Gemini Enterprise app."
  value       = local.gemini_enterprise_web_url
}

output "agent_assist_pubsub_topic" {
  description = "Pub/Sub topic ID for Agent Assist Companion Agent events when enabled."
  value       = var.enable_agent_assist ? google_pubsub_topic.agent_assist_companion_events[0].id : null
}

output "agent_assist_pubsub_subscription" {
  description = "Pub/Sub subscription ID for Agent Assist Companion Agent events when enabled."
  value       = var.enable_agent_assist ? google_pubsub_subscription.agent_assist_companion_sub[0].id : null
}
