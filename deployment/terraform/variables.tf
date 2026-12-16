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

variable "docai_location" {
  type        = string
  description = "The location for Document AI processors (e.g. 'us' or 'eu')"
  default     = "us"
}

variable "project_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "datastream_psc_subnet_cidr" {
  description = "Dedicated regional subnet used only by the managed Datastream PSC interface. It must not overlap application, peered, PSA, or Datastream-reserved ranges."
  type        = string
  default     = "10.3.0.0/28"

  validation {
    condition = (
      can(cidrhost(var.datastream_psc_subnet_cidr, 0)) &&
      can(tonumber(split("/", var.datastream_psc_subnet_cidr)[1])) &&
      tonumber(split("/", var.datastream_psc_subnet_cidr)[1]) >= 24 &&
      tonumber(split("/", var.datastream_psc_subnet_cidr)[1]) <= 28
    )
    error_message = "datastream_psc_subnet_cidr must be a valid IPv4 CIDR with a /24 through /28 prefix."
  }
}

variable "datastream_psc_producer_accept_lists" {
  description = "Datastream tenant project IDs or numbers discovered with the validate-only PSC helper and explicitly accepted by the network attachment."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for producer in var.datastream_psc_producer_accept_lists :
      can(regex("^([a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,})$", producer))
    ])
    error_message = "Datastream producer allowlist entries must be valid project IDs or project numbers."
  }
}

variable "alloydb_cpu_count" {
  description = "vCPU count for the AlloyDB primary instance. Lower environments may use 2; the prod-like environment should size from observed load."
  type        = number
  default     = 2
  validation {
    condition     = var.alloydb_cpu_count >= 2
    error_message = "AlloyDB requires at least 2 vCPUs for this deployment profile."
  }
}

variable "alloydb_availability_type" {
  description = "ZONAL for cost-conscious developer environments or REGIONAL for HA prod-like environments."
  type        = string
  default     = "ZONAL"
  validation {
    condition     = contains(["ZONAL", "REGIONAL"], var.alloydb_availability_type)
    error_message = "alloydb_availability_type must be ZONAL or REGIONAL."
  }
}

variable "alloydb_deletion_protection" {
  description = "Protect the AlloyDB cluster from accidental deletion after initial cutover."
  type        = bool
  default     = true
}

variable "release_manifest_reader_members" {
  description = "IAM members allowed to consume successful release manifests for promotion."
  type        = list(string)
  default     = []
}

variable "release_image_consumer_members" {
  description = "Deployment and runtime principals in promotion targets allowed to read qualified immutable images. Include the promotion Cloud Build service account and target Cloud Run service agent."
  type        = list(string)
  default     = []
}

variable "cloudbuild_source_bucket_name" {
  description = "Existing Cloud Build source staging bucket whose objects the custom Cloud Build service account must read for archive-based builds. Leave null when the environment never uses gcloud builds submit with uploaded source."
  type        = string
  default     = null
}

variable "zone" {
  type    = string
  default = "us-central1-c"
}

variable "deploy_cloud_build_triggers" {
  type    = bool
  default = false
}

variable "deploy_cloud_run_services" {
  type    = bool
  default = false
}

variable "audit_relay_enabled" {
  description = "Enable committed audit outbox publication from the scheduled relay."
  type        = bool
  default     = true
}

variable "audit_relay_batch_size" {
  description = "Maximum committed outbox rows published per scheduled relay execution."
  type        = number
  default     = 500
  validation {
    condition     = var.audit_relay_batch_size >= 1 && var.audit_relay_batch_size <= 1000
    error_message = "audit_relay_batch_size must be between 1 and 1000."
  }
}

variable "audit_relay_schedule" {
  description = "UTC Cloud Scheduler cadence for the bounded audit relay."
  type        = string
  default     = "* * * * *"
}

variable "audit_iceberg_catalog_id" {
  description = "Lakehouse runtime catalog identifier for catalog-native audit and journal history."
  type        = string
  default     = "nova-audit-lakehouse"
}

variable "audit_iceberg_commit_frequency_seconds" {
  description = "Managed Iceberg streaming commit frequency; batches events to limit snapshots and small files."
  type        = number
  default     = 60
}

variable "banking_service_image_url" {
  type    = string
  default = null
}

variable "banking_ui_image_url" {
  type    = string
  default = null
}

variable "iap_login_ui_image_url" {
  type    = string
  default = null
}

variable "enable_ccai" {
  type    = bool
  default = false
}

variable "console_viewer_group_join_url" {
  description = "The URL for joining the GCP Console Viewer group"
  type        = string
  default     = null
}

variable "ccai_company_id" {
  type    = string
  default = null
}

variable "ccai_host" {
  type    = string
  default = null
}

variable "custom_domain" {
  description = "The custom domain for the Load Balancer."
  type        = string
}

variable "set_cloud_run_audiences" {
  description = "Whether to set the Cloud Run audiences env variable."
  type        = bool
  default     = false
}

variable "github_app_installation_id" {
  type    = string
  default = null

  validation {
    condition     = var.deploy_cloud_build_triggers && var.manage_github_connection ? (var.github_app_installation_id != null && var.github_app_installation_id != "") : true
    error_message = "github_app_installation_id must be provided when deploy_cloud_build_triggers is true."
  }
}

variable "github_repo_remote_uri" {
  type    = string
  default = "https://github.com/GoogleCloudPlatform/fsi-gecx-bundle.git"

  validation {
    condition     = var.deploy_cloud_build_triggers ? (var.github_repo_remote_uri != null && var.github_repo_remote_uri != "") : true
    error_message = "github_repo_remote_uri must be provided when deploy_cloud_build_triggers is true."
  }
}

variable "github_connection_name" {
  type    = string
  default = "GoogleCloudPlatform"
}

variable "github_oauth_token_secret_name" {
  type = string

  validation {
    condition     = var.deploy_cloud_build_triggers ? (var.github_oauth_token_secret_name != null && var.github_oauth_token_secret_name != "") : true
    error_message = "github_oauth_token_secret_name must be provided when deploy_cloud_build_triggers is true."
  }
}

variable "manage_github_connection" {
  type    = bool
  default = false
}

variable "cx_agent_studio_deployment_name" {
  type    = string
  default = null
}

variable "cx_agent_studio_upload_tool_name" {
  type    = string
  default = null
}

variable "cx_agent_studio_populate_content_tool_name" {
  type    = string
  default = null
}

variable "cx_agent_studio_get_user_location_tool_name" {
  type    = string
  default = null
}

variable "governance_project_id" {
  type        = string
  description = "Project ID for centralized Data Catalog Taxonomies and Policy Tags. If omitted, defaults to var.project_id."
  default     = null
}

variable "use_external_identities" {
  type        = bool
  default     = false
  description = "Whether to enable the blocking functions in the agent. This cannot be enabled in Argolis as they require unauthenticated invocations as per https://www.npmjs.com/package/gcip-cloud-functions."
}

variable "enable_blocking_functions" {
  type        = bool
  default     = false
  description = "Whether to enable the blocking functions in the agent."
}

variable "repo_branch_expression" {
  type        = string
  description = "The target branch filter for Cloud Build triggers (e.g., ^main$ or ^feature/.*$)"
  default     = "^main$"
}

variable "repo_tag_expression" {
  type        = string
  description = "The target tag filter for Cloud Build triggers (e.g., ^v.*$)"
  default     = "^(\\d+)\\.(\\d+)\\.(\\d+)$"
}

variable "cloud_build_trigger_event" {
  type        = string
  description = "The event type to trigger Cloud Build runs. Allowed values: push_to_branch, push_to_tag"
  default     = "push_to_branch"

  validation {
    condition     = contains(["push_to_branch", "push_to_tag"], var.cloud_build_trigger_event)
    error_message = "The cloud_build_trigger_event variable must be either 'push_to_branch' or 'push_to_tag'."
  }
}

resource "terraform_data" "validate_blocking_functions" {
  lifecycle {
    precondition {
      condition     = !var.enable_blocking_functions || var.use_external_identities
      error_message = "enable_blocking_functions can only be set to true if use_external_identities is set to true."
    }
  }
}

resource "terraform_data" "validate_ccai" {
  lifecycle {
    precondition {
      condition     = !var.enable_ccai || (var.ccai_company_id != null && var.ccai_company_id != "" && var.ccai_host != null && var.ccai_host != "")
      error_message = "ccai_company_id and ccai_host must be provided when enable_ccai is true."
    }
  }
}

variable "gecx_agent_folder" {
  type    = string
  default = "Nova_Horizon_Bot_v2"
}

variable "voice_agent_video_model" {
  type        = string
  description = "The Gemini Live model to use for video mode"
}

variable "voice_agent_audio_model" {
  type        = string
  description = "The Gemini Live model to use for audio mode"
}

variable "cx_agent_studio_voice_agent_deployment_name" {
  type        = string
  description = "The target CX Agent Studio Application Deployment resource name for voice consultation"
  default     = null
}

variable "gecx_location" {
  type        = string
  description = "The location for GECX API endpoints (e.g. 'us' or 'eu')"
  default     = "us"
}

variable "banking_service_db_pool_size" {
  type        = number
  description = "Steady-state SQLAlchemy pool size per banking-service instance."
  default     = 24
}

variable "banking_service_db_max_overflow" {
  type        = number
  description = "Additional SQLAlchemy overflow connections allowed per banking-service instance."
  default     = 16
}

variable "banking_service_db_pool_timeout" {
  type        = number
  description = "Seconds to wait for a DB connection before failing fast."
  default     = 5
}

variable "banking_service_max_instance_request_concurrency" {
  type        = number
  description = "Maximum concurrent requests per banking-service Cloud Run instance."
  default     = 16
}

variable "voice_agent_max_instance_request_concurrency" {
  type        = number
  description = "Maximum simultaneous HTTP control requests per credit-support-agent instance."
  default     = 8

  validation {
    condition     = var.voice_agent_max_instance_request_concurrency >= 1
    error_message = "voice_agent_max_instance_request_concurrency must be at least 1."
  }
}

variable "voice_agent_cpu" {
  type        = number
  description = "vCPU allocated to each credit-support-agent Cloud Run instance. Qualify changes with separate audio and avatar probes."
  default     = 4

  validation {
    condition     = contains([1, 2, 4, 6, 8], var.voice_agent_cpu)
    error_message = "voice_agent_cpu must be one of 1, 2, 4, 6, or 8."
  }
}

variable "voice_agent_memory" {
  type        = string
  description = "Memory allocated to each credit-support-agent Cloud Run instance."
  default     = "4Gi"

  validation {
    condition     = can(regex("^[1-9][0-9]*(Mi|Gi)$", var.voice_agent_memory))
    error_message = "voice_agent_memory must be a positive Mi or Gi quantity, for example 4Gi."
  }
}

variable "voice_agent_request_timeout_seconds" {
  type        = number
  description = "Cloud Run timeout for credit-support-agent control and readiness requests. Live sessions continue in the always-allocated background runtime."
  default     = 300

  validation {
    condition     = var.voice_agent_request_timeout_seconds >= 15 && var.voice_agent_request_timeout_seconds <= 3600
    error_message = "voice_agent_request_timeout_seconds must be between 15 and 3600."
  }
}

variable "voice_agent_min_instances" {
  type        = number
  description = "Minimum warm credit-support-agent instances. Keep at least one because Live sessions outlive their start request."
  default     = 1

  validation {
    condition     = var.voice_agent_min_instances >= 1
    error_message = "voice_agent_min_instances must be at least 1."
  }
}

variable "voice_agent_max_instances" {
  type        = number
  description = "Maximum credit-support-agent instances. Tune only with deployed capacity evidence."
  default     = 5

  validation {
    condition     = var.voice_agent_max_instances >= var.voice_agent_min_instances
    error_message = "voice_agent_max_instances must be at least voice_agent_min_instances."
  }
}

variable "voice_agent_max_concurrent_sessions" {
  type        = number
  description = "Maximum weighted Live session capacity per credit-support-agent instance."
  default     = 4

  validation {
    condition     = var.voice_agent_max_concurrent_sessions >= 1
    error_message = "voice_agent_max_concurrent_sessions must be at least 1."
  }
}

variable "voice_agent_audio_session_capacity_units" {
  type        = number
  description = "Capacity units consumed by one Gemini Live audio session."
  default     = 1

  validation {
    condition = (
      var.voice_agent_audio_session_capacity_units >= 1 &&
      var.voice_agent_audio_session_capacity_units <= var.voice_agent_max_concurrent_sessions
    )
    error_message = "voice_agent_audio_session_capacity_units must be between 1 and the maximum weighted session capacity."
  }
}

variable "voice_agent_video_session_capacity_units" {
  type        = number
  description = "Capacity units consumed by one Live Avatar video session."
  default     = 4

  validation {
    condition = (
      var.voice_agent_video_session_capacity_units >= 1 &&
      var.voice_agent_video_session_capacity_units <= var.voice_agent_max_concurrent_sessions
    )
    error_message = "voice_agent_video_session_capacity_units must be between 1 and the maximum weighted session capacity."
  }
}

variable "data_generator_max_instance_request_concurrency" {
  type        = number
  description = "Maximum concurrent requests per data-generator Cloud Run instance."
  default     = 8
}

variable "data_generator_request_timeout" {
  type        = string
  description = "Timeout for a data-generator request."
  default     = "45s"
}

variable "data_generator_swipe_workflow_concurrency" {
  type        = number
  description = "Maximum number of concurrent swipe workflows dispatched by data-generator."
  default     = 1
}

variable "data_generator_cron_schedule" {
  type        = string
  description = "Cron schedule for background synthetic card activity."
  default     = "* * * * *"
}

variable "fraud_alert_lifecycle_schedule" {
  type        = string
  description = "Cron schedule for expiring stale open synthetic fraud alerts that received no customer response."
  default     = "*/10 * * * *"
}

variable "fraud_alert_no_response_max_age_minutes" {
  type        = number
  description = "Age in minutes after which open synthetic/demo fraud alerts are moved out of OPEN when no customer response arrived."
  default     = 30
}

variable "fraud_alert_lifecycle_batch_limit" {
  type        = number
  description = "Maximum number of open fraud alerts processed by each lifecycle sweep."
  default     = 100
}

variable "data_generator_pulse_window_seconds" {
  type        = number
  description = "Seconds over which each background synthetic card activity pulse is distributed."
  default     = 55
}

variable "data_generator_pulse_min_events" {
  type        = number
  description = "Minimum card events generated by each background synthetic activity pulse."
  default     = 5
}

variable "data_generator_pulse_max_events" {
  type        = number
  description = "Maximum card events generated by each background synthetic activity pulse."
  default     = 10
}

variable "data_generator_swipe_request_timeout_seconds" {
  type        = number
  description = "HTTP timeout in seconds for each synthetic swipe sub-request to banking-service."
  default     = 5
}

variable "data_generator_auto_paydown_max_accounts_per_pulse" {
  type        = number
  description = "Maximum credit accounts evaluated for auto-paydown after each background pulse."
  default     = 2
}

variable "data_generator_fraud_pattern_enabled" {
  type        = bool
  description = "Enable low-rate labeled fraud-pattern traffic during scheduled data-generator pulses."
  default     = false
}

variable "data_generator_fraud_pattern_rate" {
  type        = number
  description = "Probability that an admitted scheduled data-generator pulse includes fraud-pattern traffic when enabled."
  default     = 0.05
}

variable "data_generator_fraud_pattern_max_per_pulse" {
  type        = number
  description = "Maximum labeled fraud-pattern target cards per scheduled data-generator pulse."
  default     = 1
}

variable "data_generator_fraud_pattern_target_mode" {
  type        = string
  description = "Fraud-pattern target selection mode. Use eligible to preserve presenter and VIP exclusions."
  default     = "eligible"
}

variable "data_generator_operator_email_domains" {
  type        = list(string)
  description = "Email domains allowed to call the direct Data Generator operator control surface through IAP."
  default     = ["google.com", "gcp.solutions", "altostrat.com"]
}

variable "support_email_domains" {
  type        = list(string)
  description = "Email domains whose verified users are treated as banking-service support staff (supervisor queue, takeover, and customer-targeted support actions)."
  default     = ["google.com", "gcp.solutions", "altostrat.com"]

  validation {
    condition = length(var.support_email_domains) > 0 && alltrue([
      for domain in var.support_email_domains :
      can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", domain))
    ])
    error_message = "support_email_domains must be a non-empty list of lowercase domain names without '@'."
  }
}

variable "data_generator_synthetic_alert_followup_rate" {
  type        = number
  description = "Probability that a synthetic fraud-pattern alert receives a scheduled customer follow-up action."
  default     = 0.65
}

variable "seed_mock_user_count" {
  type        = number
  description = "Target base plus generated mock banking users for algorithmic seeding. VIP/demo-script users are added separately."
  default     = 200
}

variable "full_reset_enabled" {
  type        = bool
  description = "Whether database IAM support users can run the full database reset from the admin GUI."
  default     = false
}

variable "additional_cors_allowed_origins" {
  type        = list(string)
  description = "Additional allowed browser origins for Cloud Run CORS configuration."
  default     = []
}

variable "developer_iam_members" {
  type        = list(string)
  description = "Explicit IAM members that receive developer IAP, AlloyDB, and governed-data access. Keep the primary member first to preserve legacy Terraform resource addresses."
  default     = []

  validation {
    condition = (
      length(var.developer_iam_members) == length(distinct(var.developer_iam_members)) &&
      alltrue([
        for member in var.developer_iam_members :
        can(regex("^(user|group|serviceAccount):[^[:space:]]+$", member))
      ])
    )
    error_message = "developer_iam_members must contain unique IAM members prefixed with user:, group:, or serviceAccount:."
  }
}

variable "banking_service_timeout_seconds" {
  type        = number
  description = "Timeout in seconds for the banking-service Cloud Run instance."
  # Cloud Run starts this timer before application bootstrap and the CES
  # handshake, so keep headroom beyond the application-owned voice timeout.
  default = 720

  validation {
    condition     = var.banking_service_timeout_seconds >= 120 && var.banking_service_timeout_seconds <= 3600
    error_message = "banking_service_timeout_seconds must be between 120 and 3600."
  }
}

variable "banking_service_voice_session_timeout_seconds" {
  type        = number
  description = "Application-owned maximum duration for a banking-service CES voice session."
  default     = 600

  validation {
    condition     = var.banking_service_voice_session_timeout_seconds >= 60 && var.banking_service_voice_session_timeout_seconds <= 3540
    error_message = "banking_service_voice_session_timeout_seconds must be between 60 and 3540."
  }
}

variable "stable_env_url" {
  type        = string
  description = "URL of the stable environment to show in the test environment banner (leave empty to disable the banner)"
  default     = null
}

variable "feedback_url" {
  type        = string
  description = "URL for the buganizer feedback link to show on the stable environment banner (leave empty to disable)"
  default     = null
}

variable "enable_avatar_modality" {
  type        = bool
  description = "Whether to enable the avatar modality in the banking UI"
  default     = false
}

variable "gemini_enterprise_app" {
  type = object({
    engine_id    = string
    display_name = string
  })
  description = "Optional Gemini Enterprise intranet app hosted in the us multi-region. OAuth clients and end-user consent remain manual Google Auth Platform controls."
  default     = null

  validation {
    condition = var.gemini_enterprise_app == null || (
      can(regex("^[a-z][a-z0-9-]{3,62}$", var.gemini_enterprise_app.engine_id)) &&
      trimspace(var.gemini_enterprise_app.display_name) != ""
    )
    error_message = "gemini_enterprise_app.engine_id must be a valid lowercase resource ID and display_name must not be empty."
  }
}

variable "enable_agent_assist" {
  type        = bool
  description = "Opt-in toggle for Agent Assist Companion Agent Pub/Sub, IAM, and Cloud Run environment configuration."
  default     = false
}

variable "agent_assist_dialogflow_location" {
  type        = string
  description = "Dialogflow API location for Agent Assist Companion Agent resources."
  default     = "global"
}

variable "agent_assist_conversation_profile_id" {
  type        = string
  description = "Full Dialogflow ConversationProfile resource name used by Agent Assist."
  default     = ""
}

variable "agent_assist_scenario_config_path" {
  type        = string
  description = "Path to the Agent Assist scenario configuration JSON file relative to banking-service."
  default     = "config/agent_assist/scenario_fraud_escalation.json"
}
