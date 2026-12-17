# Agent Assist Companion & 2-Person LiveKit Handoff Demo Guide

This guide describes how to enable and run the opt-in **Nova Horizon Bank** Agent Assist Companion Agent with seamless Act 1 (`GECX Direct WS`) to Act 2 (2-person LiveKit WebRTC) human specialist takeover.

When `enable_agent_assist = false` (the default), the backend Agent Assist routes remain disabled and `/admin/support` renders the standard 3-panel Supervisor Takeover Dashboard with zero extra panels or API requests.

---

## 1. Prerequisites

- Deployed or local `banking-service`, `banking-ui`, AlloyDB, Firebase Auth, and LiveKit server.
- Terraform credentials and IAM permissions to manage Dialogflow API, Pub/Sub, and Cloud Run services. The operator running `scripts/01_00_sync_companion_agent.py` requires `roles/dialogflow.admin`, while the runtime Cloud Run service account uses `roles/dialogflow.agentAssistClient` (the predefined least-privilege role covering `dialogflow.conversationProfiles.get` and live conversation APIs).
- A customer user account with an active credit card seeded with an active fraud alert (via `/admin/simulation`).
- Two browser windows (or two laptops):
  - **Window A (Customer):** signed in on `/support/voice`
  - **Window B (Supervisor):** signed in with admin/support access on `/admin/support`
    - On Cloud Run (`K_SERVICE` set), supervisors must sign in with a verified Google account (`email_verified: true`) whose domain is in the `support_email_domains` Terraform variable (default `google.com`, `gcp.solutions`, `altostrat.com`).
- Optional for live voice transcription: a Chromium-based browser (such as Google Chrome) with microphone access for Web Speech API (`SpeechRecognition`), which streams browser speech audio to Google's speech recognition service. Firefox does not support `SpeechRecognition`; use the built-in Manual Utterance Fallback bar in `/admin/support` when speech recognition is unavailable or undesired.

---

## 2. Two-Step Opt-In Terraform Enablement

Agent Assist uses a two-step opt-in flow so infrastructure and IAM bindings exist before the Dialogflow `ConversationProfile` resource is created.

### Step 1: Provision Pub/Sub, Dialogflow Identity, and IAM

In `deployment/terraform/terraform.tfvars`, enable Agent Assist infrastructure while leaving the profile ID empty:

```hcl
enable_agent_assist                    = true
agent_assist_dialogflow_location       = "global"
agent_assist_conversation_profile_id   = ""
agent_assist_scenario_config_path      = "config/agent_assist/scenario_fraud_escalation.json"
```

Apply Terraform:

```bash
cd deployment/terraform
terraform apply -var-file=./terraform.tfvars
```

This provisions the `dialogflow.googleapis.com` service identity, the `agent-assist-companion-events` Pub/Sub topic, the `agent-assist-companion-sub` subscription, and IAM bindings. Because `agent_assist_conversation_profile_id` is still empty, `ENABLE_AGENT_ASSIST` remains `false` in Cloud Run until Step 2 completes.

### Step 2: Sync the Agent Assist Companion Agent & ConversationProfile

Run the idempotent sync script from `banking-service/`:

```bash
cd banking-service
export PROJECT_ID="<your-gcp-project-id>"
export AGENT_ASSIST_DIALOGFLOW_LOCATION="global"
export AGENT_ASSIST_PUBSUB_TOPIC_ID="projects/${PROJECT_ID}/topics/agent-assist-companion-events"
export AGENT_ASSIST_PUBSUB_SUBSCRIPTION_ID="projects/${PROJECT_ID}/subscriptions/agent-assist-companion-sub"
export AGENT_ASSIST_SCENARIO_CONFIG_PATH="config/agent_assist/scenario_fraud_escalation.json"

uv run python scripts/01_00_sync_companion_agent.py
```

Copy the printed `ConversationProfile` resource name (for example `projects/<your-gcp-project-id>/locations/global/conversationProfiles/<profile-id>`) into `deployment/terraform/terraform.tfvars`:

```hcl
agent_assist_conversation_profile_id = "projects/<your-gcp-project-id>/locations/global/conversationProfiles/<profile-id>"
```

Re-run `terraform apply -var-file=./terraform.tfvars` (and redeploy `banking-service` and `banking-ui` if needed) so `banking-service` receives `ENABLE_AGENT_ASSIST=true` and `banking-ui` receives `VITE_ENABLE_AGENT_ASSIST=true`.

---

## 3. End-to-End 2-Person LiveKit Demo Script

### Act 1: Customer + CX Agent Studio — Routine Self-Service & Natural Pivot (`/support/voice`)

1. Open **Window A (Customer)** at `/support/voice`.
2. Switch the voice engine selector to **`GECX Direct WS`**, click **Start Voice Consultation**, and grant microphone permission.
3. Ask **Nova** to increase your credit limit (for example, from **$10,000.00 to $11,000.00**).
   - **Expected behavior:** Nova autonomously processes the credit limit increase and updates the Credit Limit and Available Credit balances live in **Window A** (`$10,000.00 -> $11,000.00`).
4. While reviewing the statement, notice the suspicious charges on the card and ask for a human fraud specialist (for example: *"Wait, I see suspicious charges I don't recognize—please connect me to a human fraud specialist"*).
   - **Expected behavior:** Nova transfers the session via `Human_Escalation_Agent` (`end_session` with `sessionEscalated: true`), `banking-service` emits `SESSION_ESCALATED`, and **Window A** displays *"Transferring you to a human specialist... Waiting for representative to join."*, drains remaining AI audio playout, and automatically joins the LiveKit handoff room with the full Act 1 transcript preserved.

### Act 2: Supervisor + Agent Assist — Left/Right Split Console, Co-Browse & Card Protection (`/admin/support`)

1. Open **Window B (Supervisor)** at `/admin/support`.
2. In the compact top **Inbound Request Queue** strip, select the customer's escalation (`gecx-handoff-...`) and click **Accept Takeover** in the left Session Context card.
3. **Expected behavior:**
   - **Window A** displays *"Representative <Name> joined the session."* with live two-way WebRTC audio.
   - In the left column (`#live-chat-history`), **Customer** turns align on the left while **AI Assistant (Pre-Escalation)** and **Specialist (You)** turns align on the right, separated by a **`LIVE SPECIALIST TAKEOVER`** divider once live turns arrive—immediately confirming Nova already updated the credit limit from `$10,000.00` to `$11,000.00` so the customer never repeats themselves.
   - In the right-hand **Agent Assist Companion** sidebar, `banking-service` backfills the Act 1 transcript and customer CRM summary and streams **Proactive Guidance** (starting with KYC verification), **Suggested Response** voice cues, and **Manual Supervisor Actions** cards above the fold.
4. **Co-Browsing Highlight, Regulation E Disclosure & Card Freeze:**
   - In the bottom-left **Co-Browsing Control Panel**, click **Highlight** on the suspicious charges to walk through them live on **Window A**'s Statement Ledger.
   - Speak into either microphone (or use the compact manual utterance bar at the bottom of the Companion sidebar) as the customer confirms the charges are unauthorized.
   - **Agent Assist Companion** surfaces the **Regulation E (`12 CFR Part 1005`)** zero-liability guidance and a **Suggested Response** cue. When Dialogflow returns a matching SOP `displayTitle`, the **Manual Supervisor Actions** section activates **`Confirm & Freeze Card`**; otherwise, the specialist follows the Companion guidance and clicks **Freeze Credit Card** directly in **Supervisor Quick Actions**.
   - Deliver the Regulation E disclosure and execute the card freeze (either via **`Confirm & Freeze Card`** in **Manual Supervisor Actions** or **Freeze Credit Card** in **Supervisor Quick Actions**).
   - **Expected behavior:** `banking-service` updates the card status in AlloyDB to `BLOCKED` (turning **Manual Supervisor Actions** to emerald **`EXECUTED`** when triggered from the Companion card), and LiveKit DataChannel broadcasts `CARD_STATUS_LOCK`, flipping the customer's card visual in **Window A** to **`CARD FROZEN`** in real time.
5. Click **Disconnect Session** in **Window B** to close the LiveKit room and complete both the escalation record and the Agent Assist conversation.
