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

"""Tier 1 unit tests for Agent Assist configuration and Companion Agent sync payloads."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from models.agent_assist import AgentAssistScenarioConfig, GuidanceInstructionRule
from utils.agent_assist_config import (
    is_agent_assist_enabled,
    load_agent_assist_config,
)

BANKING_SERVICE_DIR: Path = Path(__file__).resolve().parents[2]
SYNC_SCRIPT_PATH: Path = (
    BANKING_SERVICE_DIR / "scripts" / "01_00_sync_companion_agent.py"
)
DEFAULT_SCENARIO_PATH: Path = (
    BANKING_SERVICE_DIR / "config" / "agent_assist" / "scenario_fraud_escalation.json"
)


def _load_sync_script_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "sync_companion_agent", SYNC_SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_scenario(tmp_path: Path, payload: dict[str, object]) -> Path:
    scenario_file: Path = tmp_path / "scenario.json"
    scenario_file.write_text(json.dumps(payload), encoding="utf-8")
    return scenario_file


def _valid_scenario_payload() -> dict[str, object]:
    return {
        "companion_display_name": "Nova Horizon Fraud Specialist Copilot",
        "conversation_profile_display_name": "Nova Horizon Fraud Agent Assist Profile",
        "source_of_truth_reference": "banking-service/config/action_definitions/fraud-triage.v2.json",
        "overarching_guidance": "Guide fraud specialists through KYC and Reg E disclosures.",
        "guidance_instructions": [
            {"display_name": "Warm Handoff & KYC Verification SOP", "condition": "Call begins after CX Agent Studio handoff", "actions": ["Acknowledge Act 1 context so the customer does not repeat details.", "Verify customer identity before mutating card state."], "suggested_action_key": ""},
            {"display_name": "Reg E Disclosure & Card Freeze SOP", "condition": "Customer confirms unauthorized charges", "actions": ["Deliver Regulation E (12 CFR Part 1005) zero-liability disclosure.", "Freeze the compromised card after explicit customer consent."], "suggested_action_key": "freeze_card"},
        ],
    }


def _valid_env(scenario_path: Path) -> dict[str, str]:
    return {
        "ENABLE_AGENT_ASSIST": "true",
        "PROJECT_ID": "demo-bank-project",
        "AGENT_ASSIST_DIALOGFLOW_LOCATION": "global",
        "AGENT_ASSIST_CONVERSATION_PROFILE_ID": (
            "projects/demo-bank-project/locations/global/conversationProfiles/prof-123"
        ),
        "AGENT_ASSIST_PUBSUB_TOPIC_ID": (
            "projects/demo-bank-project/topics/agent-assist-companion-events"
        ),
        "AGENT_ASSIST_PUBSUB_SUBSCRIPTION_ID": (
            "projects/demo-bank-project/subscriptions/agent-assist-companion-sub"
        ),
        "AGENT_ASSIST_SCENARIO_CONFIG_PATH": str(scenario_path),
    }


# Covers: Stage1-OptIn-Flag
@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        (None, False),
        ("", False),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        ("true", True),
        ("TRUE", True),
        ("1", True),
        ("yes", True),
    ],
)
def test_is_agent_assist_enabled_defaults_off_and_parses_booleans(
    raw_value: str | None, expected: bool
) -> None:
    env: dict[str, str] = {}
    if raw_value is not None:
        env["ENABLE_AGENT_ASSIST"] = raw_value
    assert is_agent_assist_enabled(env) is expected


# Covers: Stage1-Config-Valid
def test_load_agent_assist_config_parses_env_and_scenario(tmp_path: Path) -> None:
    scenario_file: Path = _write_scenario(tmp_path, _valid_scenario_payload())
    cfg = load_agent_assist_config(_valid_env(scenario_file), require_profile_id=True)

    assert cfg.env.enabled is True
    assert cfg.env.project_id == "demo-bank-project"
    assert cfg.env.dialogflow_location == "global"
    assert cfg.env.conversation_profile_id.endswith("/conversationProfiles/prof-123")
    assert cfg.env.pubsub_topic_id.endswith("/topics/agent-assist-companion-events")
    assert cfg.env.pubsub_subscription_id.endswith(
        "/subscriptions/agent-assist-companion-sub"
    )
    assert cfg.scenario.companion_display_name == "Nova Horizon Fraud Specialist Copilot"
    assert len(cfg.scenario.guidance_instructions) == 2
    assert cfg.scenario.guidance_instructions[1].suggested_action_key == "freeze_card"


# Covers: Stage1-Config-SyncMode
def test_load_agent_assist_config_allows_empty_profile_when_not_required(
    tmp_path: Path,
) -> None:
    scenario_file: Path = _write_scenario(tmp_path, _valid_scenario_payload())
    env: dict[str, str] = _valid_env(scenario_file)
    env["AGENT_ASSIST_CONVERSATION_PROFILE_ID"] = ""

    cfg = load_agent_assist_config(env, require_profile_id=False)
    assert cfg.env.conversation_profile_id == ""


# Covers: Stage1-Config-FailFast
@pytest.mark.parametrize(
    "missing_key",
    [
        "PROJECT_ID",
        "AGENT_ASSIST_DIALOGFLOW_LOCATION",
        "AGENT_ASSIST_CONVERSATION_PROFILE_ID",
        "AGENT_ASSIST_PUBSUB_TOPIC_ID",
        "AGENT_ASSIST_PUBSUB_SUBSCRIPTION_ID",
        "AGENT_ASSIST_SCENARIO_CONFIG_PATH",
    ],
)
def test_load_agent_assist_config_fails_fast_on_missing_required_env(
    tmp_path: Path, missing_key: str
) -> None:
    scenario_file: Path = _write_scenario(tmp_path, _valid_scenario_payload())
    env: dict[str, str] = _valid_env(scenario_file)
    del env[missing_key]

    with pytest.raises(ValueError, match=missing_key):
        load_agent_assist_config(env, require_profile_id=True)


# Covers: Stage1-Config-FailFast-Scenario
def test_load_agent_assist_config_rejects_empty_guidance_instructions(
    tmp_path: Path,
) -> None:
    broken: dict[str, object] = _valid_scenario_payload()
    broken["guidance_instructions"] = []
    scenario_file: Path = _write_scenario(tmp_path, broken)

    with pytest.raises(ValueError, match="guidance_instructions"):
        load_agent_assist_config(_valid_env(scenario_file), require_profile_id=True)


# Covers: Stage1-Config-GoogleCloudProjectFallback
def test_load_agent_assist_config_accepts_google_cloud_project_fallback(
    tmp_path: Path,
) -> None:
    scenario_file: Path = _write_scenario(tmp_path, _valid_scenario_payload())
    env: dict[str, str] = _valid_env(scenario_file)
    del env["PROJECT_ID"]
    env["GOOGLE_CLOUD_PROJECT"] = "fallback-bank-project"

    cfg = load_agent_assist_config(env, require_profile_id=True)
    assert cfg.env.project_id == "fallback-bank-project"


# Covers: Stage1-Config-FailFast-ActionKey
def test_load_agent_assist_config_rejects_unknown_suggested_action_key(
    tmp_path: Path,
) -> None:
    broken: dict[str, object] = _valid_scenario_payload()
    rules = broken["guidance_instructions"]
    assert isinstance(rules, list) and isinstance(rules[0], dict)
    rules[0]["suggested_action_key"] = "drop_table"
    scenario_file: Path = _write_scenario(tmp_path, broken)

    with pytest.raises(ValueError, match="suggested_action_key"):
        load_agent_assist_config(_valid_env(scenario_file), require_profile_id=True)


# Covers: Stage1-Scenario-CheckedIn
def test_checked_in_fraud_escalation_scenario_is_valid_and_nova_branded() -> None:
    assert DEFAULT_SCENARIO_PATH.exists()
    env: dict[str, str] = _valid_env(DEFAULT_SCENARIO_PATH)
    cfg = load_agent_assist_config(env, require_profile_id=True)

    full_text: str = json.dumps(cfg.scenario.model_dump())
    assert "Nova Horizon" in full_text
    assert "12 CFR Part 1005" in full_text
    assert "Cymbal" not in full_text
    assert len(cfg.scenario.guidance_instructions) >= 3
    assert cfg.scenario.source_of_truth_reference == (
        "banking-service/config/action_definitions/fraud-triage.v2.json"
    )


# Covers: Stage1-SyncPayload-GuidanceOnly
def test_sync_script_builds_guidance_only_companion_payload() -> None:
    sync_mod: ModuleType = _load_sync_script_module()
    assert sync_mod.dialogflow_api_host("global") == "dialogflow.googleapis.com"
    assert sync_mod.dialogflow_api_host("GLOBAL") == "dialogflow.googleapis.com"
    assert sync_mod.dialogflow_api_host("us-central1") == (
        "us-central1-dialogflow.googleapis.com"
    )

    scenario = AgentAssistScenarioConfig(
        companion_display_name="Nova Horizon Fraud Specialist Copilot",
        conversation_profile_display_name="Nova Horizon Fraud Agent Assist Profile",
        source_of_truth_reference="banking-service/config/action_definitions/fraud-triage.v2.json",
        overarching_guidance="Guide specialists through KYC and Reg E disclosures.",
        guidance_instructions=[
            GuidanceInstructionRule(
                display_name="KYC Verification SOP",
                condition="Call begins after CXAS handoff",
                actions=["Verify customer identity", "Confirm card possession"],
                suggested_action_key="",
            )
        ],
    )

    payload: dict[str, object] = sync_mod.build_companion_agent_payload(scenario, "")
    assert payload["displayName"] == "Nova Horizon Fraud Specialist Copilot"
    assert "toolsetTools" not in payload
    assert payload["cesToolSpecs"] == []

    ds_resource: str = (
        "projects/demo-bank-project/locations/us/apps/app-1/tools/credit_knowledge_ds"
    )
    payload_with_ds: dict[str, object] = sync_mod.build_companion_agent_payload(
        scenario, ds_resource
    )
    assert payload_with_ds["cesToolSpecs"] == [{"cesTool": ds_resource}]
    skill_configs = payload["skillConfigs"]
    assert isinstance(skill_configs, list) and len(skill_configs) == 1
    guidance_cfg = skill_configs[0]["guidanceSkillConfig"]
    assert guidance_cfg["overarchingGuidance"] == scenario.overarching_guidance
    assert (
        guidance_cfg["guidanceInstructions"][0]["displayName"]
        == "KYC Verification SOP"
    )
    assert guidance_cfg["guidanceInstructions"][0]["actions"] == [
        {"description": "Verify customer identity"},
        {"description": "Confirm card possession"},
    ]

    profile_payload: dict[str, object] = sync_mod.build_conversation_profile_payload(
        scenario.conversation_profile_display_name,
        "projects/demo-bank-project/topics/agent-assist-companion-events",
        "projects/demo-bank-project/locations/global/companionAgents/comp-fsi-fraud-assist",
    )
    assert profile_payload["displayName"] == "Nova Horizon Fraud Agent Assist Profile"
    assert "notificationConfig" not in profile_payload
    assert "newMessageEventNotificationConfig" not in profile_payload
    assert profile_payload["humanAgentAssistantConfig"]["notificationConfig"] == {
        "topic": "projects/demo-bank-project/topics/agent-assist-companion-events",
        "messageFormat": "JSON",
    }
    assert (
        profile_payload["humanAgentAssistantConfig"]["humanAgentSuggestionConfig"]
        == {
            "companionAgent": (
                "projects/demo-bank-project/locations/global/companionAgents/"
                "comp-fsi-fraud-assist"
            )
        }
    )
