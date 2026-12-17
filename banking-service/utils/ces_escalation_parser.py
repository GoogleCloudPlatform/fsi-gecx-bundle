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
_ALLOWED_TRANSCRIPT_AUTHORS: frozenset[str] = frozenset(
    {"user", "agent", "human_agent", "system"}
)
_TRAILING_CARD_SECRET_WINDOW_CHARS: int = 40
_MAX_CROSS_TURN_USER_TURNS: int = 3
_SPOKEN_KEYWORD_LOOKBACK_CHARS: int = 48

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
    rf"(?i)\b{_SPOKEN_UNIT_PATTERN}(?:[\s,-]+(?:(?:uh|um|er)[\s,-]+){{0,2}}{_SPOKEN_UNIT_PATTERN})*\b"
)
_FILLER_WORD_RE: re.Pattern[str] = re.compile(r"(?i)\b(?:uh|um|er)\b")
_SECRET_KEYWORD_PATTERN: str = (
    r"(?:cvv2?|cvc2?|security code|code on the back|the code is|pin number|pins?|p ?i ?n|ssn)"
)
_SECRET_KEYWORD_PREFIX_RE: re.Pattern[str] = re.compile(
    rf"(?i)\b{_SECRET_KEYWORD_PATTERN}\b(?:\s*(?:is|:|#))?(?:\s+(?:uh|um|er))?\s+$"
)

_CONTROL_CHAR_RE: re.Pattern[str] = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE: re.Pattern[str] = re.compile(r"\s+")
# Money expressions treated as hard boundaries so currency amounts are never card fragments.
_MONEY_TOKEN_RE: re.Pattern[str] = re.compile(
    r"(?:\$\d{1,3}(?:,\d{3})*(?:\.\d{2})?|\$\d+(?:\.\d{2})?|(?<![\d.])\d+\.\d{2}(?![\d.]))"
)
_CARD_SEP_PATTERN: str = (
    r"(?: ?[,.;:/-]+ ?| )(?:(?i:uh|um|er)(?: ?[,.;:/-]+ ?| ))?"
)
_CARD_CANDIDATE_RE: re.Pattern[str] = re.compile(
    rf"(?<![\d$])\d+(?:{_CARD_SEP_PATTERN}\d+)*(?!\d)"
)
_CARD_SEP_SPLIT_RE: re.Pattern[str] = re.compile(rf"({_CARD_SEP_PATTERN})")
_TRAILING_CARD_SECRET_RE: re.Pattern[str] = re.compile(
    r"(?i)(?<![\d,$])(?:"
    r"(?:0[1-9]|1[0-2])/(?:\d{4}|\d{2})(?!\d)"
    r"|\d{3,4}(?!\d)(?!,\d{3})(?!\.\d)(?!\s+(?:dollars|usd|bucks|cents)\b)"
    r"|\d(?:[ .,-]{1,3}(?:(?:uh|um|er)[ .,-]{1,3})?\d){2,3}(?!\d)(?!\s+(?:dollars|usd|bucks|cents)\b)"
    r")"
)
_TRUNCATED_DIGIT_TAIL_RE: re.Pattern[str] = re.compile(r"[\d\s,.;:/-]+$")
_SSN_RE: re.Pattern[str] = re.compile(
    r"(?<!\d)\d{3}(?: ?- ?|[ .])\d{2}(?: ?- ?|[ .])\d{4}(?!\d)"
)
_SECRET_SEP_PATTERN: str = r"[ .,-]{1,3}(?:(?:uh|um|er)[ .,-]{1,3})?"
_LABELED_SECRET_RE: re.Pattern[str] = re.compile(
    rf"(?i)\b{_SECRET_KEYWORD_PATTERN}\b[^\[\]\d\x00]{{0,40}}?"
    rf"(?<!\d)(?P<secret>\d{{3,6}}(?!\d)(?!/\d)|\d{{1,2}}(?:{_SECRET_SEP_PATTERN}\d{{1,4}}(?!/\d)){{1,5}}(?!\d))"
)
_DIGIT_GROUP_RE: re.Pattern[str] = re.compile(r"\d+")
_LONG_DIGITS_RE: re.Pattern[str] = re.compile(r"(?<!\d)\d{6,}(?!\d)")


def _normalize_text(raw_text: str) -> str:
    """Apply NFKC, strip Unicode Cf chars, unify dashes, and collapse whitespace."""
    normalized: str = unicodedata.normalize("NFKC", raw_text)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    normalized = _CONTROL_CHAR_RE.sub(" ", normalized).translate(_DASH_TRANSLATION)
    return _WHITESPACE_RE.sub(" ", normalized).strip()


def _convert_spoken_digits_with_map(
    normalized: str,
) -> tuple[str, list[int], list[int]]:
    """Build a spoken-digit-converted working copy plus 1:1 character offset maps back to normalized."""
    work_chars: list[str] = []
    orig_starts: list[int] = []
    orig_ends: list[int] = []
    cursor: int = 0

    def _append_unchanged(start: int, end: int) -> None:
        for idx in range(start, end):
            work_chars.append(normalized[idx])
            orig_starts.append(idx)
            orig_ends.append(idx + 1)

    for match in _SPOKEN_RUN_RE.finditer(normalized):
        m_start: int = match.start()
        m_end: int = match.end()
        if m_start > cursor:
            _append_unchanged(cursor, m_start)

        run_text: str = match.group(0)
        units: list[re.Match[str]] = list(_SPOKEN_UNIT_RE.finditer(run_text))
        expanded_parts: list[str] = []
        for unit in units:
            digit: str = _SPOKEN_DIGIT_VALUES[unit.group("word").lower()]
            mult: str | None = unit.group("mult")
            repeat: int = (
                3 if mult and mult.lower() == "triple" else (2 if mult else 1)
            )
            expanded_parts.append(digit * repeat)
        total_digits: int = sum(len(part) for part in expanded_parts)

        should_convert: bool = True
        if total_digits == 1:
            tail: str = normalized[
                max(0, m_start - _SPOKEN_KEYWORD_LOOKBACK_CHARS) : m_start
            ]
            should_convert = bool(_SECRET_KEYWORD_PREFIX_RE.search(tail))
        elif (
            total_digits == 2
            and len(units) == 2
            and "," in run_text
            and units[0].group("word").lower() in {"oh", "o"}
        ):
            should_convert = False

        if not should_convert:
            _append_unchanged(m_start, m_end)
        elif total_digits >= 6 or (total_digits >= 3 and not _FILLER_WORD_RE.search(run_text)):
            # Collapse contiguous non-filler spoken runs to digits while keeping
            # filler words ("uh"/"um"/"er") intact as group/CVV separators.
            group_digits: list[str] = []
            group_orig_start: int | None = None
            group_orig_end: int = m_start
            local_pos: int = 0

            def _flush_group() -> None:
                nonlocal group_orig_start
                if group_orig_start is None:
                    return
                for ch in "".join(group_digits):
                    work_chars.append(ch)
                    orig_starts.append(group_orig_start)
                    orig_ends.append(group_orig_end)
                group_digits.clear()
                group_orig_start = None

            for unit, digits in zip(units, expanded_parts, strict=True):
                gap: str = run_text[local_pos : unit.start()]
                if group_orig_start is not None and _FILLER_WORD_RE.search(gap):
                    _flush_group()
                    _append_unchanged(m_start + local_pos, m_start + unit.start())
                elif group_orig_start is None and unit.start() > local_pos:
                    _append_unchanged(m_start + local_pos, m_start + unit.start())

                if group_orig_start is None:
                    group_orig_start = m_start + unit.start()
                group_digits.append(digits)
                group_orig_end = m_start + unit.end()
                local_pos = unit.end()

            _flush_group()
            if local_pos < len(run_text):
                _append_unchanged(m_start + local_pos, m_end)
        else:
            local_pos = 0
            for unit, digits in zip(units, expanded_parts, strict=True):
                if unit.start() > local_pos:
                    _append_unchanged(m_start + local_pos, m_start + unit.start())
                u_orig_start: int = m_start + unit.start()
                u_orig_end: int = m_start + unit.end()
                for ch in digits:
                    work_chars.append(ch)
                    orig_starts.append(u_orig_start)
                    orig_ends.append(u_orig_end)
                local_pos = unit.end()
            if local_pos < len(run_text):
                _append_unchanged(m_start + local_pos, m_end)

        cursor = m_end

    if cursor < len(normalized):
        _append_unchanged(cursor, len(normalized))

    return "".join(work_chars), orig_starts, orig_ends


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


def _find_card_replacements(match: re.Match[str]) -> list[tuple[int, int, str]]:
    """Return (work_start, work_end, token) replacements for card spans in a candidate match."""
    span_start: int = match.start()
    span_text: str = match.group(0)
    parts: list[str] = _CARD_SEP_SPLIT_RE.split(span_text)
    digit_groups: list[str] = parts[0::2]
    total_digits: int = sum(len(group) for group in digit_groups)
    if total_digits < 13:
        return []

    if 13 <= total_digits <= 19:
        joined: str = "".join(digit_groups)
        if _passes_luhn(joined):
            return [(span_start, match.end(), "[REDACTED-CARD]")]
        if len(digit_groups) == 1:
            return [(span_start, match.end(), "[REDACTED-NUMBER]")]

    if len(digit_groups) == 1:
        return []

    # Compute exact character offset of each digit group within span_text.
    group_offsets: list[tuple[int, int]] = []
    pos: int = span_start
    for part_idx, part in enumerate(parts):
        if part_idx % 2 == 0:
            group_offsets.append((pos, pos + len(part)))
        pos += len(part)

    replacements: list[tuple[int, int, str]] = []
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
            if 13 <= digit_len <= 19 and _passes_luhn(acc_digits):
                best_end = end + 1
                if not all_single:
                    break
            elif best_end is not None and not all_single:
                break
        if best_end is not None:
            replacements.append(
                (group_offsets[idx][0], group_offsets[best_end - 1][1], "[REDACTED-CARD]")
            )
            idx = best_end
        else:
            idx += 1

    if not replacements and 13 <= total_digits <= 19:
        return [(span_start, match.end(), "[REDACTED-NUMBER]")]
    return replacements


def _blank_out(buf: list[str], start: int, end: int) -> None:
    for idx in range(start, end):
        buf[idx] = "\x00"


def _apply_replacements(text: str, replacements: list[tuple[int, int, str]]) -> str:
    if not replacements:
        return text
    sorted_reps: list[tuple[int, int, str]] = sorted(
        replacements, key=lambda item: (item[0], -item[1])
    )
    merged: list[tuple[int, int, str]] = []
    for start, end, token in sorted_reps:
        if start >= end:
            continue
        if not merged or start >= merged[-1][1]:
            merged.append((start, end, token))
            continue
        prev_start, prev_end, prev_token = merged[-1]
        new_end: int = max(prev_end, end)
        new_token: str = (
            token if (end - start) > (prev_end - prev_start) else prev_token
        )
        merged[-1] = (prev_start, new_end, new_token)

    out: list[str] = []
    cursor: int = 0
    for start, end, token in merged:
        out.append(text[cursor:start])
        out.append(token)
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def _mask_trailing_card_secrets_in_text(text: str) -> str:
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


def _mask_sensitive_text(
    raw_text: str, max_normalized_chars: int | None = None
) -> str:
    normalized: str = _normalize_text(raw_text)
    if not normalized:
        return ""
    if max_normalized_chars is not None and len(normalized) > max_normalized_chars:
        normalized = _TRUNCATED_DIGIT_TAIL_RE.sub(
            "", normalized[:max_normalized_chars]
        ).strip()
        if not normalized:
            return ""

    work_text, orig_starts, orig_ends = _convert_spoken_digits_with_map(normalized)
    scan_buf: list[str] = list(work_text)
    card_buf: list[str] = list(work_text)
    for money_match in _MONEY_TOKEN_RE.finditer(work_text):
        _blank_out(card_buf, money_match.start(), money_match.end())

    work_replacements: list[tuple[int, int, str]] = []
    card_spans: list[tuple[int, int]] = []
    for card_match in _CARD_CANDIDATE_RE.finditer("".join(card_buf)):
        for w_s, w_e, token in _find_card_replacements(card_match):
            work_replacements.append((w_s, w_e, token))
            _blank_out(scan_buf, w_s, w_e)
            if token == "[REDACTED-CARD]":
                card_spans.append((w_s, w_e))

    # Trailing expiry/CVV after [REDACTED-CARD]
    work_len: int = len(work_text)
    for idx, (_c_start, c_end) in enumerate(card_spans):
        next_card_start: int = (
            card_spans[idx + 1][0] if idx + 1 < len(card_spans) else work_len
        )
        win_end: int = min(
            work_len, c_end + _TRAILING_CARD_SECRET_WINDOW_CHARS, next_card_start
        )
        window_str: str = "".join(scan_buf[c_end:win_end])
        for t_match in _TRAILING_CARD_SECRET_RE.finditer(window_str):
            t_s: int = c_end + t_match.start()
            t_e: int = c_end + t_match.end()
            work_replacements.append((t_s, t_e, "[REDACTED]"))
            _blank_out(scan_buf, t_s, t_e)

    # SSN before labeled secrets so "ssn 123-45-6789" stays [REDACTED-SSN]
    for ssn_match in _SSN_RE.finditer("".join(scan_buf)):
        w_s, w_e = ssn_match.start(), ssn_match.end()
        work_replacements.append((w_s, w_e, "[REDACTED-SSN]"))
        _blank_out(scan_buf, w_s, w_e)

    for sec_match in _LABELED_SECRET_RE.finditer("".join(scan_buf)):
        sec_start: int = sec_match.start("secret")
        sec_end: int = sec_match.end("secret")
        secret_text: str = work_text[sec_start:sec_end]
        groups: list[re.Match[str]] = list(_DIGIT_GROUP_RE.finditer(secret_text))
        total_digits: int = sum(len(g.group(0)) for g in groups)
        if total_digits > 6:
            acc: int = 0
            trimmed_end: int | None = None
            for g in groups:
                if acc + len(g.group(0)) > 6:
                    break
                acc += len(g.group(0))
                trimmed_end = g.end()
            if acc < 3 or trimmed_end is None:
                continue
            sec_end = sec_start + trimmed_end
        work_replacements.append((sec_start, sec_end, "[REDACTED]"))
        _blank_out(scan_buf, sec_start, sec_end)

    for long_match in _LONG_DIGITS_RE.finditer("".join(scan_buf)):
        w_s, w_e = long_match.start(), long_match.end()
        work_replacements.append((w_s, w_e, "[REDACTED-DIGITS]"))
        _blank_out(scan_buf, w_s, w_e)

    if not work_replacements:
        return normalized

    orig_replacements: list[tuple[int, int, str]] = [
        (orig_starts[w_s], orig_ends[w_e - 1], token)
        for w_s, w_e, token in work_replacements
    ]
    masked: str = _apply_replacements(normalized, orig_replacements)
    return _WHITESPACE_RE.sub(" ", masked).strip()


def sanitize_transcript_text(text: str) -> str:
    """Mask sensitive numeric patterns and bound a single Act 1 transcript turn."""
    return _mask_sensitive_text(text, max_normalized_chars=4 * MAX_ACT1_TURN_CHARS)[
        :MAX_ACT1_TURN_CHARS
    ].strip()


def sanitize_escalation_reason(raw_reason: str) -> str:
    """Clean control characters, mask sensitive digits, and bound escalation reason."""
    return _mask_sensitive_text(
        raw_reason, max_normalized_chars=4 * MAX_ESCALATION_REASON_LENGTH
    )[:MAX_ESCALATION_REASON_LENGTH].strip()


def _extract_cross_turn_card_spans(
    text: str,
) -> list[tuple[int, int, str]]:
    """Extract non-money digit-group spans with offsets mapped back to text."""
    work_text, orig_starts, orig_ends = _convert_spoken_digits_with_map(text)
    card_buf: list[str] = list(work_text)
    for money_match in _MONEY_TOKEN_RE.finditer(work_text):
        _blank_out(card_buf, money_match.start(), money_match.end())
    spans: list[tuple[int, int, str]] = []
    for match in _CARD_CANDIDATE_RE.finditer("".join(card_buf)):
        digits: str = "".join(_CARD_SEP_SPLIT_RE.split(match.group(0))[0::2])
        if digits:
            spans.append(
                (orig_starts[match.start()], orig_ends[match.end() - 1], digits)
            )
    return spans


def _mask_cross_turn_user_cards(turns: list[dict[str, str]]) -> list[dict[str, str]]:
    """Mask card numbers split across up to 3 consecutive user turns (skipping non-user and digit-free user turns)."""
    user_turn_indices: list[int] = [
        idx for idx, turn in enumerate(turns) if turn["author"] == "user"
    ]
    flat: list[tuple[int, int, int, int, str]] = []
    for u_idx, t_idx in enumerate(user_turn_indices):
        for start, end, digits in _extract_cross_turn_card_spans(turns[t_idx]["text"]):
            flat.append((u_idx, t_idx, start, end, digits))

    replacements_by_turn: dict[int, list[tuple[int, int, str]]] = {}
    flat_idx: int = 0
    while flat_idx < len(flat):
        acc: str = ""
        first_u_idx: int = flat[flat_idx][0]
        best_end: int | None = None
        for end_idx in range(flat_idx, len(flat)):
            cur_u_idx: int = flat[end_idx][0]
            if cur_u_idx - first_u_idx + 1 > _MAX_CROSS_TURN_USER_TURNS:
                break
            acc += flat[end_idx][4]
            if len(acc) > 19:
                break
            if (
                cur_u_idx > first_u_idx
                and 13 <= len(acc) <= 19
                and _passes_luhn(acc)
            ):
                best_end = end_idx + 1
                break
        if best_end is not None:
            for k in range(flat_idx, best_end):
                _, t_k, s_k, e_k, _ = flat[k]
                replacements_by_turn.setdefault(t_k, []).append(
                    (s_k, e_k, "[REDACTED-CARD]")
                )
            flat_idx = best_end
        else:
            flat_idx += 1

    if not replacements_by_turn:
        return turns

    updated: list[dict[str, str]] = list(turns)
    for t_idx, reps in replacements_by_turn.items():
        masked_text: str = _apply_replacements(updated[t_idx]["text"], reps)
        masked_text = _mask_trailing_card_secrets_in_text(masked_text)
        updated[t_idx] = {
            "author": updated[t_idx]["author"],
            "text": _WHITESPACE_RE.sub(" ", masked_text)
            .strip()[:MAX_ACT1_TURN_CHARS]
            .strip(),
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
