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

"""Proposal close-out when a voice session is escalated to a human."""

import datetime
import json
import logging
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from models.action_proposal import ActionProposal
from models.audit import AuditOutbox
from models.identity import User
from models.playbook import Playbook, PlaybookChangeRequest, PlaybookRevision
from models.support import Escalation
from services.action_proposal_context import ProposalRuntimeContext
from services.action_proposals import (
    PROVISION_GOOGLE_WALLET,
    WALLET_PROVISIONING_CONTRACT_VERSION,
    ActionProposalService,
    ProposalTransitionError,
)
from services.proposal_lifecycle import ESCALATED_TO_HUMAN
from services.support import HandoffRoomConflictError, SupportService
from utils.ces_escalation_parser import build_gecx_handoff_room_name

SESSION = "ces-support-1"
RUNTIME_SESSION = "ces-runtime-1"
AUTH_UID = "closeout-customer"
CARD_TOKEN = "tok-closeout-secret"
HANDOFF_KEYS = {
    "proposal_id",
    "action_type",
    "definition_id",
    "definition_revision",
    "status_before",
    "status",
    "disposition",
    "reason_code",
    "customer_safe_summary",
    "banking_outcome",
    "audit_event_id",
}
TABLES = (
    Playbook,
    PlaybookRevision,
    PlaybookChangeRequest,
    User,
    ActionProposal,
    AuditOutbox,
    Escalation,
)


@pytest.fixture(name="db")
def fixture_db():
    engine = create_engine("sqlite:///:memory:")
    for model in TABLES:
        model.__table__.create(bind=engine, checkfirst=True)
    with Session(engine) as session:
        try:
            yield session
        finally:
            session.rollback()
    for model in reversed(TABLES):
        model.__table__.drop(bind=engine, checkfirst=True)
    engine.dispose()


@pytest.fixture(name="customer")
def fixture_customer(db):
    user = User(id=uuid.uuid4(), auth_provider_uid=AUTH_UID, email="closeout@example.com")
    db.add(user)
    db.commit()
    return user


def _proposal(db, customer, *, session=SESSION, suffix="1", expires_at=None):
    proposal = ActionProposalService(db)._create(
        contract_version=WALLET_PROVISIONING_CONTRACT_VERSION,
        action_type=PROVISION_GOOGLE_WALLET,
        customer_id=customer.id,
        account_id=uuid.uuid4(),
        support_session_id=session,
        runtime_name="CES_GEMINI_LIVE",
        runtime_session_id=RUNTIME_SESSION,
        originating_customer_turn_id=f"origin-{suffix}",
        reset_generation="0:1",
        confirmation_policy="EXPLICIT_VERBAL",
        action_payload={
            "account_id": "fixture-account",
            "card_id": "fixture-card",
            "card_token": CARD_TOKEN,
            "wallet_provider": "GOOGLE_WALLET",
        },
        customer_safe_summary=f"Add your virtual card to Google Wallet ({suffix}).",
        catalog_snapshot_id="catalog-v1",
        idempotency_key=f"closeout-{suffix}",
        expires_at=expires_at,
    )
    db.commit()
    return proposal


def _present(db, proposal):
    ActionProposalService(db).mark_presented(proposal.id, assistant_turn_id="assistant-2")
    db.commit()


def _confirm(db, proposal):
    _present(db, proposal)
    ActionProposalService(db).confirm(
        proposal.id,
        customer_turn_id="customer-3",
        protected_evidence={"source": "MODEL_TOOL_INTENT", "method": "EXPLICIT_VERBAL"},
    )
    db.commit()


def _claim(db, proposal):
    ActionProposalService(db).claim_commit(
        proposal.id,
        customer_id=proposal.customer_id,
        support_session_id=SESSION,
        runtime_name="CES_GEMINI_LIVE",
        runtime_session_id=RUNTIME_SESSION,
        reset_generation="0:1",
        expected_action_type=PROVISION_GOOGLE_WALLET,
    )
    db.commit()


def _handoff(db, customer, *, runtime_session=RUNTIME_SESSION, session=SESSION):
    return SupportService(db).create_gecx_handoff(
        str(customer.id), runtime_session, session, "escalate_to_human", []
    )


def _events(db, event_type):
    return db.query(AuditOutbox).filter_by(event_type=event_type).all()


@pytest.mark.parametrize("stage", ["PROPOSED", "PRESENTED", "CONFIRMED"])
def test_unresolved_proposal_is_invalidated_with_the_escalation(db, customer, stage):
    proposal = _proposal(db, customer)
    if stage == "PRESENTED":
        _present(db, proposal)
    if stage == "CONFIRMED":
        _confirm(db, proposal)

    grant = _handoff(db, customer)

    db.expire_all()
    escalation = db.get(Escalation, uuid.UUID(grant.escalation_id))
    stored = db.get(ActionProposal, proposal.id)
    assert stored.status == "INVALIDATED"
    assert stored.invalidation_reason == ESCALATED_TO_HUMAN
    assert escalation.proposal_id == proposal.id
    handoff = escalation.proposal_handoff
    assert set(handoff) == HANDOFF_KEYS
    assert handoff["status_before"] == stage
    assert handoff["status"] == "INVALIDATED"
    assert handoff["disposition"] == "INVALIDATED"
    assert handoff["reason_code"] == ESCALATED_TO_HUMAN
    assert handoff["customer_safe_summary"] == stored.customer_safe_summary
    assert CARD_TOKEN not in json.dumps(handoff)

    [event] = _events(db, "ACTION_PROPOSAL_INVALIDATED")
    assert event.event_id == handoff["audit_event_id"]
    payload = json.loads(event.payload)
    assert payload["audit_contract"] == "proposal-audit.v2"
    assert payload["reason_code"] == ESCALATED_TO_HUMAN
    artifact_id = payload["evidence_artifact"]["id"]
    [snapshot] = [
        row
        for row in _events(db, "PROPOSAL_EVIDENCE_SNAPSHOT")
        if row.event_id == artifact_id
    ]
    snapshot_json = json.loads(json.loads(snapshot.payload)["snapshot_json"])
    assert snapshot_json["stage"] == "INVALIDATED"
    assert snapshot_json["reason_code"] == ESCALATED_TO_HUMAN


def test_commit_after_escalation_gets_the_standard_refusal(db, customer):
    proposal = _proposal(db, customer)
    _present(db, proposal)
    _handoff(db, customer)

    with pytest.raises(ProposalTransitionError) as refused:
        ActionProposalService(db).commit_action_for_identity(
            proposal.id,
            customer_identity=AUTH_UID,
            runtime_context=ProposalRuntimeContext(
                support_session_id=SESSION,
                runtime_name="CES_GEMINI_LIVE",
                runtime_session_id=RUNTIME_SESSION,
                customer_turn_id="customer-3",
                reset_generation="0:1",
                presentation_turn_id="assistant-2",
                confirmation_turn_id="customer-3",
                confirmation_method="EXPLICIT_VERBAL",
                confirmation_source="MODEL_TOOL_INTENT",
            ),
        )

    assert refused.value.code == "PROPOSAL_STATE_INVALID"
    db.expire_all()
    assert db.get(ActionProposal, proposal.id).status == "INVALIDATED"
    assert len(_events(db, "ACTION_PROPOSAL_INVALIDATED")) == 1


def test_committing_proposal_is_reported_but_never_touched(db, customer):
    proposal = _proposal(db, customer)
    _confirm(db, proposal)
    _claim(db, proposal)

    grant = _handoff(db, customer)

    db.expire_all()
    handoff = db.get(Escalation, uuid.UUID(grant.escalation_id)).proposal_handoff
    assert db.get(ActionProposal, proposal.id).status == "COMMITTING"
    assert handoff["disposition"] == "UNCHANGED"
    assert handoff["status"] == "COMMITTING"
    assert handoff["audit_event_id"] is None
    assert _events(db, "ACTION_PROPOSAL_INVALIDATED") == []


def test_committed_proposal_is_reported_with_its_bounded_outcome(db, customer):
    proposal = _proposal(db, customer)
    _confirm(db, proposal)
    _claim(db, proposal)
    ActionProposalService(db).mark_committed(
        proposal.id,
        result_payload={
            "success": True,
            "wallet_provisioning_status": "QUEUED",
            "card_token": CARD_TOKEN,
        },
    )
    db.commit()

    grant = _handoff(db, customer)

    db.expire_all()
    escalation = db.get(Escalation, uuid.UUID(grant.escalation_id))
    assert db.get(ActionProposal, proposal.id).status == "COMMITTED"
    assert escalation.proposal_id == proposal.id
    assert escalation.proposal_handoff["disposition"] == "UNCHANGED"
    assert escalation.proposal_handoff["banking_outcome"] == "QUEUED"
    assert CARD_TOKEN not in json.dumps(escalation.proposal_handoff)


def test_close_out_never_crosses_customer_or_support_session(db, customer):
    other_customer = User(id=uuid.uuid4(), auth_provider_uid="other", email="o@example.com")
    db.add(other_customer)
    db.commit()
    other_session = _proposal(db, customer, session="ces-support-other", suffix="s")
    foreign = _proposal(db, other_customer, suffix="f")

    grant = _handoff(db, customer)

    db.expire_all()
    escalation = db.get(Escalation, uuid.UUID(grant.escalation_id))
    assert escalation.proposal_id is None
    assert escalation.proposal_handoff is None
    assert db.get(ActionProposal, other_session.id).status == "PROPOSED"
    assert db.get(ActionProposal, foreign.id).status == "PROPOSED"


def test_stale_proposal_is_expired_not_invalidated(db, customer):
    now = datetime.datetime.now(datetime.timezone.utc)
    proposal = _proposal(db, customer, expires_at=now + datetime.timedelta(seconds=30))
    proposal.expires_at = now - datetime.timedelta(seconds=1)
    db.commit()

    grant = _handoff(db, customer)

    db.expire_all()
    handoff = db.get(Escalation, uuid.UUID(grant.escalation_id)).proposal_handoff
    assert db.get(ActionProposal, proposal.id).status == "EXPIRED"
    assert handoff["status"] == "EXPIRED"
    assert handoff["disposition"] == "UNCHANGED"
    assert len(_events(db, "ACTION_PROPOSAL_EXPIRED")) == 1
    assert _events(db, "ACTION_PROPOSAL_INVALIDATED") == []


def test_handoff_retry_returns_the_same_escalation_without_another_transition(
    db, customer
):
    proposal = _proposal(db, customer)
    first = _handoff(db, customer)
    second = _handoff(db, customer)

    assert first.escalation_id == second.escalation_id
    assert db.query(Escalation).count() == 1
    assert len(_events(db, "ACTION_PROPOSAL_INVALIDATED")) == 1
    db.expire_all()
    assert db.get(ActionProposal, proposal.id).status == "INVALIDATED"


def test_pending_room_owned_by_another_customer_is_refused(db, customer):
    db.add(
        Escalation(
            room_name=build_gecx_handoff_room_name(RUNTIME_SESSION),
            customer_id="someone-else",
            status="PENDING",
        )
    )
    db.commit()
    proposal = _proposal(db, customer)

    with pytest.raises(HandoffRoomConflictError):
        _handoff(db, customer)

    assert db.query(Escalation).count() == 1
    db.expire_all()
    assert db.get(ActionProposal, proposal.id).status == "PROPOSED"


def test_pending_room_index_rejects_a_second_pending_row(db):
    db.add_all(
        [
            Escalation(room_name="room-1", customer_id="a", status="PENDING"),
            Escalation(room_name="room-1", customer_id="a", status="COMPLETED"),
        ]
    )
    db.commit()
    db.add(Escalation(room_name="room-1", customer_id="a", status="PENDING"))
    with pytest.raises(Exception, match="UNIQUE"):
        db.commit()


def test_close_out_failure_still_escalates_and_rolls_back_partial_transitions(
    db, customer, monkeypatch, caplog
):
    proposal = _proposal(db, customer)
    _present(db, proposal)
    real_invalidate = ActionProposalService.invalidate

    def invalidate_then_fail(self, proposal_id, **kwargs):
        real_invalidate(self, proposal_id, **kwargs)
        raise RuntimeError("audit sink rejected fact 4111-2222")

    monkeypatch.setattr(ActionProposalService, "invalidate", invalidate_then_fail)

    with caplog.at_level(logging.ERROR, logger="services.support"):
        grant = _handoff(db, customer)

    db.expire_all()
    escalation = db.get(Escalation, uuid.UUID(grant.escalation_id))
    assert escalation.status == "PENDING"
    assert escalation.proposal_id is None
    assert escalation.proposal_handoff == {"disposition": "CLOSEOUT_FAILED"}
    stored = db.get(ActionProposal, proposal.id)
    assert stored.status == "PRESENTED"
    assert stored.invalidation_reason is None
    assert _events(db, "ACTION_PROPOSAL_INVALIDATED") == []
    assert "error_type=RuntimeError" in caplog.text
    assert "4111" not in caplog.text


def test_adk_escalation_closes_out_by_auth_identity(db, customer):
    proposal = _proposal(db, customer)
    payload = SimpleNamespace(
        room_name="adk-room-1",
        customer_id=AUTH_UID,
        reason="Customer asked for a supervisor",
        transcript=[],
        escalation_id=None,
        support_session_id=SESSION,
    )

    result = SupportService(db).escalate_session(payload)
    replay = SupportService(db).escalate_session(payload)

    assert replay["escalation_id"] == result["escalation_id"]
    db.expire_all()
    escalation = db.get(Escalation, result["escalation_id"])
    assert escalation.proposal_id == proposal.id
    assert db.get(ActionProposal, proposal.id).invalidation_reason == ESCALATED_TO_HUMAN
    assert len(_events(db, "ACTION_PROPOSAL_INVALIDATED")) == 1


@pytest.mark.parametrize(
    ("identity", "support_session_id"),
    [("unknown-customer", SESSION), (AUTH_UID, None)],
    ids=["unresolvable_customer", "no_support_session"],
)
def test_adk_escalation_without_scope_leaves_proposals_alone(
    db, customer, identity, support_session_id
):
    proposal = _proposal(db, customer)
    payload = SimpleNamespace(
        room_name="adk-room-2",
        customer_id=identity,
        reason="handoff",
        transcript=[],
        escalation_id=None,
        support_session_id=support_session_id,
    )

    result = SupportService(db).escalate_session(payload)

    db.expire_all()
    assert db.get(Escalation, result["escalation_id"]).proposal_handoff is None
    assert db.get(ActionProposal, proposal.id).status == "PROPOSED"
