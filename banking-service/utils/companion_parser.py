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

"""Pure parsers, validators, and normalizers for Dialogflow Companion Agent payloads."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re

from models.agent_assist import (
    CompanionGuidanceCard,
    ConversationTurn,
    GuidanceInstructionRule,
)
from utils.json_guard import decode_pubsub_json_dict

_RESOURCE_ID_PATTERN: str = r"[A-Za-z0-9_-]+"


def dialogflow_api_host(location: str) -> str:
    """Return the regional or global Dialogflow API hostname."""
    cleaned: str = location.strip().lower()
    if not cleaned or cleaned == "global":
        return "dialogflow.googleapis.com"
    return f"{cleaned}-dialogflow.googleapis.com"


def _extract_suggestion_results(event_payload: dict[str, object]) -> list[object]:
    raw_results: object = event_payload.get("suggestionResults")
    if isinstance(raw_results, list):
        return raw_results
    nested: object = event_payload.get("payload")
    if isinstance(nested, dict) and isinstance(nested.get("suggestionResults"), list):
        return list(nested["suggestionResults"])
    return []


def parse_pubsub_companion_payload(
    event_payload: dict[str, object],
    scenario_rules: list[GuidanceInstructionRule],
) -> tuple[list[CompanionGuidanceCard], str]:
    """Extract CompanionGuidanceCard items and suggested reply from a Pub/Sub payload."""
    rule_action_map: dict[str, str] = {
        rule.display_name.strip().casefold(): rule.suggested_action_key
        for rule in scenario_rules
        if rule.display_name.strip()
    }
    cards: list[CompanionGuidanceCard] = []
    suggested_reply: str = ""

    for result in _extract_suggestion_results(event_payload):
        if not isinstance(result, dict):
            continue
        gen_resp: object = result.get("generateCompanionSuggestionsResponse")
        if not isinstance(gen_resp, dict):
            continue
        companion_sug: object = gen_resp.get("companionSuggestion")
        if not isinstance(companion_sug, dict):
            continue
        top_reply: str = str(companion_sug.get("suggestedReply") or "").strip()
        if top_reply and not suggested_reply:
            suggested_reply = top_reply
        raw_guidances: object = companion_sug.get("guidances")
        if not isinstance(raw_guidances, list):
            continue
        for item in raw_guidances:
            if not isinstance(item, dict):
                continue
            title: str = str(
                item.get("displayTitle") or item.get("displayName") or item.get("title") or ""
            ).strip()
            condition: str = str(item.get("condition") or "").strip()
            action_text: str = str(
                item.get("suggestedAction") or item.get("actionText") or ""
            ).strip()
            item_reply: str = str(item.get("suggestedReply") or "").strip()
            if item_reply and not suggested_reply:
                suggested_reply = item_reply
            action_key: str = rule_action_map.get(title.casefold(), "")
            if title or action_text:
                cards.append(
                    CompanionGuidanceCard(
                        title=title or "Specialist Guidance",
                        condition=condition,
                        action_text=action_text,
                        suggested_action_key=action_key,
                    )
                )

    return cards, suggested_reply


def validate_dialogflow_resource_name(
    resource_name: str,
    project_id: str,
    location: str,
    resource_type: str,
) -> str:
    """Validate an exact Dialogflow conversation or participant resource path."""
    cleaned: str = resource_name.strip()
    base: str = f"projects/{re.escape(project_id)}/locations/{re.escape(location)}"
    if resource_type == "conversation":
        pattern: str = f"^{base}/conversations/{_RESOURCE_ID_PATTERN}$"
    elif resource_type == "participant":
        pattern = (
            f"^{base}/conversations/{_RESOURCE_ID_PATTERN}"
            f"/participants/{_RESOURCE_ID_PATTERN}$"
        )
    else:
        raise ValueError(f"Unsupported Dialogflow resource type: {resource_type}")

    if not re.fullmatch(pattern, cleaned):
        raise ValueError(
            f"Invalid Dialogflow {resource_type} resource name for project/location"
        )
    return cleaned


def build_crm_context_summary(
    customer_id: str,
    full_name: str,
    card_last_four: str,
    card_status: str,
    escalation_reason: str,
) -> str:
    """Build a bounded CRM context summary string for Dialogflow context ingestion."""
    segments: list[str] = [f"Customer ID: {customer_id.strip()}"]
    if full_name.strip():
        segments.append(f"Customer Name: {full_name.strip()}")
    if card_last_four.strip():
        segments.append(f"Card Ending: {card_last_four.strip()}")
    if card_status.strip():
        segments.append(f"Card Status: {card_status.strip()}")
    if escalation_reason.strip():
        segments.append(f"Escalation Reason: {escalation_reason.strip()}")
    return " | ".join(segments)


def normalize_act1_transcript_for_backfill(
    raw_turns: list[dict[str, str]],
) -> list[ConversationTurn]:
    """Map Act 1 voice transcript turns into Dialogflow END_USER/HUMAN_AGENT turns."""
    normalized: list[ConversationTurn] = []
    for turn in raw_turns:
        author: str = str(turn.get("author") or "").strip().lower()
        text: str = str(turn.get("text") or "").strip()
        if not text or author == "system":
            continue
        if author == "user":
            normalized.append(ConversationTurn(role="END_USER", text=text))
        elif author in {"agent", "human_agent"}:
            normalized.append(ConversationTurn(role="HUMAN_AGENT", text=text))
    return normalized


def _classify_pubsub_entry(
    entry: object, conversation_name: str
) -> tuple[str, str, str, dict[str, object]]:
    """Classify one Pub/Sub entry as matched, other_conversation, or malformed."""
    if not isinstance(entry, dict):
        return "skip", "", "", {}
    ack_id: str = str(entry.get("ackId") or "").strip()
    msg: object = entry.get("message")
    if not isinstance(msg, dict):
        return "malformed", ack_id, "", {}
    attrs: object = msg.get("attributes")
    attr_dict: dict[str, object] = attrs if isinstance(attrs, dict) else {}
    raw_data: str = str(msg.get("data") or "").strip()
    payload_dict: dict[str, object] | None = decode_pubsub_json_dict(raw_data)
    if payload_dict is None:
        return "malformed", ack_id, "", {}
    msg_conv: str = str(
        attr_dict.get("conversation") or payload_dict.get("conversation") or ""
    ).strip()
    if not msg_conv:
        return "malformed", ack_id, "", {}
    if msg_conv != conversation_name:
        return "other_conversation", ack_id, "", {}
    msg_id: str = str(msg.get("messageId") or "").strip()
    return "matched", ack_id, msg_id, payload_dict


def partition_pubsub_entries(
    raw_messages: list[object], conversation_name: str
) -> tuple[list[str], list[str], list[tuple[str, dict[str, object]]]]:
    """Partition Pub/Sub entries into ack_ids, nack_ids, and matched payloads."""
    ack_ids: list[str] = []
    nack_ids: list[str] = []
    matched_entries: list[tuple[str, dict[str, object]]] = []
    for entry in raw_messages:
        status, ack_id, msg_id, payload_dict = _classify_pubsub_entry(
            entry, conversation_name
        )
        if status == "skip":
            continue
        if status == "other_conversation":
            if ack_id:
                nack_ids.append(ack_id)
            continue
        if ack_id:
            ack_ids.append(ack_id)
        if status == "matched":
            matched_entries.append((msg_id, payload_dict))
    return ack_ids, nack_ids, matched_entries


def decode_pubsub_entry(
    entry: object, conversation_name: str
) -> tuple[str, str, dict[str, object]] | None:
    """Decode one Pub/Sub entry if it belongs to conversation_name."""
    status, ack_id, msg_id, payload_dict = _classify_pubsub_entry(
        entry, conversation_name
    )
    if status != "matched":
        return None
    return ack_id, msg_id, payload_dict


def build_batch_create_message_requests(
    conversation_name: str,
    end_user_participant: str,
    human_agent_participant: str,
    turns: list[ConversationTurn],
    base_time: datetime,
) -> list[dict[str, object]]:
    """Build Dialogflow batchCreate requests with unique strictly increasing UTC sendTime."""
    utc_base: datetime = base_time.astimezone(timezone.utc)
    requests_list: list[dict[str, object]] = []
    for idx, turn in enumerate(turns):
        ts: datetime = utc_base + timedelta(seconds=idx)
        send_time: str = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
        participant: str = (
            end_user_participant
            if turn.role == "END_USER"
            else human_agent_participant
        )
        requests_list.append(
            {
                "parent": conversation_name,
                "message": {
                    "participant": participant,
                    "content": turn.text,
                    "languageCode": "en-US",
                    "sendTime": send_time,
                },
            }
        )
    return requests_list
