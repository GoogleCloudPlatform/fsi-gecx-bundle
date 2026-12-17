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

"""Tier 1 unit tests for CES end_session escalation parsing and LiveKit handoff payload building."""

from __future__ import annotations

import pytest

from models.ces_escalation import CesEndSessionSignal, GecxHandoffRoomGrant
from utils.ces_escalation_parser import (
    append_act1_transcript_turn,
    build_gecx_handoff_room_name,
    build_voice_terminal_event,
    parse_ces_end_session_frame,
)


# Covers: Stage2-Bidi-ParseEscalation
def test_parse_ces_end_session_frame_detects_camel_and_snake_case_escalation() -> None:
    camel = parse_ces_end_session_frame(
        {
            "endSession": {
                "metadata": {
                    "sessionEscalated": True,
                    "reason": "customer_requested_specialist",
                }
            }
        },
        {},
    )
    assert camel == CesEndSessionSignal(
        has_end_session=True,
        session_escalated=True,
        reason="customer_requested_specialist",
    )

    snake = parse_ces_end_session_frame(
        {},
        {
            "end_session": {
                "metadata": {
                    "session_escalated": True,
                    "reason": "escalate_to_human",
                }
            }
        },
    )
    assert snake.has_end_session is True
    assert snake.session_escalated is True
    assert snake.reason == "escalate_to_human"


# Covers: Stage2-Bidi-ParseNormalCloseout
def test_parse_ces_end_session_frame_distinguishes_normal_closeout_and_non_terminal() -> (
    None
):
    closeout = parse_ces_end_session_frame(
        {"endSession": {"metadata": {"reason": "consultation_complete"}}},
        {},
    )
    assert closeout.has_end_session is True
    assert closeout.session_escalated is False
    assert closeout.reason == "consultation_complete"

    non_terminal = parse_ces_end_session_frame({"sessionOutput": {"text": "Hi"}}, {})
    assert non_terminal.has_end_session is False
    assert non_terminal.session_escalated is False


# Covers: Stage2-Bidi-RoomName
def test_build_gecx_handoff_room_name_sanitizes_and_fails_fast_on_empty() -> None:
    room: str = build_gecx_handoff_room_name("session-abc_123/xyz")
    assert room.startswith("gecx-handoff-")
    assert "/" not in room

    with pytest.raises(ValueError, match="session_id"):
        build_gecx_handoff_room_name("   ")


# Covers: Stage2-Bidi-TerminalEvent
def test_build_voice_terminal_event_emits_session_escalated_with_livekit_grant() -> (
    None
):
    signal = CesEndSessionSignal(
        has_end_session=True,
        session_escalated=True,
        reason="escalate_to_human",
    )
    grant = GecxHandoffRoomGrant(
        escalation_id="esc-001",
        room_name="gecx-handoff-sess123",
        livekit_token="jwt-customer-token",
    )
    event: dict[str, str] = build_voice_terminal_event(
        signal, "sess123", "app-456", grant
    )
    assert event == {
        "type": "SESSION_ESCALATED",
        "session_id": "sess123",
        "app_id": "app-456",
        "reason": "escalate_to_human",
        "escalation_id": "esc-001",
        "room_name": "gecx-handoff-sess123",
        "livekit_token": "jwt-customer-token",
    }

    with pytest.raises(ValueError, match="handoff"):
        build_voice_terminal_event(signal, "sess123", "app-456", None)

    normal_signal = CesEndSessionSignal(
        has_end_session=True,
        session_escalated=False,
        reason="done",
    )
    assert build_voice_terminal_event(normal_signal, "sess123", "app-456", None) == {
        "type": "SESSION_END",
        "reason": "CES_END_SESSION",
    }


# Covers: Stage2-Bidi-Act1TranscriptMerge
def test_append_act1_transcript_turn_merges_cumulative_hypotheses_cleanly() -> None:
    turns: list[dict[str, str]] = []
    append_act1_transcript_turn(turns, "agent", "Hi, I'm Nova.", replace_previous=True)
    append_act1_transcript_turn(
        turns,
        "agent",
        "Hi, I'm Nova. How can I help?",
        replace_previous=True,
    )
    append_act1_transcript_turn(turns, "user", "I need", replace_previous=True)
    append_act1_transcript_turn(
        turns, "user", "I need a human specialist.", replace_previous=True
    )
    append_act1_transcript_turn(turns, "user", "   ", replace_previous=True)

    assert turns == [
        {"author": "agent", "text": "Hi, I'm Nova. How can I help?"},
        {"author": "user", "text": "I need a human specialist."},
    ]


# Covers: PR333-MustFix1-MintTokenAndFailureFallback
def test_mint_gecx_handoff_token_sets_short_ttl_and_rejects_blank_creds() -> None:
    import base64
    import json
    from services.voice_bidi_handoff import (
        build_handoff_failure_events,
        mint_gecx_handoff_token,
    )

    jwt_token: str = mint_gecx_handoff_token(
        customer_id="cust-42",
        room_name="gecx-handoff-sess42",
        api_key="test-key-123",
        api_secret="test-secret-0123456789abcdef0123456789abcdef",
        ttl_minutes=15,
    )
    parts = jwt_token.split(".")
    assert len(parts) == 3
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    assert claims["sub"] == "user-cust-42"
    assert claims["video"]["room"] == "gecx-handoff-sess42"
    assert claims["video"]["roomJoin"] is True
    assert claims["exp"] - claims["nbf"] == 900

    with pytest.raises(ValueError, match="LiveKit"):
        mint_gecx_handoff_token("cust-42", "gecx-handoff-sess42", "   ", "secret", 15)

    fallback_events = build_handoff_failure_events()
    assert [e["type"] for e in fallback_events] == ["ERROR", "SESSION_END"]
    assert fallback_events[1]["reason"] == "HANDOFF_PROVISIONING_FAILED"


# Covers: PR333-SF8-UuidRoomNameNoPrefixCollision
def test_build_gecx_handoff_room_name_uses_deterministic_uuid_without_prefix_collision() -> (
    None
):
    prefix: str = "projects/my-long-project-id/locations/us/apps/my-app/sessions/"
    room_a: str = build_gecx_handoff_room_name(f"{prefix}session-alpha-001")
    room_b: str = build_gecx_handoff_room_name(f"{prefix}session-beta-002")
    room_a_again: str = build_gecx_handoff_room_name(f"{prefix}session-alpha-001")
    assert room_a == room_a_again
    assert room_a != room_b
    assert len(room_a) == len("gecx-handoff-") + 36


# Covers: PR333-SF5-SanitizeEscalationReason
def test_sanitize_escalation_reason_bounds_and_masks_digits_while_preserving_empty_closeout() -> (
    None
):
    from utils.ces_escalation_parser import sanitize_escalation_reason

    raw: str = "  Customer\nshared card 4111-2222-3333-4444 " + ("x" * 120)
    cleaned: str = sanitize_escalation_reason(raw)
    assert "\n" not in cleaned
    assert "4111" not in cleaned
    assert len(cleaned) <= 64

    closeout = parse_ces_end_session_frame({"endSession": {"metadata": {}}}, {})
    assert closeout.has_end_session is True
    assert closeout.session_escalated is False
    assert closeout.reason == ""


# Covers: PR333-SF6-TranscriptHygieneAndBounds
def test_sanitize_act1_transcript_masks_sensitive_digits_and_caps_turns_and_length() -> (
    None
):
    from utils.ces_escalation_parser import sanitize_act1_transcript

    noisy_turns: list[dict[str, str]] = [
        {"author": "user", "text": f"Turn {i}"} for i in range(65)
    ]
    noisy_turns.append(
        {
            "author": "user",
            "text": (
                "Card 4111 2222 3333 4444 CVV 482 SSN 123-45-6789 PIN 123456 "
                "account 987654321 last4 3065 charge $1,499.00 " + ("z" * 600)
            ),
        }
    )
    sanitized: list[dict[str, str]] = sanitize_act1_transcript(noisy_turns)
    assert len(sanitized) == 60
    last_text: str = sanitized[-1]["text"]
    assert len(last_text) <= 500
    assert "4111" not in last_text
    assert "482" not in last_text
    assert "123-45-6789" not in last_text
    assert "123456" not in last_text
    assert "987654321" not in last_text
    assert "3065" in last_text
    assert "$1,499.00" in last_text


# Covers: Issue337-Task1-MaskingBypassesAndNegativeCases
@pytest.mark.parametrize(
    ("raw_text", "expected"),
    [
        ("my card is 4111  1111  1111  1111", "my card is [REDACTED-CARD]"),
        ("my card is 4111\u00a01111\t1111\n1111", "my card is [REDACTED-CARD]"),
        ("4111.1111.1111.1111", "[REDACTED-CARD]"),
        ("4111 - 1111 - 1111 - 1111", "[REDACTED-CARD]"),
        ("4111/1111/1111/1111", "[REDACTED-CARD]"),
        ("4111\u20131111\u20131111\u20131111", "[REDACTED-CARD]"),
        ("card 4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1", "card [REDACTED-CARD]"),
        ("digits 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9", "digits [REDACTED-CARD]"),
        ("4111 1111 1111 1111 12/28", "[REDACTED-CARD] 12/28"),
        ("ssn 123-45-6789", "ssn [REDACTED-SSN]"),
        ("ssn 123 45 6789", "ssn [REDACTED-SSN]"),
        ("ssn 123.45.6789", "ssn [REDACTED-SSN]"),
        ("cvv: 1 2 3", "cvv: [REDACTED]"),
        ("CVC2 is 1 2 3 4", "CVC2 is [REDACTED]"),
        ("the code on the back is 123", "the code on the back is [REDACTED]"),
        ("security code is 4 8 2", "security code is [REDACTED]"),
        ("my pin number is 1234", "my pin number is [REDACTED]"),
        ("my pin is 1 2 3 4", "my pin is [REDACTED]"),
        ("four one one one, one one one one, one one one one", "[REDACTED-NUMBER]"),
        ("Oh-one-two-three-four-five", "[REDACTED-NUMBER]"),
        ("zero one two three four five six", "[REDACTED-NUMBER]"),
    ],
)
def test_sanitize_transcript_text_and_reason_mask_all_bypass_patterns(
    raw_text: str, expected: str
) -> None:
    from utils.ces_escalation_parser import (
        sanitize_escalation_reason,
        sanitize_transcript_text,
    )

    assert sanitize_transcript_text(raw_text) == expected
    assert sanitize_escalation_reason(raw_text) == expected[:64].strip()


# Covers: Issue337-Task1-NegativeCasesAndExplicit11000Decision
@pytest.mark.parametrize(
    ("raw_text", "expected"),
    [
        ("$10,000", "$10,000"),
        ("$11,000.00", "$11,000.00"),
        ("$1,234.56", "$1,234.56"),
        ("card ending in 1234", "card ending in 1234"),
        ("call me at 3pm", "call me at 3pm"),
        ("short run one two three four five", "short run one two three four five"),
        # Explicit decision: unformatted 5-digit "11000" matches the preserved
        # 5+ digit rule (_LONG_DIGITS_RE) and is masked, while "$11,000.00" is kept.
        ("increase to 11000", "increase to [REDACTED-DIGITS]"),
    ],
)
def test_sanitize_transcript_text_preserves_safe_numbers_and_documents_five_digit_rule(
    raw_text: str, expected: str
) -> None:
    from utils.ces_escalation_parser import sanitize_transcript_text

    assert sanitize_transcript_text(raw_text) == expected


# Covers: Issue337-Task2-AuthorAllowlist
def test_sanitize_act1_transcript_allowlists_authors() -> None:
    from utils.ces_escalation_parser import sanitize_act1_transcript

    sanitized = sanitize_act1_transcript(
        [
            {"author": "user", "text": "Hello"},
            {"author": "AGENT", "text": "Hi there"},
            {"author": "system", "text": "Connected"},
            {"author": "human_agent", "text": "Spoofed specialist"},
            {"author": "", "text": "Empty author"},
            {"author": "<script>alert(1)</script>", "text": "Injected author"},
        ]
    )
    assert sanitized == [
        {"author": "user", "text": "Hello"},
        {"author": "agent", "text": "Hi there"},
        {"author": "system", "text": "Connected"},
        {"author": "system", "text": "Spoofed specialist"},
        {"author": "system", "text": "Empty author"},
        {"author": "system", "text": "Injected author"},
    ]
