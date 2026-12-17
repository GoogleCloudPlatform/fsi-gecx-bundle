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

"""Idempotently sync the guidance-only Companion Agent and ConversationProfile."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Protocol

import google.auth
from google.auth.credentials import Credentials
from google.auth.transport.requests import AuthorizedSession

from models.agent_assist import AgentAssistRuntimeConfig, AgentAssistScenarioConfig
from utils.agent_assist_config import load_agent_assist_config_from_env
from utils.companion_parser import dialogflow_api_host

LOGGER: logging.Logger = logging.getLogger(__name__)
DEFAULT_COMPANION_ID: str = "comp-fsi-fraud-assist"
CLOUD_PLATFORM_SCOPE: str = "https://www.googleapis.com/auth/cloud-platform"
SYNC_HTTP_TIMEOUT_SECONDS: float = 30.0


class _HttpResponse(Protocol):
    status_code: int
    text: str

    def json(self) -> object: ...


def build_companion_agent_payload(
    scenario: AgentAssistScenarioConfig, datastore_tool_resource: str
) -> dict[str, object]:
    """Build a guidance-only CompanionAgent REST payload."""
    guidance_instructions: list[dict[str, object]] = [
        {
            "displayName": rule.display_name,
            "condition": rule.condition,
            "actions": [{"description": action} for action in rule.actions],
        }
        for rule in scenario.guidance_instructions
    ]
    cleaned_tool: str = datastore_tool_resource.strip()
    return {
        "displayName": scenario.companion_display_name,
        "description": scenario.overarching_guidance,
        "skillConfigs": [
            {
                "skillTriggeringEvent": "CUSTOMER_MESSAGE",
                "guidanceSkillConfig": {
                    "overarchingGuidance": scenario.overarching_guidance,
                    "guidanceInstructions": guidance_instructions,
                },
            }
        ],
        "cesToolSpecs": [{"cesTool": cleaned_tool}] if cleaned_tool else [],
    }


def build_conversation_profile_payload(
    display_name: str, topic_resource: str, companion_agent_name: str
) -> dict[str, object]:
    """Build a ConversationProfile REST payload wired to the CompanionAgent and Pub/Sub."""
    notification_cfg: dict[str, str] = {"topic": topic_resource, "messageFormat": "JSON"}
    return {
        "displayName": display_name,
        "languageCode": "en-US",
        "humanAgentAssistantConfig": {
            "notificationConfig": notification_cfg,
            "humanAgentSuggestionConfig": {"companionAgent": companion_agent_name},
        },
    }


def _raise_for_http_error(action: str, response: _HttpResponse) -> None:
    if response.status_code >= 400:
        raise RuntimeError(f"Dialogflow API {action} failed ({response.status_code}): {response.text}")


def _extract_resource_name(response: _HttpResponse, fallback: str) -> str:
    data: object = response.json()
    if isinstance(data, dict) and "name" in data and isinstance(data["name"], str):
        return data["name"].strip()
    return fallback


def sync_dialogflow_companion(
    session: AuthorizedSession, *, base_url: str, project_id: str, location: str, companion_id: str, payload: dict[str, object]
) -> str:
    """Create or update the guidance-only CompanionAgent resource."""
    parent: str = f"projects/{project_id}/locations/{location}"
    resource_name: str = f"{parent}/companionAgents/{companion_id}"
    headers: dict[str, str] = {"x-goog-user-project": project_id}
    get_resp: _HttpResponse = session.get(
        f"{base_url}/{resource_name}",
        headers=headers,
        timeout=SYNC_HTTP_TIMEOUT_SECONDS,
    )
    if get_resp.status_code == 404:
        create_resp: _HttpResponse = session.post(
            f"{base_url}/{parent}/companionAgents",
            params={"companionAgentId": companion_id},
            headers=headers,
            json=payload,
            timeout=SYNC_HTTP_TIMEOUT_SECONDS,
        )
        _raise_for_http_error("create companionAgent", create_resp)
        return _extract_resource_name(create_resp, resource_name)
    _raise_for_http_error("get companionAgent", get_resp)
    mask_fields: str = "displayName,description,skillConfigs,cesToolSpecs"
    patch_resp: _HttpResponse = session.patch(
        f"{base_url}/{resource_name}",
        params={"updateMask": mask_fields},
        headers=headers,
        json=payload,
        timeout=SYNC_HTTP_TIMEOUT_SECONDS,
    )
    _raise_for_http_error("patch companionAgent", patch_resp)
    return _extract_resource_name(patch_resp, resource_name)


def _find_profile_by_display_name(
    session: AuthorizedSession, *, base_url: str, parent: str, headers: dict[str, str], display_name: str
) -> str:
    page_token: str = ""
    while True:
        params: dict[str, str] = {"pageToken": page_token} if page_token else {}
        list_resp: _HttpResponse = session.get(
            f"{base_url}/{parent}/conversationProfiles",
            params=params,
            headers=headers,
            timeout=SYNC_HTTP_TIMEOUT_SECONDS,
        )
        _raise_for_http_error("list conversationProfiles", list_resp)
        list_data: object = list_resp.json()
        if not isinstance(list_data, dict):
            return ""
        profiles: object = list_data.get("conversationProfiles")
        if isinstance(profiles, list):
            for item in profiles:
                if isinstance(item, dict) and item.get("displayName") == display_name and isinstance(item.get("name"), str) and item["name"]:
                    return str(item["name"])
        next_token: object = list_data.get("nextPageToken")
        if not isinstance(next_token, str) or not next_token:
            return ""
        page_token = next_token


def sync_conversation_profile(
    session: AuthorizedSession, *, base_url: str, project_id: str, location: str, profile_name: str, payload: dict[str, object]
) -> str:
    """Create or update the ConversationProfile referencing the CompanionAgent."""
    parent: str = f"projects/{project_id}/locations/{location}"
    headers: dict[str, str] = {"x-goog-user-project": project_id}
    target_name: str = profile_name.strip()
    if target_name:
        get_resp: _HttpResponse = session.get(
            f"{base_url}/{target_name}",
            headers=headers,
            timeout=SYNC_HTTP_TIMEOUT_SECONDS,
        )
        if get_resp.status_code == 404:
            target_name = ""
        else:
            _raise_for_http_error("get conversationProfile", get_resp)
    if not target_name:
        target_name = _find_profile_by_display_name(
            session, base_url=base_url, parent=parent, headers=headers, display_name=str(payload["displayName"])
        )
    if target_name:
        update_mask: str = "displayName,languageCode,notificationConfig,newMessageEventNotificationConfig,humanAgentAssistantConfig"
        patch_resp: _HttpResponse = session.patch(
            f"{base_url}/{target_name}",
            params={"updateMask": update_mask},
            headers=headers,
            json=payload,
            timeout=SYNC_HTTP_TIMEOUT_SECONDS,
        )
        _raise_for_http_error("patch conversationProfile", patch_resp)
        return _extract_resource_name(patch_resp, target_name)
    create_resp: _HttpResponse = session.post(
        f"{base_url}/{parent}/conversationProfiles",
        headers=headers,
        json=payload,
        timeout=SYNC_HTTP_TIMEOUT_SECONDS,
    )
    _raise_for_http_error("create conversationProfile", create_resp)
    created_name: str = _extract_resource_name(create_resp, "")
    if not created_name:
        raise RuntimeError("Dialogflow API create conversationProfile returned empty name")
    return created_name


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync guidance-only Companion Agent and ConversationProfile.")
    parser.add_argument("--datastore-tool", default="", help="Optional CES datastore tool resource to attach via cesToolSpecs.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """CLI entrypoint that syncs CompanionAgent + ConversationProfile and prints profile name."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args: argparse.Namespace = _parse_args(argv)
    config: AgentAssistRuntimeConfig = load_agent_assist_config_from_env(require_profile_id=False)
    credentials: Credentials
    credentials, _ = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
    session = AuthorizedSession(credentials)
    base_url: str = f"https://{dialogflow_api_host(config.env.dialogflow_location)}/v2beta1"
    companion_name: str = sync_dialogflow_companion(
        session,
        base_url=base_url,
        project_id=config.env.project_id,
        location=config.env.dialogflow_location,
        companion_id=DEFAULT_COMPANION_ID,
        payload=build_companion_agent_payload(config.scenario, str(args.datastore_tool)),
    )
    LOGGER.info("Synced CompanionAgent: %s", companion_name)
    profile_name: str = sync_conversation_profile(
        session,
        base_url=base_url,
        project_id=config.env.project_id,
        location=config.env.dialogflow_location,
        profile_name=config.env.conversation_profile_id,
        payload=build_conversation_profile_payload(
            config.scenario.conversation_profile_display_name, config.env.pubsub_topic_id, companion_name
        ),
    )
    LOGGER.info("Synced ConversationProfile: %s", profile_name)
    sys.stdout.write(f"{profile_name}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
