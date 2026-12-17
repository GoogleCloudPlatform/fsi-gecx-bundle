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
import unicodedata
import uuid

from livekit import api as lk_api

from models.ces_escalation import CesEndSessionSignal, GecxHandoffRoomGrant

MAX_ESCALATION_REASON_LENGTH: int = 64
DEFAULT_ESCALATION_REASON: str = "escalate_to_human"
MAX_ACT1_TRANSCRIPT_TURNS: int = 60
MAX_ACT1_TURN_CHARS: int = 500
_ALLOWED_TRANSCRIPT_AUTHORS: frozenset[str] = frozenset({"user", "agent", "system"})
_TRAILING_CARD_SECRET_WINDOW_CHARS: int = 40
_MAX_CROSS_TURN_USER_TURNS: int = 3

_DASH_TRANSLATION: dict[int, str] = str.maketrans(
    {
        "\u2212": "-",
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
    }
)
_SPOKEN_DIGIT_VALUES: dict[str, str] = {
    "zero": "0",
    "oh": "0",
    "o": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}
_SPOKEN_WORD_PATTERN: str = "|".join(_SPOKEN_DIGIT_VALUES)
_SPOKEN_UNIT_PATTERN: str = (
    rf"(?:(?:double|triple)\s+)?(?:{_SPOKEN_WORD_PATTERN})(?!')"
)
_SPOKEN_UNIT_RE: re.Pattern[str] = re.compile(
    rf"(?i)\b(?:(?P<mult>double|triple)\s+)?(?P<word>{_SPOKEN_WORD_PATTERN})\b(?!')"
)
_SPOKEN_RUN_RE: re.Pattern[str] = re.compile(
    rf"(?i)\b{_SPOKEN_UNIT_PATTERN}(?:[\s,-]+{_SPOKEN_UNIT_PATTERN})*\b"
)
_SECRET_KEYWORD_PATTERN: str = (
    r"(?:cvv2?|cvc2?|security code|code on the back|the code is|pin number|pins?|p ?i ?n|ssn)"
)
_SECRET_KEYWORD_PREFIX_RE: re.Pattern[str] = re.compile(
    rf"(?i)\b{_SECRET_KEYWORD_PATTERN}\b(?:\s*(?:is|:|#))?\s+$"
)

_CONTROL_CHAR_RE: re.Pattern[str] = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE: re.Pattern[str] = re.compile(r"\s+")
# After Step 1 normalization, whitespace is single spaces and dashes are ASCII '-'.
_CARD_CANDIDATE_RE: re.Pattern[str] = re.compile(
    r"(?<!\d)\d+(?:(?: ?[,.;:/-]+ ?| )\d+)*(?!\d)"
)
_CARD_SEP_SPLIT_RE: re.Pattern[str] = re.compile(r"( ?[,.;:/-]+ ?| )")
_TRAILING_CARD_SECRET_RE: re.Pattern[str] = re.compile(
    r"(?<![\d,$])(?:(?:0[1-9]|1[0-2])/(?:\d{4}|\d{2})(?!\d)|\d{3,4}(?!\d)(?!,\d{3})(?!\.\d))"
)
_SSN_RE: re.Pattern[str] = re.compile(r"(?<!\d)\d{3}(?: ?- ?|[ .])\d{2}(?: ?- ?|[ .])\d{4}(?!\d)")
_LABELED_SECRET_RE: re.Pattern[str] = re.compile(
    rf"(?i)(\b{_SECRET_KEYWORD_PATTERN}\b[^\[\]\d]{{0,40}}?)(?<!\d)(?:\d{{3,6}}|\d(?:[ .-]\d){{2,5}})(?!\d)"
)
_LONG_DIGITS_RE: re.Pattern[str] = re.compile(r"(?<!\d)\d{6,}(?!\d)")


def _normalize_text(raw_text: str) -> str:
    """Apply NFKC, strip Unicode Cf chars, unify dashes, and collapse whitespace."""
    normalized: str = unicodedata.normalize("NFKC", raw_text)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    normalized = _CONTROL_CHAR_RE.sub(" ", normalized).translate(_DASH_TRANSLATION)
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def _convert_spoken_digits(text: str) -> str:
    """Convert spoken digit runs (and post-keyword single digit words) to numerals."""

    def _replace_run(match: re.Match[str]) -> str:
        run_text: str = match.group(0)
        units: list[re.Match[str]] = list(_SPOKEN_UNIT_RE.finditer(run_text))
        expanded_parts: list[str] = []
        for unit in units:
            digit: str = _SPOKEN_DIGIT_VALUES[unit.group("word").lower()]
            mult: str | None = unit.group("mult")
            repeat: int = 3 if mult and mult.lower() == "triple" else (2 if mult else 1)
            expanded_parts.append(digit * repeat)
        total_digits: int = sum(len(part) for part in expanded_parts)

        if total_digits == 1:
            if _SECRET_KEYWORD_PREFIX_RE.search(text[: match.start()]):
                return expanded_parts[0]
            return run_text

        if (
            total_digits == 2
            and len(units) == 2
            and "," in run_text
            and units[0].group("word").lower() in {"oh", "o"}
        ):
            return run_text

        if total_digits >= 3:
            return "".join(expanded_parts)

        # Two plain digit words (e.g., "one two") -> keep separator structure
        out: list[str] = []
        cursor: int = 0
        for unit, digits in zip(units, expanded_parts, strict=True):
            out.append(run_text[cursor : unit.start()])
            out.append(digits)
            cursor = unit.end()
        out.append(run_text[cursor:])
        return "".join(out)

    return _SPOKEN_RUN_RE.sub(_replace_run, text)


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
        if _passes_luhn(joined):
            return "[REDACTED-CARD]"
        if len(digit_groups) == 1:
            return "[REDACTED-NUMBER]"

    if len(digit_groups) == 1:
        return span_text

    out: list[str] = []
    idx: int = 0
    group_count: int = len(digit_groups)
    found_luhn: bool = False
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
            if 13 <= digit_len <= 19 and _passes_luhn(acc_digits):
                best_end = end + 1
                if not all_single:
                    break
            elif best_end is not None and not all_single:
                break
        if best_end is not None:
            found_luhn = True
            out.append("[REDACTED-CARD]")
            idx = best_end
            if idx < group_count:
                out.append(parts[2 * idx - 1])
        else:
            out.append(digit_groups[idx])
            if idx + 1 < group_count:
                out.append(parts[2 * idx + 1])
            idx += 1

    if not found_luhn and 13 <= total_digits <= 19:
        return "[REDACTED-NUMBER]"
    return "".join(out)


def _mask_trailing_card_secrets(text: str) -> str:
    """Mask expiry (MM/YY, MM/YYYY, MMYY) or 3-4 digit CVV within ~40 chars after [REDACTED-CARD]."""
    marker: str = "[REDACTED-CARD]"
    if marker not in text:
        return text
    out: list[str] = []
    cursor: int = 0
    text_len: int = len(text)
    while cursor < text_len:
        pos: int = text.find(marker, cursor)
        if pos == -1:
            out.append(text[cursor:])
            break
        marker_end: int = pos + len(marker)
        out.append(text[cursor:marker_end])
        window_end: int = min(text_len, marker_end + _TRAILING_CARD_SECRET_WINDOW_CHARS)
        next_marker: int = text.find(marker, marker_end, window_end)
        if next_marker != -1:
            window_end = next_marker
        window: str = text[marker_end:window_end]
        out.append(_TRAILING_CARD_SECRET_RE.sub("[REDACTED]", window))
        cursor = window_end
    return "".join(out)


def _mask_sensitive_text(raw_text: str) -> str:
    cleaned: str = _normalize_text(raw_text)
    if not cleaned:
        return ""
    cleaned = _convert_spoken_digits(cleaned)
    cleaned = _CARD_CANDIDATE_RE.sub(_mask_card_match, cleaned)
    cleaned = _mask_trailing_card_secrets(cleaned)
    cleaned = _SSN_RE.sub("[REDACTED-SSN]", cleaned)
    cleaned = _LABELED_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _LONG_DIGITS_RE.sub("[REDACTED-DIGITS]", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def sanitize_transcript_text(text: str) -> str:
    """Mask sensitive numeric patterns and bound a single Act 1 transcript turn."""
    return _mask_sensitive_text(text)[:MAX_ACT1_TURN_CHARS].strip()


def sanitize_escalation_reason(raw_reason: str) -> str:
    """Clean control characters, mask sensitive digits, and bound escalation reason."""
    return _mask_sensitive_text(raw_reason)[:MAX_ESCALATION_REASON_LENGTH].strip()


def _mask_cross_turn_user_cards(turns: list[dict[str, str]]) -> list[dict[str, str]]:
    """Mask card numbers split across up to 3 consecutive user turns."""
    turn_spans: dict[int, list[tuple[int, int, str]]] = {}
    for idx, turn in enumerate(turns):
        if turn["author"] != "user":
            continue
        spans: list[tuple[int, int, str]] = []
        for m in _CARD_CANDIDATE_RE.finditer(turn["text"]):
            digits: str = "".join(_CARD_SEP_SPLIT_RE.split(m.group(0))[0::2])
            if digits:
                spans.append((m.start(), m.end(), digits))
        if spans:
            turn_spans[idx] = spans

    # Walk contiguous runs of user turns that each contain digit groups.
    replacements_by_turn: dict[int, list[tuple[int, int]]] = {}
    idx: int = 0
    total_turns: int = len(turns)
    while idx < total_turns:
        if idx not in turn_spans:
            idx += 1
            continue
        run_end: int = idx
        while run_end + 1 < total_turns and (run_end + 1) in turn_spans:
            run_end += 1

        # Flatten candidate spans in [idx..run_end] and check windows spanning 2..3 consecutive user turns.
        flat: list[tuple[int, int, int, str]] = []
        for t_idx in range(idx, run_end + 1):
            for start, end, digits in turn_spans[t_idx]:
                flat.append((t_idx, start, end, digits))

        flat_idx: int = 0
        while flat_idx < len(flat):
            acc: str = ""
            first_turn: int = flat[flat_idx][0]
            best_end: int | None = None
            for end_idx in range(flat_idx, len(flat)):
                cur_turn: int = flat[end_idx][0]
                if cur_turn - first_turn + 1 > _MAX_CROSS_TURN_USER_TURNS:
                    break
                acc += flat[end_idx][3]
                if len(acc) > 19:
                    break
                if cur_turn > first_turn and 13 <= len(acc) <= 19 and _passes_luhn(acc):
                    best_end = end_idx + 1
                    break
            if best_end is not None:
                for k in range(flat_idx, best_end):
                    t_k, s_k, e_k, _ = flat[k]
                    replacements_by_turn.setdefault(t_k, []).append((s_k, e_k))
                flat_idx = best_end
            else:
                flat_idx += 1

        idx = run_end + 1

    if not replacements_by_turn:
        return turns

    updated: list[dict[str, str]] = list(turns)
    for t_idx, ranges in replacements_by_turn.items():
        text: str = updated[t_idx]["text"]
        pieces: list[str] = []
        pos: int = 0
        for s_pos, e_pos in sorted(ranges):
            if s_pos < pos:
                continue
            pieces.append(text[pos:s_pos])
            pieces.append("[REDACTED-CARD]")
            pos = e_pos
        pieces.append(text[pos:])
        masked_text: str = _mask_trailing_card_secrets("".join(pieces))
        updated[t_idx] = {
            "author": updated[t_idx]["author"],
            "text": _WHITESPACE_RE.sub(" ", masked_text).strip()[:MAX_ACT1_TURN_CHARS].strip(),
        }
    return updated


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
    sanitized = _mask_cross_turn_user_cards(sanitized)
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
