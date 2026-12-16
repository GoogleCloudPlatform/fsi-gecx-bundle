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

"""Tier 1 unit tests for Companion Agent Pub/Sub parsing, resource validation, and backfill normalization."""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from models.agent_assist import ConversationTurn, GuidanceInstructionRule
from services.companion_client import (
    build_batch_create_message_requests,
    build_crm_context_summary,
    normalize_act1_transcript_for_backfill,
    parse_pubsub_companion_payload,
    validate_dialogflow_resource_name,
)


# Covers: Stage2-Companion-PubSubParser
def test_parse_pubsub_companion_payload_extracts_guidance_reply_and_action_key() -> (
    None
):
    rules: list[GuidanceInstructionRule] = [
        GuidanceInstructionRule(
            display_name="Regulation E (12 CFR Part 1005) Disclosure & Card Protection SOP",
            condition="Customer confirms unauthorized charges",
            actions=["Deliver Reg E disclosure", "Freeze card"],
            suggested_action_key="freeze_card",
        ),
    ]
    event_payload: dict[str, object] = {
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "displayTitle": (
                                    "Regulation E (12 CFR Part 1005) Disclosure & "
                                    "Card Protection SOP"
                                ),
                                "condition": "Customer confirms unauthorized charges",
                                "suggestedAction": (
                                    "Deliver zero-liability disclosure and freeze the card."
                                ),
                                "suggestedReply": (
                                    "Under Regulation E, you have zero liability for "
                                    "unauthorized charges."
                                ),
                            }
                        ]
                    }
                }
            }
        ]
    }

    cards, suggested_reply = parse_pubsub_companion_payload(event_payload, rules)
    assert len(cards) == 1
    assert cards[0].title.startswith("Regulation E")
    assert cards[0].suggested_action_key == "freeze_card"
    assert "zero liability" in suggested_reply


# Covers: Stage2-Companion-PubSubParser-ActionKeywordFallback
def test_parse_pubsub_companion_payload_infers_action_key_when_title_missing() -> None:
    event_payload: dict[str, object] = {
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "displayTitle": "",
                                "condition": "",
                                "suggestedAction": (
                                    "Verify the customer's identity using knowledge-based questions."
                                ),
                            },
                            {
                                "displayTitle": "",
                                "condition": "",
                                "suggestedAction": (
                                    "Deliver Regulation E disclosure and freeze the compromised card."
                                ),
                            },
                            {
                                "displayTitle": "",
                                "condition": "",
                                "suggestedAction": (
                                    "Reverse the late fee after confirming eligibility."
                                ),
                            },
                            {
                                "displayTitle": "",
                                "condition": "",
                                "suggestedAction": (
                                    "Update the credit limit once the customer confirms."
                                ),
                            },
                        ]
                    }
                }
            }
        ]
    }
    cards, _ = parse_pubsub_companion_payload(event_payload, [])
    assert [c.suggested_action_key for c in cards] == [
        "",
        "freeze_card",
        "reverse_fee",
        "update_limit",
    ]


# Covers: Stage2-Companion-StatelessResourceGuard
def test_validate_dialogflow_resource_name_enforces_project_location_and_type() -> None:
    conv: str = (
        "projects/demo-proj/locations/global/conversations/conv-123_abc"
    )
    part: str = (
        "projects/demo-proj/locations/global/conversations/conv-123_abc/"
        "participants/part-456"
    )
    assert (
        validate_dialogflow_resource_name(conv, "demo-proj", "global", "conversation")
        == conv
    )
    assert (
        validate_dialogflow_resource_name(part, "demo-proj", "global", "participant")
        == part
    )

    with pytest.raises(ValueError, match="Dialogflow"):
        validate_dialogflow_resource_name(
            "projects/evil-proj/locations/global/conversations/conv-123",
            "demo-proj",
            "global",
            "conversation",
        )

    with pytest.raises(ValueError, match="Dialogflow"):
        validate_dialogflow_resource_name(
            "projects/demo-proj/locations/global/conversations/../secrets/x",
            "demo-proj",
            "global",
            "conversation",
        )


# Covers: Stage2-Companion-BackfillNormalization
def test_normalize_act1_transcript_for_backfill_maps_roles_and_skips_system() -> None:
    raw_turns: list[dict[str, str]] = [
        {"author": "system", "text": "Connected to GECX"},
        {"author": "agent", "text": "Hi, I see a fraud alert on your card."},
        {"author": "user", "text": "Yes, please connect me to a human specialist."},
        {"author": "human_agent", "text": "Hello, I am reviewing your account."},
        {"author": "user", "text": "   "},
    ]
    normalized = normalize_act1_transcript_for_backfill(raw_turns)
    assert [(t.role, t.text) for t in normalized] == [
        ("HUMAN_AGENT", "Hi, I see a fraud alert on your card."),
        ("END_USER", "Yes, please connect me to a human specialist."),
        ("HUMAN_AGENT", "Hello, I am reviewing your account."),
    ]


# Covers: Stage2-Companion-CrmSummary
def test_build_crm_context_summary_handles_full_and_partial_customer_context() -> None:
    summary: str = build_crm_context_summary(
        customer_id="cust-001",
        full_name="Jordan Taylor",
        card_last_four="4242",
        card_status="ACTIVE",
        escalation_reason="Complex fraud and fee reversal",
    )
    assert "Jordan Taylor" in summary
    assert "4242" in summary
    assert "Complex fraud and fee reversal" in summary

    minimal: str = build_crm_context_summary(
        customer_id="cust-002",
        full_name="",
        card_last_four="",
        card_status="",
        escalation_reason="",
    )
    assert "cust-002" in minimal


# Covers: Stage2-Companion-BatchCreateSendTime
def test_build_batch_create_message_requests_assigns_unique_increasing_send_times() -> (
    None
):
    base_time: datetime = datetime(2026, 12, 16, 3, 40, 0, tzinfo=timezone.utc)
    turns: list[ConversationTurn] = [
        ConversationTurn(role="HUMAN_AGENT", text="Hi, I see a fraud alert."),
        ConversationTurn(role="END_USER", text="Please transfer me to a specialist."),
        ConversationTurn(role="HUMAN_AGENT", text="Transferring you now."),
    ]
    requests_list: list[dict[str, object]] = build_batch_create_message_requests(
        "projects/demo-proj/locations/global/conversations/conv-1",
        "projects/demo-proj/locations/global/conversations/conv-1/participants/eu-1",
        "projects/demo-proj/locations/global/conversations/conv-1/participants/ha-1",
        turns,
        base_time,
    )
    assert len(requests_list) == 3
    send_times: list[str] = []
    for req in requests_list:
        msg = req["message"]
        assert isinstance(msg, dict)
        send_time = msg["sendTime"]
        assert isinstance(send_time, str) and send_time.endswith("Z")
        send_times.append(send_time)
    assert send_times == [
        "2026-12-16T03:40:00Z",
        "2026-12-16T03:40:01Z",
        "2026-12-16T03:40:02Z",
    ]
    assert requests_list[0]["message"]["participant"].endswith("/ha-1")
    assert requests_list[1]["message"]["participant"].endswith("/eu-1")
    assert requests_list[2]["message"]["participant"].endswith("/ha-1")
