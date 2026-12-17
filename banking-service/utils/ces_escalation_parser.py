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

from livekit import api as lk_api

from models.ces_escalation import CesEndSessionSignal, GecxHandoffRoomGrant

_NON_ROOM_CHAR_RE: re.Pattern[str] = re.compile(r"[^a-zA-Z0-9_-]")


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
    reason: str = str(
        metadata.get("reason") or end_session.get("reason") or ""
    )
    return CesEndSessionSignal(
        has_end_session=True,
        session_escalated=session_escalated,
        reason=reason,
    )


def build_gecx_handoff_room_name(session_id: str) -> str:
    """Build a sanitized LiveKit handoff room name from a CES session ID."""
    trimmed: str = session_id.strip()
    if not trimmed:
        raise ValueError("session_id must not be empty")
    cleaned: str = _NON_ROOM_CHAR_RE.sub("-", trimmed)
    return f"gecx-handoff-{cleaned[:40]}"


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
        "reason": signal.reason.strip() or "escalate_to_human",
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
