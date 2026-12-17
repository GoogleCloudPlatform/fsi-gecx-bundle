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

"""Pure parsers and payload builders for CES escalation signals and Act 1 transcripts."""

from __future__ import annotations

from datetime import timedelta
import re
import uuid

from livekit import api as lk_api

from models.ces_escalation import CesEndSessionSignal, GecxHandoffRoomGrant

MAX_ESCALATION_REASON_LENGTH: int = 64
DEFAULT_ESCALATION_REASON: str = "escalate_to_human"
MAX_ACT1_TRANSCRIPT_TURNS: int = 60
MAX_ACT1_TURN_CHARS: int = 500
_ALLOWED_TRANSCRIPT_AUTHORS: frozenset[str] = frozenset({"user", "agent", "system"})

_CONTROL_CHAR_RE: re.Pattern[str] = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE: re.Pattern[str] = re.compile(r"\s+")
_CARD_CANDIDATE_RE: re.Pattern[str] = re.compile(
    r"(?<!\d)\d+(?:(?: ?[-\u2010-\u2015] ?|[ ./])\d+)*(?!\d)"
)
_CARD_SEP_SPLIT_RE: re.Pattern[str] = re.compile(r"( ?[-\u2010-\u2015] ?|[ ./])")
_GROUPED_CARD_RE: re.Pattern[str] = re.compile(
    r"(?<!\d)(?:\d{4}[\s-]){2,3}\d{4,7}(?!\d)"
)
_SSN_RE: re.Pattern[str] = re.compile(
    r"(?<!\d)\d{3}(?: ?[-\u2010-\u2015] ?|[ .])\d{2}(?: ?[-\u2010-\u2015] ?|[ .])\d{4}(?!\d)"
)
_LABELED_SECRET_RE: re.Pattern[str] = re.compile(
    r"(?i)(\b(?:cvv2?|cvc2?|security code|code on the back|pin(?: number)?)\b[^\[\]\d]{0,25}?)(?<!\d)\d(?:[ .-]?\d){2,5}(?!\d)(?![ .-]?\d)"
)
_SPOKEN_DIGIT_WORD: str = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)"
_SPOKEN_DIGITS_RE: re.Pattern[str] = re.compile(
    rf"(?i)\b{_SPOKEN_DIGIT_WORD}(?:[\s,-]+{_SPOKEN_DIGIT_WORD}){{5,}}\b"
)
_LONG_DIGITS_RE: re.Pattern[str] = re.compile(r"(?<!\d)\d{5,}(?!\d)")


def _passes_luhn(digits: str) -> bool:
    total: int = 0
    for idx, ch in enumerate(reversed(digits)):
        val: int = int(ch)
        if idx % 2 == 1:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


def _mask_card_match(match: re.Match[str]) -> str:
    span_text: str = match.group(0)
    parts: list[str] = _CARD_SEP_SPLIT_RE.split(span_text)
    digit_groups: list[str] = parts[0::2]
    total_digits: int = sum(len(group) for group in digit_groups)
    if total_digits < 13:
        return span_text

    if 13 <= total_digits <= 19:
        joined: str = "".join(digit_groups)
        all_single_digits: bool = len(digit_groups) >= 13 and all(
            len(group) == 1 for group in digit_groups
        )
        if all_single_digits or _passes_luhn(joined):
            return "[REDACTED-CARD]"

    if len(digit_groups) == 1:
        return span_text

    out: list[str] = []
    idx: int = 0
    group_count: int = len(digit_groups)
    while idx < group_count:
        acc_digits: str = ""
        all_single: bool = True
        best_end: int | None = None
        for end in range(idx, group_count):
            acc_digits += digit_groups[end]
            if len(digit_groups[end]) != 1:
                all_single = False
            digit_len: int = len(acc_digits)
            if digit_len > 19:
                break
            if 13 <= digit_len <= 19 and (
                (all_single and (end - idx + 1) >= 13) or _passes_luhn(acc_digits)
            ):
                best_end = end + 1
        if best_end is not None:
            out.append("[REDACTED-CARD]")
            idx = best_end
            if idx < group_count:
                out.append(parts[2 * idx - 1])
        else:
            out.append(digit_groups[idx])
            if idx + 1 < group_count:
                out.append(parts[2 * idx + 1])
            idx += 1
    return "".join(out)


def _mask_sensitive_text(raw_text: str) -> str:
    # Collapse all control characters and Unicode whitespace before masking so
    # double spaces or non-breaking spaces cannot split patterns apart.
    cleaned: str = _CONTROL_CHAR_RE.sub(" ", raw_text)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    cleaned = _CARD_CANDIDATE_RE.sub(_mask_card_match, cleaned)
    cleaned = _GROUPED_CARD_RE.sub("[REDACTED-NUMBER]", cleaned)
    cleaned = _SSN_RE.sub("[REDACTED-SSN]", cleaned)
    cleaned = _LABELED_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _SPOKEN_DIGITS_RE.sub("[REDACTED-NUMBER]", cleaned)
    cleaned = _LONG_DIGITS_RE.sub("[REDACTED-DIGITS]", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def sanitize_transcript_text(text: str) -> str:
    """Mask sensitive numeric patterns and bound a single Act 1 transcript turn."""
    return _mask_sensitive_text(text)[:MAX_ACT1_TURN_CHARS].strip()


def sanitize_escalation_reason(raw_reason: str) -> str:
    """Clean control characters, mask sensitive digits, and bound escalation reason."""
    return _mask_sensitive_text(raw_reason)[:MAX_ESCALATION_REASON_LENGTH].strip()


def sanitize_act1_transcript(turns: list[dict[str, str]]) -> list[dict[str, str]]:
    """Filter, mask, and retain the most recent Act 1 transcript turns."""
    sanitized: list[dict[str, str]] = []
    for turn in turns:
        cleaned_text: str = sanitize_transcript_text(str(turn.get("text") or ""))
        if not cleaned_text:
            continue
        raw_author: str = str(turn.get("author") or "").strip().lower()
        cleaned_author: str = (
            raw_author if raw_author in _ALLOWED_TRANSCRIPT_AUTHORS else "system"
        )
        sanitized.append({"author": cleaned_author, "text": cleaned_text})
    return sanitized[-MAX_ACT1_TRANSCRIPT_TURNS:]


def _extract_end_session_object(
    response: dict[str, object], session_output: dict[str, object]
) -> object:
    for container in (response, session_output):
        if "endSession" in container and container["endSession"] is not None:
            return container["endSession"]
        if "end_session" in container and container["end_session"] is not None:
            return container["end_session"]
    return None


def parse_ces_end_session_frame(
    response: dict[str, object], session_output: dict[str, object]
) -> CesEndSessionSignal:
    """Parse camelCase or snake_case CES endSession metadata from a Bidi frame."""
    end_session: object = _extract_end_session_object(response, session_output)
    if end_session is None:
        return CesEndSessionSignal(
            has_end_session=False,
            session_escalated=False,
            reason="",
        )
    if not isinstance(end_session, dict):
        return CesEndSessionSignal(
            has_end_session=True,
            session_escalated=False,
            reason="",
        )

    raw_metadata: object = end_session.get("metadata")
    metadata: dict[str, object] = (
        raw_metadata if isinstance(raw_metadata, dict) else {}
    )
    session_escalated: bool = bool(
        metadata.get("sessionEscalated") is True
        or metadata.get("session_escalated") is True
        or end_session.get("sessionEscalated") is True
        or end_session.get("session_escalated") is True
    )
    reason: str = sanitize_escalation_reason(
        str(metadata.get("reason") or end_session.get("reason") or "")
    )
    return CesEndSessionSignal(
        has_end_session=True,
        session_escalated=session_escalated,
        reason=reason,
    )


def build_gecx_handoff_room_name(session_id: str) -> str:
    """Build a deterministic UUIDv5 LiveKit handoff room name from a CES session ID."""
    trimmed: str = session_id.strip()
    if not trimmed:
        raise ValueError("session_id must not be empty")
    handoff_uuid: uuid.UUID = uuid.uuid5(uuid.NAMESPACE_URL, f"gecx-handoff:{trimmed}")
    return f"gecx-handoff-{handoff_uuid}"


def build_voice_terminal_event(
    signal: CesEndSessionSignal,
    session_id: str,
    app_id: str,
    handoff: GecxHandoffRoomGrant | None,
) -> dict[str, str]:
    """Build the terminal WebSocket event for CES normal closeout or human escalation."""
    if not signal.session_escalated:
        return {"type": "SESSION_END", "reason": "CES_END_SESSION"}

    if handoff is None:
        raise ValueError("handoff grant is required when session_escalated is True")
    cleaned_session_id: str = session_id.strip()
    cleaned_app_id: str = app_id.strip()
    cleaned_escalation_id: str = handoff.escalation_id.strip()
    cleaned_room_name: str = handoff.room_name.strip()
    cleaned_token: str = handoff.livekit_token.strip()
    if not (
        cleaned_session_id
        and cleaned_app_id
        and cleaned_escalation_id
        and cleaned_room_name
        and cleaned_token
    ):
        raise ValueError(
            "handoff grant, session_id, and app_id must all contain non-empty values"
        )

    return {
        "type": "SESSION_ESCALATED",
        "session_id": cleaned_session_id,
        "app_id": cleaned_app_id,
        "reason": sanitize_escalation_reason(signal.reason) or DEFAULT_ESCALATION_REASON,
        "escalation_id": cleaned_escalation_id,
        "room_name": cleaned_room_name,
        "livekit_token": cleaned_token,
    }


def append_act1_transcript_turn(
    turns: list[dict[str, str]],
    author: str,
    text: str,
    replace_previous: bool,
) -> None:
    """Append or replace cumulative Act 1 voice transcript turns cleanly."""
    cleaned: str = text.strip()
    if not cleaned:
        return
    if replace_previous and turns and turns[-1].get("author") == author:
        turns[-1]["text"] = cleaned
        return
    turns.append({"author": author, "text": cleaned})


def mint_gecx_handoff_token(
    customer_id: str,
    room_name: str,
    api_key: str,
    api_secret: str,
    ttl_minutes: int,
) -> str:
    """Mint a short-lived customer-only LiveKit JWT for a GECX escalation room."""
    cleaned_key: str = api_key.strip()
    cleaned_secret: str = api_secret.strip()
    if not cleaned_key or not cleaned_secret:
        raise ValueError("LiveKit API credentials must be configured")
    token: lk_api.AccessToken = lk_api.AccessToken(cleaned_key, cleaned_secret)
    token.with_identity(f"user-{customer_id}")
    token.with_ttl(timedelta(minutes=ttl_minutes))
    token.with_grants(
        lk_api.VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
        )
    )
    return token.to_jwt()
