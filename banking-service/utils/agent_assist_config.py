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

"""Fail-fast configuration loader for Agent Assist Companion Agent integration."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path

from models.agent_assist import (
    AgentAssistEnvConfig,
    AgentAssistRuntimeConfig,
    AgentAssistScenarioConfig,
    GuidanceInstructionRule,
)

_ALLOWED_SUGGESTED_ACTION_KEYS: frozenset[str] = frozenset(
    {"", "freeze_card", "reverse_fee", "update_limit"}
)
_ENABLED_VALUES: frozenset[str] = frozenset({"true", "1", "yes"})
_BANKING_SERVICE_ROOT: Path = Path(__file__).resolve().parents[1]


def is_agent_assist_enabled(env: Mapping[str, str]) -> bool:
    """Return True only when ENABLE_AGENT_ASSIST is explicitly enabled."""
    if "ENABLE_AGENT_ASSIST" not in env:
        return False
    raw: str = env["ENABLE_AGENT_ASSIST"].strip().lower()
    return raw in _ENABLED_VALUES


def _require_env(env: Mapping[str, str], key: str) -> str:
    if key not in env:
        raise ValueError(f"Missing required env var: {key}")
    value: str = env[key].strip()
    if not value:
        raise ValueError(f"Missing required env var: {key}")
    return value


def _resolve_project_id(env: Mapping[str, str]) -> str:
    if "PROJECT_ID" in env:
        project_id: str = env["PROJECT_ID"].strip()
        if project_id:
            return project_id
    if "GOOGLE_CLOUD_PROJECT" in env:
        fallback_id: str = env["GOOGLE_CLOUD_PROJECT"].strip()
        if fallback_id:
            return fallback_id
    raise ValueError("Missing required env var: PROJECT_ID")


def _resolve_scenario_path(raw_path_value: str) -> Path:
    candidate: Path = Path(raw_path_value)
    if candidate.is_file():
        return candidate
    if not candidate.is_absolute():
        repo_relative: Path = _BANKING_SERVICE_ROOT / candidate
        if repo_relative.is_file():
            return repo_relative
    raise ValueError(f"Agent Assist scenario config file not found: {raw_path_value}")


def _validate_scenario_rules(scenario: AgentAssistScenarioConfig) -> None:
    if not scenario.companion_display_name.strip():
        raise ValueError("Scenario companion_display_name must not be empty")
    if not scenario.conversation_profile_display_name.strip():
        raise ValueError("Scenario conversation_profile_display_name must not be empty")
    if not scenario.overarching_guidance.strip():
        raise ValueError("Scenario overarching_guidance must not be empty")
    if not scenario.guidance_instructions:
        raise ValueError("Scenario guidance_instructions must not be empty")

    for index, rule in enumerate(scenario.guidance_instructions):
        _validate_single_rule(index, rule)


def _validate_single_rule(index: int, rule: GuidanceInstructionRule) -> None:
    if not rule.display_name.strip():
        raise ValueError(
            f"Scenario guidance_instructions[{index}].display_name must not be empty"
        )
    if not rule.condition.strip():
        raise ValueError(
            f"Scenario guidance_instructions[{index}].condition must not be empty"
        )
    if not rule.actions or any(not action.strip() for action in rule.actions):
        raise ValueError(
            f"Scenario guidance_instructions[{index}].actions must contain non-empty strings"
        )
    if rule.suggested_action_key not in _ALLOWED_SUGGESTED_ACTION_KEYS:
        raise ValueError(
            f"Scenario guidance_instructions[{index}].suggested_action_key "
            f"invalid: {rule.suggested_action_key!r}"
        )


def _load_scenario_file(path: Path) -> AgentAssistScenarioConfig:
    try:
        raw_text: str = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(
            f"Unable to read Agent Assist scenario config {path}: {exc}"
        ) from exc

    try:
        parsed: object = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON in Agent Assist scenario config {path}: {exc}"
        ) from exc

    if not isinstance(parsed, dict):
        raise ValueError(
            f"Agent Assist scenario config {path} must decode to a JSON object"
        )

    scenario: AgentAssistScenarioConfig = AgentAssistScenarioConfig.model_validate(
        parsed
    )
    _validate_scenario_rules(scenario)
    return scenario


def load_agent_assist_config(
    env: Mapping[str, str], require_profile_id: bool
) -> AgentAssistRuntimeConfig:
    """Validate Agent Assist environment variables and scenario JSON configuration."""
    project_id: str = _resolve_project_id(env)
    dialogflow_location: str = _require_env(env, "AGENT_ASSIST_DIALOGFLOW_LOCATION")
    pubsub_topic_id: str = _require_env(env, "AGENT_ASSIST_PUBSUB_TOPIC_ID")
    pubsub_subscription_id: str = _require_env(
        env, "AGENT_ASSIST_PUBSUB_SUBSCRIPTION_ID"
    )
    raw_scenario_path: str = _require_env(env, "AGENT_ASSIST_SCENARIO_CONFIG_PATH")

    conversation_profile_id: str
    if require_profile_id:
        conversation_profile_id = _require_env(
            env, "AGENT_ASSIST_CONVERSATION_PROFILE_ID"
        )
    elif "AGENT_ASSIST_CONVERSATION_PROFILE_ID" in env:
        conversation_profile_id = env["AGENT_ASSIST_CONVERSATION_PROFILE_ID"].strip()
    else:
        conversation_profile_id = ""

    resolved_scenario_path: Path = _resolve_scenario_path(raw_scenario_path)
    scenario: AgentAssistScenarioConfig = _load_scenario_file(resolved_scenario_path)

    env_config = AgentAssistEnvConfig(
        enabled=is_agent_assist_enabled(env),
        project_id=project_id,
        dialogflow_location=dialogflow_location,
        conversation_profile_id=conversation_profile_id,
        pubsub_topic_id=pubsub_topic_id,
        pubsub_subscription_id=pubsub_subscription_id,
        scenario_config_path=str(resolved_scenario_path),
    )
    return AgentAssistRuntimeConfig(env=env_config, scenario=scenario)


def is_agent_assist_enabled_from_env() -> bool:
    """Return True only when ENABLE_AGENT_ASSIST is explicitly enabled in os.environ."""
    return is_agent_assist_enabled(os.environ)


def load_agent_assist_config_from_env(
    require_profile_id: bool,
) -> AgentAssistRuntimeConfig:
    """Load Agent Assist runtime configuration from process environment variables."""
    return load_agent_assist_config(os.environ, require_profile_id=require_profile_id)
