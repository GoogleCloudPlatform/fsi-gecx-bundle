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

"""Frozen Pydantic models for Agent Assist Companion Agent configuration and runtime state."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class GuidanceInstructionRule(BaseModel):
    """Single conditional SOP guidance rule rendered for the Companion Agent."""

    model_config = ConfigDict(frozen=True)

    display_name: str
    condition: str
    actions: list[str]
    suggested_action_key: str = ""


class AgentAssistScenarioConfig(BaseModel):
    """Scenario definition driving Companion Agent guidance and profile setup."""

    model_config = ConfigDict(frozen=True)

    companion_display_name: str
    conversation_profile_display_name: str
    overarching_guidance: str
    guidance_instructions: list[GuidanceInstructionRule]


class AgentAssistEnvConfig(BaseModel):
    """Validated environment settings for Agent Assist integration."""

    model_config = ConfigDict(frozen=True)

    enabled: bool
    project_id: str
    dialogflow_location: str
    conversation_profile_id: str
    pubsub_topic_id: str
    pubsub_subscription_id: str
    scenario_config_path: str


class AgentAssistRuntimeConfig(BaseModel):
    """Combined validated environment and scenario configuration."""

    model_config = ConfigDict(frozen=True)

    env: AgentAssistEnvConfig
    scenario: AgentAssistScenarioConfig


class CompanionGuidanceCard(BaseModel):
    """Single guidance card surfaced to the human fraud specialist."""

    model_config = ConfigDict(frozen=True)

    title: str
    condition: str
    action_text: str
    suggested_action_key: str = ""


class CompanionProactiveState(BaseModel):
    """Proactive Companion Agent state synchronized from Dialogflow Pub/Sub events."""

    model_config = ConfigDict(frozen=True)

    conversation_name: str
    end_user_participant: str
    human_agent_participant: str
    guidance_cards: list[CompanionGuidanceCard]
    suggested_reply: str
    pubsub_message_ids: list[str]


class ConversationTurn(BaseModel):
    """Single normalized Act 1 conversation turn for Companion Agent backfill."""

    model_config = ConfigDict(frozen=True)

    role: str
    text: str


class AgentAssistStatusResponse(BaseModel):
    """Public capability status indicating whether Agent Assist is enabled."""

    model_config = ConfigDict(frozen=True)

    enabled: bool


class AgentAssistStartRequest(BaseModel):
    """Request payload to start a stateless Companion Agent conversation."""

    model_config = ConfigDict(frozen=True)

    escalation_id: str = ""
    customer_id: str
    reason: str = ""
    transcript: list[dict[str, str]] = Field(default_factory=list)


class AgentAssistUtteranceRequest(BaseModel):
    """Request payload to analyze one live participant utterance."""

    model_config = ConfigDict(frozen=True)

    conversation_name: str
    participant_name: str
    participant_role: str
    text: str


class AgentAssistPollRequest(BaseModel):
    """Request payload to poll Pub/Sub for asynchronous Companion Agent guidance."""

    model_config = ConfigDict(frozen=True)

    conversation_name: str
    end_user_participant: str
    human_agent_participant: str


class AgentAssistCompleteRequest(BaseModel):
    """Request payload to complete a Dialogflow Companion Agent conversation."""

    model_config = ConfigDict(frozen=True)

    conversation_name: str


class AgentAssistCompleteResponse(BaseModel):
    """Response payload confirming Dialogflow conversation completion."""

    model_config = ConfigDict(frozen=True)

    conversation_name: str
    status: str
