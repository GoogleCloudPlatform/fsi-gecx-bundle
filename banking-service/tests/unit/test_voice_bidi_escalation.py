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

import time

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
        ("It's 4111, 1111, 1111, 1111.", "It's [REDACTED-CARD]."),
        ("4111. 1111. 1111. 1111.", "[REDACTED-CARD]."),
        ("4111.1111.1111.1111", "[REDACTED-CARD]"),
        ("4111... 1111... 1111... 1111", "[REDACTED-CARD]"),
        ("4111 - 1111 - 1111 - 1111", "[REDACTED-CARD]"),
        ("4111/1111/1111/1111", "[REDACTED-CARD]"),
        ("4111\u20131111\u20131111\u20131111", "[REDACTED-CARD]"),
        ("4111\u200b1111\u200b1111\u200b1111", "[REDACTED-CARD]"),
        ("4111\xad1111\xad1111\xad1111", "[REDACTED-CARD]"),
        ("4111\u22121111\u22121111\u22121111", "[REDACTED-CARD]"),
        ("card 4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1", "card [REDACTED-CARD]"),
        ("digits 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9", "digits [REDACTED-NUMBER]"),
        ("4111 1111 1111 1111, 12/27, 123", "[REDACTED-CARD], [REDACTED], [REDACTED]"),
        (
            "Sure, 4111 1111 1111 1111, expires 12/27, and the code is 123.",
            "Sure, [REDACTED-CARD], expires [REDACTED], and the code is [REDACTED].",
        ),
        ("4111 1111 1111 1111 1227", "[REDACTED-CARD] [REDACTED]"),
        ("4111 one one one one 1111 1111", "[REDACTED-CARD]"),
        (
            "four double one one double one one one double one one one double one one",
            "[REDACTED-NUMBER]",
        ),
        (
            "four one one one. one one one one. one one one one. one one one one.",
            "[REDACTED-CARD].",
        ),
        ("ssn 123-45-6789", "ssn [REDACTED-SSN]"),
        ("ssn 123 45 6789", "ssn [REDACTED-SSN]"),
        ("ssn 123.45.6789", "ssn [REDACTED-SSN]"),
        ("cvv: 1 2 3", "cvv: [REDACTED]"),
        ("CVC2 is 1 2 3 4", "CVC2 is [REDACTED]"),
        ("cvv seven three one", "cvv [REDACTED]"),
        ("the code on the back is seven three one", "the code on the back is [REDACTED]"),
        ("security code is 4 8 2", "security code is [REDACTED]"),
        ("my pin is one two three four", "my pin is [REDACTED]"),
        ("my pin number is 1234", "my pin number is [REDACTED]"),
        ("my pin is 1 2 3 4", "my pin is [REDACTED]"),
        ("p i n is 1 2 3 4", "p i n is [REDACTED]"),
        ("cvv is 482 1234", "cvv is [REDACTED] 1234"),
        ("cvv is 482 12/28", "cvv is [REDACTED] 12/28"),
        ("my pin is 1234 5678", "my pin is [REDACTED] 5678"),
        ("my ssn is 6789", "my ssn is [REDACTED]"),
        ("pin: 1, 2, 3, 4", "pin: [REDACTED]"),
        ("pin is 12-34", "pin is [REDACTED]"),
        ("uh my pin is uh one two uh three four", "uh my pin is uh [REDACTED]"),
        ("4111 uh 1111 uh 1111 uh 1111", "[REDACTED-CARD]"),
        (
            "four one one one uh one one one one um one one one one one one one one",
            "[REDACTED-CARD]",
        ),
        (
            "four one one one, uh, one one one one, uh, one one one one, uh, one one one one",
            "[REDACTED-CARD]",
        ),
        (
            "my card is 8778 um nine three two eight, uh, seven nine two one 7427",
            "my card is [REDACTED-CARD]",
        ),
        (
            "4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 7 3 1",
            "[REDACTED-CARD] [REDACTED]",
        ),
        (
            "4111 1111 1111 1111 uh 7 3 1",
            "[REDACTED-CARD] uh [REDACTED]",
        ),
        (
            "four one one one one one one one one one one one one one one one uh seven three one",
            "[REDACTED-CARD] uh [REDACTED]",
        ),
        (
            "My card 4111 1111 1111 1111 was charged 250 dollars",
            "My card [REDACTED-CARD] was charged 250 dollars",
        ),
        ("four one one one, one one one one, one one one one", "[REDACTED-DIGITS]"),
        ("Oh-one-two-three-four-five", "[REDACTED-DIGITS]"),
        ("zero one two three four five six", "[REDACTED-DIGITS]"),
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


# Covers: Issue337-ReviewFollowup-ReasonMasking
def test_sanitize_escalation_reason_masks_comma_separated_card_preserving_reason() -> (
    None
):
    from utils.ces_escalation_parser import sanitize_escalation_reason

    assert (
        sanitize_escalation_reason("4111, 1111, 1111, 1111 dispute")
        == "[REDACTED-CARD] dispute"
    )


# Covers: Issue337-Task1-NegativeCasesAndProsePreservation
@pytest.mark.parametrize(
    "safe_text",
    [
        "$10,000",
        "$11,000.00",
        "$1,234.56",
        "increase to 11000",
        "card ending in 1234",
        "call me at 3pm",
        "one of my cards",
        "Oh one more thing",
        "I called one, two, three times about this",
        "I have two five-dollar charges",
        "Paid 12.50, 13.75, 99.99, 100.00 last week",
        "2026-04-17",
        "04/17/1990",
        "555-123-4567",
        "1-800-555-1234",
        "I have two cards and one account",
    ],
)
def test_sanitize_transcript_text_preserves_safe_numbers_and_prose(
    safe_text: str,
) -> None:
    from utils.ces_escalation_parser import sanitize_transcript_text

    assert sanitize_transcript_text(safe_text) == safe_text


# Covers: Issue337-Task2-AuthorAllowlistAndCrossTurnSplit
def test_sanitize_act1_transcript_allowlists_authors_and_masks_cross_turn_cards() -> (
    None
):
    from utils.ces_escalation_parser import sanitize_act1_transcript

    sanitized = sanitize_act1_transcript(
        [
            {"author": "user", "text": "Hello"},
            {"author": "AGENT", "text": "Hi there"},
            {"author": "human_agent", "text": "Specialist reply"},
            {"author": "system", "text": "Connected"},
            {"author": "supervisor", "text": "Spoofed role"},
            {"author": "", "text": "Empty author"},
            {"author": "<script>alert(1)</script>", "text": "Injected author"},
        ]
    )
    assert sanitized == [
        {"author": "user", "text": "Hello"},
        {"author": "agent", "text": "Hi there"},
        {"author": "human_agent", "text": "Specialist reply"},
        {"author": "system", "text": "Connected"},
        {"author": "system", "text": "Spoofed role"},
        {"author": "system", "text": "Empty author"},
        {"author": "system", "text": "Injected author"},
    ]

    split_two = sanitize_act1_transcript(
        [
            {"author": "user", "text": "my card number is 4111 1111"},
            {"author": "user", "text": "1111 1111"},
        ]
    )
    assert split_two == [
        {"author": "user", "text": "my card number is [REDACTED-CARD]"},
        {"author": "user", "text": "[REDACTED-CARD]"},
    ]

    split_three = sanitize_act1_transcript(
        [
            {"author": "user", "text": "4111 1111"},
            {"author": "user", "text": "1111"},
            {"author": "user", "text": "1111"},
        ]
    )
    assert split_three == [
        {"author": "user", "text": "[REDACTED-CARD]"},
        {"author": "user", "text": "[REDACTED-CARD]"},
        {"author": "user", "text": "[REDACTED-CARD]"},
    ]

    with_agent_between = sanitize_act1_transcript(
        [
            {"author": "user", "text": "my card number is 4111 1111"},
            {"author": "agent", "text": "Thanks, and the rest?"},
            {"author": "user", "text": "1111 1111"},
        ]
    )
    assert with_agent_between == [
        {"author": "user", "text": "my card number is [REDACTED-CARD]"},
        {"author": "agent", "text": "Thanks, and the rest?"},
        {"author": "user", "text": "[REDACTED-CARD]"},
    ]

    currency_cross_turn = sanitize_act1_transcript(
        [
            {"author": "user", "text": "My limit was $10,000.00"},
            {"author": "user", "text": "Please raise it to $18,000.00"},
        ]
    )
    assert currency_cross_turn == [
        {"author": "user", "text": "My limit was $10,000.00"},
        {"author": "user", "text": "Please raise it to $18,000.00"},
    ]

    with_digit_free_user_between = sanitize_act1_transcript(
        [
            {"author": "user", "text": "4111 1111"},
            {"author": "user", "text": "sorry hold on"},
            {"author": "user", "text": "1111 1111"},
        ]
    )
    assert with_digit_free_user_between == [
        {"author": "user", "text": "[REDACTED-CARD]"},
        {"author": "user", "text": "sorry hold on"},
        {"author": "user", "text": "[REDACTED-CARD]"},
    ]


# Covers: Issue337-FillerRound-NormalizeBeforeTruncateAndOverlapMerge
def test_normalize_before_truncate_and_apply_replacements_overlap_merge() -> None:
    from utils.ces_escalation_parser import (
        _apply_replacements,
        sanitize_transcript_text,
    )

    leading_spaces_card: str = (" " * 1990) + "4111 1111 1111 1111"
    cleaned_spaces: str = sanitize_transcript_text(leading_spaces_card)
    assert cleaned_spaces == "[REDACTED-CARD]"
    assert "4111" not in cleaned_spaces

    boundary_card: str = ("a" * 1995) + " 4111 1111 1111 1111"
    cleaned_boundary: str = sanitize_transcript_text(boundary_card)
    assert "4111" not in cleaned_boundary
    assert "1111" not in cleaned_boundary

    assert (
        _apply_replacements(
            "0123456789abcdef",
            [(2, 8, "[SHORT]"), (5, 13, "[REDACTED-CARD]"), (3, 6, "[INNER]")],
        )
        == "01[REDACTED-CARD]def"
    )


# Covers: Issue337-ReviewFollowup-LinearTimeAdversarialInput
@pytest.mark.parametrize(
    "adversarial",
    [
        ("1 " * 2500) + ("one " * 1000) + ("pin " + "a" * 50) * 20,
        "a one " * 2000,
        "pin one " * 2000,
    ],
    ids=["mixed_digits_words", "a_one_2000", "pin_one_2000"],
)
def test_sanitize_transcript_text_runs_linear_time_on_10k_adversarial_input(
    adversarial: str,
) -> None:
    from utils.ces_escalation_parser import _mask_sensitive_text, sanitize_transcript_text

    assert len(adversarial) >= 10000
    start: float = time.perf_counter()
    _mask_sensitive_text(adversarial)
    sanitize_transcript_text(adversarial)
    elapsed: float = time.perf_counter() - start
    assert elapsed < 0.1
