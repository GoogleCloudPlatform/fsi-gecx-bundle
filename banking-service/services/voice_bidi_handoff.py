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

"""Database handoff provisioning helpers for CES voice-to-human escalation."""

from __future__ import annotations

import asyncio

from sqlalchemy.orm import Session

from models.ces_escalation import CesEndSessionSignal, GecxHandoffRoomGrant
from services.support import SupportService
from utils.ces_escalation_parser import (
    build_voice_terminal_event,
    mint_gecx_handoff_token,
)
from utils.database import SessionLocal

__all__ = [
    "build_handoff_failure_events",
    "empty_end_session_signal",
    "mint_gecx_handoff_token",
    "provision_gecx_handoff",
    "resolve_terminal_voice_event",
]


def empty_end_session_signal() -> CesEndSessionSignal:
    """Return a default non-terminal CES end-session signal."""
    return CesEndSessionSignal(
        has_end_session=False,
        session_escalated=False,
        reason="",
    )


def build_handoff_failure_events() -> list[dict[str, str]]:
    """Return the deterministic client-safe error and close frames on handoff failure."""
    return [
        {
            "type": "ERROR",
            "message": "Unable to transfer to a human specialist right now. Please try again.",
        },
        {"type": "SESSION_END", "reason": "HANDOFF_PROVISIONING_FAILED"},
    ]


def provision_gecx_handoff(
    customer_id: str,
    session_id: str,
    reason: str,
    transcript: list[dict[str, str]],
) -> GecxHandoffRoomGrant:
    """Open a short-lived DB session to create a GECX escalation handoff room."""
    db: Session = SessionLocal()
    try:
        return SupportService(db).create_gecx_handoff(
            customer_id,
            session_id,
            reason,
            transcript,
        )
    finally:
        db.close()


async def resolve_terminal_voice_event(
    signal: CesEndSessionSignal,
    customer_id: str,
    session_id: str,
    app_id: str,
    transcript: list[dict[str, str]],
) -> dict[str, str]:
    """Provision a LiveKit handoff grant if escalated and build the terminal event."""
    handoff: GecxHandoffRoomGrant | None = None
    if signal.session_escalated:
        handoff = await asyncio.to_thread(
            provision_gecx_handoff,
            customer_id,
            session_id,
            signal.reason,
            transcript,
        )
    return build_voice_terminal_event(signal, session_id, app_id, handoff)
