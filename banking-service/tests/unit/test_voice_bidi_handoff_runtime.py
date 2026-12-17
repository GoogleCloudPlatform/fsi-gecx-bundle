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

"""Zero-mock runtime tests for create_gecx_handoff and terminal voice event emission."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from models.action_proposal import ActionProposal
from models.audit import AuditOutbox
from models.ces_escalation import CesEndSessionSignal, GecxHandoffRoomGrant
from models.identity import User
from models.playbook import Playbook, PlaybookChangeRequest, PlaybookRevision
from models.support import Escalation
from services.support import SupportService
from services.voice_bidi_handoff import (
    emit_terminal_voice_event,
    resolve_terminal_voice_event_with_provisioner,
)
from utils.database import create_db_engine


def _new_sqlite_session(tmp_path: Path, filename: str) -> Session:
    engine = create_db_engine(f"sqlite:///{tmp_path / filename}")
    # Everything proposal close-out reads, so the handoff runs its real path.
    for model in (
        Playbook, PlaybookRevision, PlaybookChangeRequest, User, ActionProposal,
        AuditOutbox, Escalation,
    ):
        model.__table__.create(bind=engine, checkfirst=True)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return factory()


def _decode_jwt_claims(token: str) -> dict[str, object]:
    parts: list[str] = token.split(".")
    assert len(parts) == 3
    padded: str = parts[1] + "=" * (-len(parts[1]) % 4)
    decoded: object = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    assert isinstance(decoded, dict)
    return decoded


# Covers: PR333-SF4-CreateGecxHandoffPersistAndIdempotency
def test_create_gecx_handoff_persists_sanitized_pending_row_and_is_idempotent(
    tmp_path: Path,
) -> None:
    db: Session = _new_sqlite_session(tmp_path, "handoff_ok.db")
    try:
        db.add(User(auth_provider_uid="cust-101", email="cust-101@example.com"))
        db.commit()
        service = SupportService(db)
        grant_first: GecxHandoffRoomGrant = service.create_gecx_handoff(
            customer_id="cust-101",
            session_id="projects/p/locations/us/apps/a/sessions/s-001",
            support_session_id="ces-support-001",
            reason="Need specialist\n4111222233334444",
            transcript=[
                {"author": "user", "text": "My card 4111-2222-3333-4444 ending 3065"}
            ],
        )
        grant_second: GecxHandoffRoomGrant = service.create_gecx_handoff(
            customer_id="cust-101",
            session_id="projects/p/locations/us/apps/a/sessions/s-001",
            support_session_id="ces-support-001",
            reason="Need specialist",
            transcript=[],
        )
        assert grant_first.escalation_id == grant_second.escalation_id
        assert grant_first.room_name == grant_second.room_name

        rows: list[Escalation] = db.query(Escalation).all()
        assert len(rows) == 1
        row: Escalation = rows[0]
        assert row.status == "PENDING"
        assert row.customer_id == "cust-101"
        assert "4111" not in row.reason
        assert "\n" not in row.reason
        assert isinstance(row.transcript, list) and len(row.transcript) == 1
        assert "4111" not in row.transcript[0]["text"]
        assert "3065" in row.transcript[0]["text"]
        # Close-out ran for a resolvable customer with no proposal in scope;
        # it neither failed nor attached a proposal.
        assert row.support_session_id == "ces-support-001"
        assert row.proposal_id is None
        assert row.proposal_handoff is None

        claims: dict[str, object] = _decode_jwt_claims(grant_first.livekit_token)
        assert claims["sub"] == "user-cust-101"
        video = claims["video"]
        assert isinstance(video, dict)
        assert video["room"] == grant_first.room_name
        assert video["roomJoin"] is True
        assert int(claims["exp"]) - int(claims["nbf"]) == 900
    finally:
        db.close()


# Covers: PR333-SF4-CreateGecxHandoffRollback
def test_create_gecx_handoff_rolls_back_cleanly_on_db_commit_error(
    tmp_path: Path,
) -> None:
    db: Session = _new_sqlite_session(tmp_path, "handoff_err.db")
    try:
        db.execute(text("DROP TABLE operations.support_escalations"))
        db.commit()
        service = SupportService(db)
        with pytest.raises(OperationalError):
            service.create_gecx_handoff(
                customer_id="cust-err",
                session_id="sess-err",
                support_session_id="ces-support-err",
                reason="escalate_to_human",
                transcript=[],
            )
        assert db.is_active is True
    finally:
        db.close()


# Covers: PR333-SF4-ResolveAndEmitTerminalVoiceEvent
@pytest.mark.asyncio
async def test_resolve_and_emit_terminal_voice_event_covers_normal_escalated_and_failure() -> (
    None
):
    calls: list[tuple[str, str, str]] = []

    def _ok_provisioner(
        customer_id: str,
        session_id: str,
        support_session_id: str,
        reason: str,
        transcript: list[dict[str, str]],
    ) -> GecxHandoffRoomGrant:
        calls.append((customer_id, session_id, support_session_id))
        return GecxHandoffRoomGrant(
            escalation_id="esc-99",
            room_name="gecx-handoff-uuid-99",
            livekit_token="jwt-99",
        )

    def _failing_provisioner(
        customer_id: str,
        session_id: str,
        support_session_id: str,
        reason: str,
        transcript: list[dict[str, str]],
    ) -> GecxHandoffRoomGrant:
        raise RuntimeError("db unavailable")

    normal_signal = CesEndSessionSignal(
        has_end_session=True, session_escalated=False, reason=""
    )
    normal_event: dict[str, str] = await resolve_terminal_voice_event_with_provisioner(
        normal_signal, "cust-1", "sess-1", "support-1", "app-1", [], _ok_provisioner
    )
    assert normal_event == {"type": "SESSION_END", "reason": "CES_END_SESSION"}
    assert calls == []

    esc_signal = CesEndSessionSignal(
        has_end_session=True, session_escalated=True, reason="escalate_to_human"
    )
    queue_ok: asyncio.Queue[dict[str, str]] = asyncio.Queue()
    await emit_terminal_voice_event(
        queue_ok, esc_signal, "cust-1", "sess-1", "support-1", "app-1", [], _ok_provisioner
    )
    assert calls == [("cust-1", "sess-1", "support-1")]
    queued_ok: dict[str, str] = queue_ok.get_nowait()
    assert queued_ok["type"] == "SESSION_ESCALATED"
    assert queued_ok["escalation_id"] == "esc-99"
    assert queued_ok["livekit_token"] == "jwt-99"

    queue_fail: asyncio.Queue[dict[str, str]] = asyncio.Queue()
    with pytest.raises(RuntimeError, match="db unavailable"):
        await emit_terminal_voice_event(
            queue_fail, esc_signal, "cust-1", "sess-2", "support-2", "app-1", [], _failing_provisioner
        )
    ev1: dict[str, str] = queue_fail.get_nowait()
    ev2: dict[str, str] = queue_fail.get_nowait()
    assert ev1["type"] == "ERROR"
    assert ev2 == {"type": "SESSION_END", "reason": "HANDOFF_PROVISIONING_FAILED"}
