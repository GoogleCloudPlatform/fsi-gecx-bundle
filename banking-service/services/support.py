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

import os
import logging
import uuid
from typing import List, Dict, Any
from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from livekit import api as lk_api

from models.authentication import ValidatedToken
from models.ces_escalation import GecxHandoffRoomGrant
from models.identity import User
from models.support import Escalation
from repositories.accounts import AccountsRepository
from repositories.support import SupportRepository
from services.action_proposals import ActionProposalService
from services.proposal_lifecycle import ProposalScopeError
from utils.ces_escalation_parser import (
    DEFAULT_ESCALATION_REASON,
    build_gecx_handoff_room_name,
    mint_gecx_handoff_token,
    sanitize_act1_transcript,
    sanitize_escalation_reason,
)
from utils.log_safety import stable_log_reference

logger = logging.getLogger(__name__)

LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "devkey")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "secret")
CLOSEOUT_FAILED_HANDOFF = {"disposition": "CLOSEOUT_FAILED"}


class HandoffRoomConflictError(RuntimeError):
    """A PENDING escalation for this handoff room belongs to another customer."""


class SupportService:
    """Service layer encapsulating human support escalations and LiveKit voice takeover."""

    def __init__(self, db: Session):
        self.db = db
        self.repo = SupportRepository(db)

    def list_pending_escalations(self) -> List[Dict[str, Any]]:
        logger.info("Retrieving pending escalations queue...")
        escalations = self.repo.list_pending()
        return [
            {
                "id": esc.id,
                "room_name": esc.room_name,
                "customer_id": esc.customer_id,
                "reason": esc.reason,
                "status": esc.status,
                "transcript": esc.transcript,
                "proposal": esc.proposal_handoff,
                "created_at": esc.created_at.isoformat() if esc.created_at else None
            } for esc in escalations
        ]

    def get_human_agent_token(self, room_name: str, user_data: ValidatedToken) -> Dict[str, Any]:
        agent_email = None
        if user_data and user_data.email:
            agent_email = user_data.email
        elif os.getenv("ALLOW_DEV_AUTH_BYPASS") == "true" or os.getenv("ENV") == "development":
            agent_email = "agent@novahorizon.com"

        if not agent_email:
            logger.error("Security Alert: Unauthorized access attempt without valid email context.")
            raise HTTPException(status_code=401, detail="Unauthorized: Identity email context missing.")

        logger.info(
            "Generating LiveKit human token agent_ref=%s room_ref=%s",
            stable_log_reference(agent_email, "agent"),
            stable_log_reference(room_name, "room"),
        )

        escalation = self.repo.get_pending_by_room(room_name)
        if not escalation:
            logger.warning(
                "No pending escalation found room_ref=%s",
                stable_log_reference(room_name, "room"),
            )
            raise HTTPException(status_code=404, detail="No active or pending escalation found for this room.")

        try:
            escalation.status = "ACCEPTED"
            escalation.assigned_to = agent_email
            self.repo.save(escalation)
            self.db.commit()

            token = lk_api.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET)
            token.with_identity(f"agent-human-{agent_email}")
            token.with_grants(lk_api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True
            ))

            return {
                "token": token.to_jwt(),
                "room_name": room_name,
                "escalation_id": escalation.id
            }
        except Exception as exc:
            logger.error(
                "Failed to generate LiveKit token for agent error_type=%s",
                type(exc).__name__,
            )
            self.db.rollback()
            raise HTTPException(status_code=500, detail="LiveKit token creation error.")

    def complete_escalation(self, escalation_id: str) -> Dict[str, Any]:
        logger.info(
            "Completing escalation session escalation_ref=%s",
            stable_log_reference(escalation_id, "escalation"),
        )
        escalation = self.repo.get_by_id(escalation_id)
        if not escalation:
            raise HTTPException(status_code=404, detail="Escalation not found.")

        try:
            escalation.status = "COMPLETED"
            self.repo.save(escalation)
            self.db.commit()
            logger.info(
                "Escalation marked as COMPLETED escalation_ref=%s",
                stable_log_reference(escalation_id, "escalation"),
            )
            return {"status": "SUCCESS", "escalation_id": escalation_id}
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Failed to complete escalation error_type=%s", type(exc).__name__
            )
            raise HTTPException(status_code=500, detail="Database write error.")

    def escalate_session(self, payload: Any) -> Dict[str, Any]:
        logger.info(
            "Escalation request room_ref=%s customer_ref=%s escalation_ref=%s "
            "transcript_entries=%s reason_present=%s",
            stable_log_reference(getattr(payload, "room_name", None), "room"),
            stable_log_reference(getattr(payload, "customer_id", None), "customer"),
            stable_log_reference(
                getattr(payload, "escalation_id", None), "escalation"
            ),
            len(getattr(payload, "transcript", None) or []),
            bool(getattr(payload, "reason", None)),
        )
        try:
            if payload.escalation_id is not None:
                existing = self.repo.get_by_id(payload.escalation_id)
                if existing:
                    existing.transcript = payload.transcript
                    self._retry_close_out(existing, payload.support_session_id)
                    self.repo.save(existing)
                    self.db.commit()
                    logger.info(
                        "Updated transcript on existing escalation escalation_ref=%s",
                        stable_log_reference(payload.escalation_id, "escalation"),
                    )
                    return {"status": "SUCCESS", "escalation_id": existing.id}
                else:
                    raise HTTPException(status_code=404, detail="Escalation ID not found to update.")
            else:
                escalation = self._persist_escalation(
                    room_name=payload.room_name,
                    customer_id=payload.customer_id,
                    support_session_id=payload.support_session_id,
                    reason=payload.reason,
                    transcript=payload.transcript,
                )
                logger.info(
                    "Support escalation ready escalation_ref=%s",
                    stable_log_reference(escalation.id, "escalation"),
                )
                return {"status": "SUCCESS", "escalation_id": escalation.id}
        except HandoffRoomConflictError:
            self.db.rollback()
            raise HTTPException(
                status_code=409,
                detail="A pending escalation for this room belongs to another customer.",
            )
        except Exception as exc:
            if isinstance(exc, HTTPException):
                raise exc
            self.db.rollback()
            logger.error(
                "Failed to handle escalation request error_type=%s",
                type(exc).__name__,
            )
            raise HTTPException(status_code=500, detail="Escalation request failed.")

    def abandon_customer_escalation(
        self, escalation_id: str, customer_uid: str | None
    ) -> Dict[str, Any]:
        """Abandon an escalation on behalf of the customer who owns it.

        Escalations owned by someone else are reported exactly like missing
        ones so the response does not reveal which escalation IDs exist.
        """
        escalation = self.repo.get_by_id(escalation_id)
        if not escalation or not self._is_owned_by(escalation, customer_uid):
            raise HTTPException(status_code=404, detail="Escalation not found.")
        return self._mark_abandoned(escalation, escalation_id)

    def _is_owned_by(self, escalation: Escalation, customer_uid: str | None) -> bool:
        # Escalations store either the auth-provider UID (voice agent path) or
        # the internal user UUID (server-side handoff path).
        if not customer_uid:
            return False
        if escalation.customer_id == customer_uid:
            return True
        user = AccountsRepository(self.db).get_user_by_auth_provider_uid(customer_uid)
        return user is not None and escalation.customer_id == str(user.id)

    def abandon_escalation(self, escalation_id: str) -> Dict[str, Any]:
        logger.info(
            "Abandoning escalation escalation_ref=%s",
            stable_log_reference(escalation_id, "escalation"),
        )
        escalation = self.repo.get_by_id(escalation_id)
        if not escalation:
            raise HTTPException(status_code=404, detail="Escalation not found.")
        return self._mark_abandoned(escalation, escalation_id)

    def _mark_abandoned(
        self, escalation: Escalation, escalation_id: str
    ) -> Dict[str, Any]:
        try:
            escalation.status = "ABANDONED"
            self.repo.save(escalation)
            self.db.commit()
            logger.info(
                "Escalation marked as ABANDONED escalation_ref=%s",
                stable_log_reference(escalation_id, "escalation"),
            )
            return {"status": "SUCCESS", "escalation_id": escalation_id}
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Failed to abandon escalation error_type=%s", type(exc).__name__
            )
            raise HTTPException(status_code=500, detail="Database write error.")

    def _customer_key(self, identity: str | None):
        """Resolve a stored or requested customer identity to ``User.id``.

        Escalations hold either the auth-provider UID or the internal user
        UUID; both forms of the same customer resolve to the same key.
        """
        value = str(identity or "").strip()
        if not value:
            return None
        filters = [User.auth_provider_uid == value]
        try:
            filters.append(User.id == uuid.UUID(value))
        except ValueError:
            pass
        user = self.db.query(User.id).filter(or_(*filters)).first()
        return user.id if user is not None else None

    def _same_customer(self, stored: str, requested: str) -> bool:
        if stored == requested:
            return True
        key = self._customer_key(stored)
        return key is not None and key == self._customer_key(requested)

    def _reusable_pending(
        self, room_name: str, customer_id: str, support_session_id: str | None
    ) -> Escalation | None:
        """Return the room's PENDING escalation when it belongs to this request.

        A row is reused only for the same customer and support session. A row
        left PENDING by an earlier session of the same customer is abandoned so
        the new session gets its own escalation and proposal close-out. A row
        owned by another customer is refused.
        """
        existing: Escalation | None = self.repo.get_pending_by_room(room_name)
        if existing is None:
            return None
        if not self._same_customer(existing.customer_id, customer_id):
            logger.error(
                "Handoff room already pending for another customer room_ref=%s "
                "customer_ref=%s escalation_ref=%s",
                stable_log_reference(room_name, "room"),
                stable_log_reference(customer_id, "customer"),
                stable_log_reference(existing.id, "escalation"),
            )
            raise HandoffRoomConflictError("Handoff room belongs to another customer.")
        if existing.support_session_id == support_session_id:
            return existing
        logger.info(
            "Superseding stale pending escalation escalation_ref=%s room_ref=%s",
            stable_log_reference(existing.id, "escalation"),
            stable_log_reference(room_name, "room"),
        )
        existing.status = "ABANDONED"
        self.repo.save(existing)
        return None

    def _persist_escalation(
        self,
        *,
        room_name: str,
        customer_id: str,
        support_session_id: str | None,
        reason: str | None,
        transcript: Any,
    ) -> Escalation:
        """Reuse or create the PENDING escalation, closing out its proposal.

        Superseding a stale row, the proposal close-out and the insert commit
        together. A lost race on the pending-room index is retried once under
        the same rule.
        """
        for attempt in range(2):
            existing = self._reusable_pending(room_name, customer_id, support_session_id)
            if existing is not None:
                return existing
            proposal_id, proposal_handoff = self._close_out_proposal(
                customer_id, support_session_id
            )
            escalation = Escalation(
                room_name=room_name,
                customer_id=customer_id,
                reason=reason,
                status="PENDING",
                transcript=transcript,
                support_session_id=support_session_id,
                proposal_id=proposal_id,
                proposal_handoff=proposal_handoff,
            )
            try:
                self.repo.save(escalation)
                self.db.commit()
                return escalation
            except IntegrityError:
                self.db.rollback()
                if attempt:
                    raise
        raise AssertionError("unreachable")

    def _retry_close_out(
        self, escalation: Escalation, support_session_id: str | None
    ) -> None:
        """Re-run close-out for an escalation whose earlier attempt did not settle."""
        if not support_session_id or escalation.support_session_id != support_session_id:
            return
        stored = escalation.proposal_handoff or {}
        if escalation.proposal_handoff is not None and stored.get("disposition") != (
            CLOSEOUT_FAILED_HANDOFF["disposition"]
        ):
            return
        proposal_id, proposal_handoff = self._close_out_proposal(
            escalation.customer_id, support_session_id
        )
        if (proposal_handoff or {}).get("disposition") == stored.get("disposition"):
            return
        escalation.proposal_id = proposal_id
        escalation.proposal_handoff = proposal_handoff

    def _close_out_proposal(
        self, customer_identity: str, support_session_id: str | None
    ) -> tuple[Any, dict[str, Any] | None]:
        """Disposition the session's proposal inside the escalation transaction.

        Runs in a SAVEPOINT so a close-out failure never blocks reaching a
        human: its partial changes roll back, the escalation records
        CLOSEOUT_FAILED and the proposal falls back to its expiry.
        """
        if not support_session_id:
            return None, None
        try:
            with self.db.begin_nested():
                proposals = ActionProposalService(self.db)
                try:
                    customer_id = proposals._resolve_customer_id(customer_identity)
                except ProposalScopeError:
                    # Not a banking customer, so no proposal can exist.
                    return None, None
                handoff = proposals.close_out_for_escalation(
                    customer_id=customer_id,
                    support_session_id=support_session_id,
                )
        except Exception as exc:
            logger.error(
                "Proposal close-out failed during escalation error_type=%s "
                "support_session_ref=%s",
                type(exc).__name__,
                stable_log_reference(support_session_id, "support-session"),
            )
            return None, dict(CLOSEOUT_FAILED_HANDOFF)
        if handoff is None:
            return None, None
        return uuid.UUID(handoff["proposal_id"]), handoff

    def create_gecx_handoff(
        self,
        customer_id: str,
        session_id: str,
        support_session_id: str,
        reason: str,
        transcript: list[dict[str, str]],
    ) -> GecxHandoffRoomGrant:
        """Mint a LiveKit token, then idempotently persist a PENDING escalation.

        The escalation and the disposition of the support session's proposal
        commit together. A retry for the same room, customer and support session
        returns the existing escalation; a stale row from an earlier session is
        abandoned and replaced; a room pending for another customer is refused.
        """
        room_name: str = build_gecx_handoff_room_name(session_id)
        livekit_token: str = mint_gecx_handoff_token(
            customer_id, room_name, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, 15
        )

        def grant(escalation: Escalation) -> GecxHandoffRoomGrant:
            return GecxHandoffRoomGrant(
                escalation_id=str(escalation.id),
                room_name=room_name,
                livekit_token=livekit_token,
            )

        cleaned_reason: str = sanitize_escalation_reason(reason) or DEFAULT_ESCALATION_REASON
        cleaned_transcript: list[dict[str, str]] = sanitize_act1_transcript(transcript)
        try:
            escalation = self._persist_escalation(
                room_name=room_name,
                customer_id=customer_id,
                support_session_id=support_session_id,
                reason=cleaned_reason,
                transcript=cleaned_transcript,
            )
        except HandoffRoomConflictError:
            self.db.rollback()
            raise
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Failed to persist GECX handoff escalation error_type=%s",
                type(exc).__name__,
            )
            raise
        return grant(escalation)
