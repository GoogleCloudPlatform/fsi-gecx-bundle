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
from collections.abc import Callable

from sqlalchemy.orm import Session

from models.ces_escalation import CesEndSessionSignal, GecxHandoffRoomGrant
from services.support import SupportService
from utils.ces_escalation_parser import (
    build_voice_terminal_event,
    mint_gecx_handoff_token,
)
from utils.database import SessionLocal

# (customer_id, runtime_session_id, support_session_id, reason, transcript)
ProvisionerFn = Callable[
    [str, str, str, str, list[dict[str, str]]], GecxHandoffRoomGrant
]

__all__ = [
    "ProvisionerFn",
    "build_handoff_failure_events",
    "emit_terminal_voice_event",
    "empty_end_session_signal",
    "mint_gecx_handoff_token",
    "provision_gecx_handoff",
    "resolve_terminal_voice_event",
    "resolve_terminal_voice_event_with_provisioner",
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
    support_session_id: str,
    reason: str,
    transcript: list[dict[str, str]],
) -> GecxHandoffRoomGrant:
    """Open a short-lived DB session to create a GECX escalation handoff room."""
    db: Session = SessionLocal()
    try:
        return SupportService(db).create_gecx_handoff(
            customer_id,
            session_id,
            support_session_id,
            reason,
            transcript,
        )
    finally:
        db.close()


async def resolve_terminal_voice_event_with_provisioner(
    signal: CesEndSessionSignal,
    customer_id: str,
    session_id: str,
    support_session_id: str,
    app_id: str,
    transcript: list[dict[str, str]],
    provisioner: ProvisionerFn,
) -> dict[str, str]:
    """Provision a LiveKit handoff grant via provisioner if escalated and build terminal event."""
    handoff: GecxHandoffRoomGrant | None = None
    if signal.session_escalated:
        handoff = await asyncio.to_thread(
            provisioner,
            customer_id,
            session_id,
            support_session_id,
            signal.reason,
            transcript,
        )
    return build_voice_terminal_event(signal, session_id, app_id, handoff)


async def resolve_terminal_voice_event(
    signal: CesEndSessionSignal,
    customer_id: str,
    session_id: str,
    support_session_id: str,
    app_id: str,
    transcript: list[dict[str, str]],
) -> dict[str, str]:
    """Provision a LiveKit handoff grant if escalated and build the terminal event."""
    return await resolve_terminal_voice_event_with_provisioner(
        signal,
        customer_id,
        session_id,
        support_session_id,
        app_id,
        transcript,
        provision_gecx_handoff,
    )


async def emit_terminal_voice_event(
    queue: asyncio.Queue[dict[str, str]],
    signal: CesEndSessionSignal,
    customer_id: str,
    session_id: str,
    support_session_id: str,
    app_id: str,
    transcript: list[dict[str, str]],
    provisioner: ProvisionerFn,
) -> None:
    """Resolve and enqueue the terminal voice event, emitting failure frames before re-raising."""
    try:
        event: dict[str, str] = await resolve_terminal_voice_event_with_provisioner(
            signal,
            customer_id,
            session_id,
            support_session_id,
            app_id,
            transcript,
            provisioner,
        )
    except Exception:
        for failure_event in build_handoff_failure_events():
            await queue.put(failure_event)
        raise
    await queue.put(event)
