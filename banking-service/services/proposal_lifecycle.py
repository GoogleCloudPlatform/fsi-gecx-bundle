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

"""Action-neutral durable lifecycle engine for banking proposals."""

from __future__ import annotations

import datetime
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable

from sqlalchemy.exc import IntegrityError

from models.action_proposal import ActionProposal
from models.identity import User
from services.action_proposal_context import ProposalRuntimeContext, RuntimeContextError
from services.proposal_protocol import (
    ActionRegistry,
    RecoveryClass,
    RuntimeEvidenceValidator,
    ValidatedRuntimeEvidence,
)
from utils.audit import record_audit_event
from services.proposal_audit import (
    bounded_outcome_code,
    record_transition,
    transition_event_id,
)


DEFAULT_PROPOSAL_TTL_SECONDS = 180
ACTIVE_PROPOSAL_STATUSES = ("PROPOSED", "PRESENTED", "CONFIRMED", "COMMITTING")
TERMINAL_STATUSES = {"COMMITTED", "DECLINED", "INVALIDATED", "EXPIRED"}
ESCALATED_TO_HUMAN = "ESCALATED_TO_HUMAN"


class ProposalError(ValueError):
    """Base error for proposal contract violations."""

    default_code = "PROPOSAL_REJECTED"
    default_recovery_class = RecoveryClass.CORRECT_REQUEST
    default_customer_message = "The action proposal request was rejected."

    def __init__(
        self,
        operator_message: str,
        *,
        code: str | None = None,
        recovery_class: RecoveryClass | None = None,
        customer_message: str | None = None,
        proposal: ActionProposal | None = None,
    ):
        super().__init__(operator_message)
        self.code = code or self.default_code
        self.recovery_class = recovery_class or self.default_recovery_class
        self.customer_message = customer_message or self.default_customer_message
        self.proposal = proposal

    def safe_result(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "success": False,
            "error": self.code,
            "recovery_class": self.recovery_class.value,
            "message": self.customer_message,
        }
        if self.proposal is not None:
            result.update(
                {
                    "proposal_id": str(self.proposal.id),
                    "action_type": self.proposal.action_type,
                    "status": self.proposal.status,
                }
            )
        return result


class ProposalConflictError(ProposalError):
    """The same idempotency key was reused for a different proposal."""

    default_code = "PROPOSAL_CONFLICT"


class ProposalTransitionError(ProposalError):
    """A requested lifecycle transition is not legal."""

    default_code = "PROPOSAL_STATE_INVALID"


class ProposalScopeError(ProposalError):
    """A proposal does not belong to the supplied trusted execution scope."""

    default_code = "PROPOSAL_SCOPE_MISMATCH"
    default_recovery_class = RecoveryClass.REFRESH_SESSION
    default_customer_message = (
        "The action proposal is not available in this customer support session."
    )


class ActiveProposalExistsError(ProposalConflictError):
    """The support session already has an unresolved proposal."""

    default_code = "ACTIVE_PROPOSAL_EXISTS"
    default_recovery_class = RecoveryClass.RESOLVE_ACTIVE_PROPOSAL
    default_customer_message = (
        "Resolve the current action proposal before proposing another action."
    )


def _usd(money) -> str:
    amount = money["amount_minor"] if isinstance(money, dict) else money.amount_minor
    sign, amount = ("-", -amount) if amount < 0 else ("", amount)
    return f"{sign}${amount // 100:,}.{amount % 100:02d}"


def credit_refusal_message(refusal, *, outcome=None, requested=None, offer=None):
    """Customer-safe explanation built only from bounded ``RefusalFacts``.

    Never includes income, credit score or credit tier.
    """
    name = refusal.product_name
    current, maximum = _usd(refusal.current_limit), _usd(refusal.product_maximum)
    instant = refusal.max_instantly_approvable
    preapproved = (
        f" You're pre-approved for a limit of up to {_usd(instant)} without a credit check."
        if instant.amount_minor > refusal.current_limit.amount_minor
        else ""
    )
    unchanged = " No limit has changed."
    asked = f"{_usd(requested)} " if requested else ""
    code = refusal.reason_code
    if code == "ABOVE_PRODUCT_MAXIMUM":
        at_max = (
            " The card is already at its maximum limit."
            if refusal.current_limit == refusal.product_maximum
            else ""
        )
        return (
            f"A {asked}limit is above the maximum for your {name} card. The card's "
            f"current limit is {current} and its maximum credit limit is {maximum}."
            f"{at_max}{preapproved} A higher limit would need a different card; a "
            f"specialist can review upgrade options.{unchanged}"
        )
    if code == "COOLING_OFF_ACTIVE":
        when = refusal.retry_after.isoformat() if refusal.retry_after else "later"
        return (
            f"The limit on your {name} card was increased recently. You can request "
            f"another increase on or after {when}.{unchanged}"
        )
    if code == "INCOME_CONFIRMATION_REQUIRED":
        return (
            f"Before we can review a higher limit on your {name} card, we need to "
            f"confirm your current income. A specialist can help.{unchanged}"
        )
    if code == "CREDIT_PROFILE_INELIGIBLE":
        return (
            f"We can't approve a higher limit on your {name} card right now. A "
            f"specialist can review your account.{unchanged}"
        )
    if code == "INQUIRY_CONSENT_REQUIRED":
        return (
            f"A {asked}limit on your {name} card needs a credit check that requires "
            f"your consent. Prepare the request again to review the disclosure."
            f"{preapproved}{unchanged}"
        )
    if outcome == "COUNTEROFFER" and offer is not None:
        return (
            f"We can't approve a {asked}limit on your {name} card, but we can offer "
            f"a limit of {_usd(offer)}. If you'd like it, ask for the {_usd(offer)} "
            f"limit and confirm it.{unchanged}"
        )
    if code == "BUREAU_DECLINED":
        return (
            f"Based on the credit check, we can't approve a higher limit on your {name} "
            f"card right now. A notice with the reasons is in your secure inbox.{unchanged}"
        )
    if code in {"LIMIT_CEILING_EXCEEDED", "INCOME_CAP_EXCEEDED"}:
        return (
            f"Based on the income we have on file, we can't raise the limit on your "
            f"{name} card above {current}. You can update your income or ask a "
            f"specialist for a review.{unchanged}"
        )
    return (
        f"We can't approve a higher limit on your {name} card right now.{preapproved}"
        f"{unchanged}"
    )


class _RefusalDetails:
    """Optional structured refusal metadata shared by policy and precondition errors."""

    def _set_refusal(self, bank_decision, refusal_facts, inquiry_type, counteroffer,
                     retryable, adverse_action):
        from services.decisioning import Counteroffer, RefusalFacts

        bank_decision = bank_decision if isinstance(bank_decision, dict) else {}
        refusal = refusal_facts or bank_decision.get("refusal")
        counter = counteroffer or bank_decision.get("counteroffer")
        try:
            self.refusal_facts = (
                RefusalFacts.model_validate(refusal) if refusal is not None else None
            )
            self.counteroffer = (
                Counteroffer.model_validate(counter) if counter is not None else None
            )
        except ValueError:
            # Malformed metadata never reaches the customer; keep the safe default.
            self.refusal_facts = self.counteroffer = None
        self.inquiry_type = inquiry_type or bank_decision.get("inquiry_type")
        self.offered_limit = (
            bank_decision.get("approved_limit") if self.counteroffer is not None else None
        )
        self.retryable = bool(
            retryable if retryable is not None
            else (self.refusal_facts.retryable if self.refusal_facts else False)
        )
        self.adverse_action = adverse_action

    def _refusal_result(self, result):
        result["retryable"] = self.retryable
        if self.refusal_facts is not None:
            result["refusal_facts"] = self.refusal_facts.model_dump(mode="json")
        if self.inquiry_type is not None:
            result["inquiry_type"] = self.inquiry_type
        if self.counteroffer is not None:
            result["counteroffer"] = {
                **self.counteroffer.model_dump(mode="json"),
                "offered_limit": self.offered_limit,
            }
        return result


class ProposalPolicyError(_RefusalDetails, ProposalError):
    """Owned eligibility refusal with a bounded typed evidence contract.

    Optional structured metadata (``refusal_facts``, ``inquiry_type``,
    ``counteroffer``, ``retryable``) is derived from the bank decision when not
    given and is added to ``safe_result`` without changing existing keys.
    """

    def __init__(self, evidence, *, refusal_facts=None, inquiry_type=None,
                 counteroffer=None, retryable=None, adverse_action=None):
        outcome = (evidence.bank_decision or {}).get("outcome")
        messages = {
            "DECLINED": "The bank decision declined this demo increase; no limit has changed.",
            "NEEDS_INFORMATION": "The bank decision requires more information before approval; no increase has been approved or applied.",
            "REFER_FOR_REVIEW": "The bank decision cannot approve this increase automatically. No review has been submitted and no limit has changed.",
        }
        message = messages.get(outcome, "This requested credit-limit increase is not eligible under the demo policy.")
        self._set_refusal(evidence.bank_decision, refusal_facts, inquiry_type,
                          counteroffer, retryable, adverse_action)
        if self.refusal_facts is not None:
            message = credit_refusal_message(
                self.refusal_facts, outcome=outcome,
                requested=evidence.requested_limit, offer=self.offered_limit,
            )
        if evidence.decision_failure:
            message = "The bank approval could not be validated; no increase has been approved or applied."
        super().__init__(
            "Credit-limit demo policy refused the request.",
            code=evidence.reason_code,
            customer_message=message,
        )
        self.policy_evidence = evidence

    def safe_result(self) -> dict[str, Any]:
        return self._refusal_result(super().safe_result())


class ActionPreconditionError(_RefusalDetails, ProposalTransitionError):
    """The domain state bound to a proposal is no longer executable."""

    def __init__(self, message: str, *, reason: str, policy_evidence=None,
                 refusal_facts=None, inquiry_type=None, counteroffer=None,
                 retryable=None, adverse_action=None):
        bank_decision = (
            getattr(policy_evidence, "bank_decision", None) if refusal_facts or counteroffer
            or inquiry_type else None
        )
        self._set_refusal(bank_decision, refusal_facts, inquiry_type, counteroffer,
                          retryable, adverse_action)
        customer_message = (
            "The underlying account state changed. Review current information "
            "before creating a new proposal."
        )
        if self.refusal_facts is not None:
            customer_message = credit_refusal_message(
                self.refusal_facts,
                outcome=(bank_decision or {}).get("outcome"),
                requested=getattr(policy_evidence, "requested_limit", None),
                offer=self.offered_limit,
            )
        super().__init__(
            message,
            code="ACTION_PRECONDITION_CHANGED",
            recovery_class=RecoveryClass.CREATE_NEW_PROPOSAL,
            customer_message=customer_message,
        )
        self.reason = reason
        self.policy_evidence = policy_evidence

    def safe_result(self) -> dict[str, Any]:
        result = super().safe_result()
        if self.refusal_facts is not None:
            result["reason_code"] = self.reason
            self._refusal_result(result)
        return result


@dataclass(frozen=True)
class CommitClaim:
    proposal: ActionProposal
    should_execute: bool


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def as_utc(value: datetime.datetime) -> datetime.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def canonical_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], str]:
    if not isinstance(payload, dict):
        raise ProposalError("Action proposal payload must be an object.")
    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
    except (TypeError, ValueError) as exc:
        raise ProposalError(
            "Action proposal payload must be JSON serializable."
        ) from exc
    canonical = json.loads(encoded)
    return canonical, hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ProposalLifecycleEngine:
    """Own lifecycle, locking, idempotency, execution, and reconciliation."""

    def __init__(
        self,
        db,
        *,
        registry: ActionRegistry,
        evidence_validator: RuntimeEvidenceValidator | None = None,
        audit_recorder: Callable[..., None] = record_audit_event,
    ):
        self.db = db
        self.registry = registry
        self.evidence_validator = evidence_validator or RuntimeEvidenceValidator()
        self.audit_recorder = audit_recorder

    def create(self, **values) -> ActionProposal:
        required_strings = (
            "contract_version",
            "action_type",
            "support_session_id",
            "runtime_name",
            "runtime_session_id",
            "originating_customer_turn_id",
            "reset_generation",
            "confirmation_policy",
            "customer_safe_summary",
            "idempotency_key",
        )
        for field in required_strings:
            if not str(values.get(field) or "").strip():
                raise ProposalError(f"{field} is required.")

        if "definition_id" in values:
            specification = self.registry.resolve(
                values["definition_id"],
                values["definition_revision"],
                values["definition_digest"],
            )
        else:
            specification = self.registry.require(values["action_type"])
            values.update(
                definition_id=specification.definition_id,
                definition_revision=specification.definition_revision,
                definition_digest=specification.definition_digest,
            )
        if values["action_type"] != specification.action_type:
            raise ProposalError("Action type does not match definition.")
        if values["contract_version"] != specification.contract_version:
            raise ProposalError("Action contract version does not match registration.")
        if (
            values["confirmation_policy"]
            != specification.authorization_policy.durable_confirmation_policy
        ):
            raise ProposalError("Confirmation policy does not match registration.")
        try:
            specification.validate_payload(values["action_payload"])
        except ValueError as exc:
            raise ProposalError(str(exc)) from exc
        payload, fingerprint = canonical_payload(values.pop("action_payload"))
        existing = self._find_idempotent_proposal(values)
        if existing:
            return self._validate_idempotent_replay(
                existing,
                values=values,
                fingerprint=fingerprint,
            )

        now = utcnow()
        active = self._lock_and_find_active_proposal(
            customer_id=values["customer_id"],
            support_session_id=values["support_session_id"],
            now=now,
        )
        if active is not None:
            raise ActiveProposalExistsError(
                f"Active proposal {active.id} blocks replacement in this session.",
                proposal=active,
            )
        expires_at = values.pop("expires_at", None) or (
            now + datetime.timedelta(seconds=DEFAULT_PROPOSAL_TTL_SECONDS)
        )
        expires_at = as_utc(expires_at)
        if expires_at <= now:
            raise ProposalError("Proposal expiration must be in the future.")
        proposal = ActionProposal(
            **values,
            status="PROPOSED",
            action_payload=payload,
            payload_fingerprint=fingerprint,
            expires_at=expires_at,
        )
        try:
            with self.db.begin_nested():
                self.db.add(proposal)
                self.db.flush()
                self._record_transition(proposal, "PROPOSED")
        except IntegrityError:
            existing = self._find_idempotent_proposal(values)
            if existing is not None:
                return self._validate_idempotent_replay(
                    existing,
                    values=values,
                    fingerprint=fingerprint,
                )
            active = self._find_active_proposal(
                customer_id=values["customer_id"],
                support_session_id=values["support_session_id"],
            )
            if active is not None:
                raise ActiveProposalExistsError(
                    f"Concurrent active proposal {active.id} won this session scope.",
                    proposal=active,
                )
            raise
        return proposal

    # Temporary compatibility seam for callers characterized in packet one.
    def _create(self, **values) -> ActionProposal:
        return self.create(**values)

    def attest_decision(
        self,
        proposal: ActionProposal,
        *,
        runtime_context: ProposalRuntimeContext,
    ) -> ValidatedRuntimeEvidence:
        evidence = self.validate_decision_evidence(
            proposal,
            runtime_context=runtime_context,
        )
        if proposal.status == "PROPOSED":
            self.mark_presented(
                proposal.id,
                assistant_turn_id=evidence.presentation_turn_id,
            )
        if proposal.status == "PRESENTED":
            self.confirm(
                proposal.id,
                customer_turn_id=evidence.decision_turn_id,
                protected_evidence=evidence.protected_evidence,
            )
        return evidence

    def validate_decision_evidence(
        self,
        proposal: ActionProposal,
        *,
        runtime_context: ProposalRuntimeContext,
    ) -> ValidatedRuntimeEvidence:
        specification = self.registry.for_proposal(proposal)
        try:
            return self.evidence_validator.validate_decision(
                runtime_context,
                specification.authorization_policy,
                presentation_requirement=specification.presentation_requirement,
            )
        except RuntimeContextError as exc:
            raise ProposalTransitionError(
                str(exc),
                code="PRESENTATION_EVIDENCE_REQUIRED",
                recovery_class=RecoveryClass.REPRESENT_AND_RECONFIRM,
                customer_message=(
                    "Present the current proposal again and obtain a later explicit "
                    "customer decision."
                ),
                proposal=proposal,
            ) from exc

    def execute_registered_commit(
        self,
        proposal_id,
        *,
        customer_id,
        support_session_id: str,
        runtime_name: str,
        runtime_session_id: str,
        reset_generation: str,
        expected_action_type: str,
        now: datetime.datetime | None = None,
    ) -> dict[str, Any]:
        """Execute any registered action through one transaction pipeline."""
        proposal = self._get_locked(proposal_id)
        specification = self.registry.for_proposal(proposal)
        try:
            claim = self.claim_commit(
                proposal.id,
                customer_id=customer_id,
                support_session_id=support_session_id,
                runtime_name=runtime_name,
                runtime_session_id=runtime_session_id,
                reset_generation=reset_generation,
                expected_action_type=expected_action_type,
                now=now,
            )
        except (ProposalScopeError, ProposalTransitionError):
            if proposal.status in {"INVALIDATED", "EXPIRED"}:
                try:
                    self._record_disposition_event(proposal)
                    self.db.commit()
                except Exception:
                    self.db.rollback()
                    raise
            else:
                self.db.rollback()
            raise

        handler = specification.handler
        if not claim.should_execute:
            if proposal.status == "COMMITTED":
                return self.proposal_result(proposal, idempotent_replay=True)
            try:
                result = handler.reconcile(proposal)
                if result is not None:
                    specification.validate_result(result)
                    self.mark_committed(proposal.id, result_payload=result, now=now)
                    self._record_transition(proposal, "COMMIT_RECONCILED")
                    handler.record_reconciled(proposal, result)
                    self.db.commit()
                    return self.proposal_result(proposal, idempotent_replay=True)
            except Exception:
                self.db.rollback()
                raise
            return {
                "success": False,
                "error": "COMMIT_RESULT_PENDING",
                "recovery_class": RecoveryClass.RETRY_SAME_PROPOSAL.value,
                "proposal_id": str(proposal.id),
                "action_type": proposal.action_type,
                "status": "COMMITTING",
                "idempotent_replay": True,
                "message": handler.commit_pending_message(proposal),
            }

        try:
            handler.validate_current_preconditions(proposal)
        except ActionPreconditionError as exc:
            proposal.status = "INVALIDATED"
            proposal.invalidation_reason = exc.reason
            proposal.completed_at = as_utc(now or utcnow())
            try:
                self._record_disposition_event(proposal)
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            exc.proposal = proposal
            raise

        try:
            handler.record_commit_started(proposal)
            result = handler.execute(proposal)
            specification.validate_result(result)
            committed = self.mark_committed(
                proposal.id,
                result_payload=result,
                now=now,
            )
            handler.record_committed(committed, result)
            self.db.commit()
            return self.proposal_result(committed, idempotent_replay=False)
        except Exception:
            self.db.rollback()
            raise

    def mark_presented(
        self,
        proposal_id,
        *,
        assistant_turn_id: str,
        now: datetime.datetime | None = None,
    ) -> ActionProposal:
        proposal = self._get_locked(proposal_id)
        now = as_utc(now or utcnow())
        self._expire_if_needed(proposal, now)
        if proposal.status == "PRESENTED":
            if proposal.presented_assistant_turn_id != assistant_turn_id:
                raise ProposalConflictError(
                    "Proposal was already presented on a different assistant turn.",
                    code="PRESENTATION_EVIDENCE_REQUIRED",
                    recovery_class=RecoveryClass.REPRESENT_AND_RECONFIRM,
                    customer_message=(
                        "Present the current proposal again and obtain a later explicit "
                        "customer decision."
                    ),
                    proposal=proposal,
                )
            return proposal
        self._require_status(proposal, "PROPOSED", transition="present")
        proposal.status = "PRESENTED"
        proposal.presented_assistant_turn_id = assistant_turn_id
        proposal.presented_at = now
        self.db.flush()
        self._record_transition(proposal, "PRESENTED")
        return proposal

    def confirm(
        self,
        proposal_id,
        *,
        customer_turn_id: str,
        protected_evidence: dict[str, Any],
        now: datetime.datetime | None = None,
    ) -> ActionProposal:
        proposal = self._get_locked(proposal_id)
        now = as_utc(now or utcnow())
        self._expire_if_needed(proposal, now)
        if proposal.status == "CONFIRMED":
            if proposal.confirmation_customer_turn_id != customer_turn_id:
                raise ProposalConflictError(
                    "Proposal was already confirmed on a different customer turn.",
                    code="PRESENTATION_EVIDENCE_REQUIRED",
                    recovery_class=RecoveryClass.REPRESENT_AND_RECONFIRM,
                    customer_message=(
                        "Present the current proposal again and obtain a later explicit "
                        "customer decision."
                    ),
                    proposal=proposal,
                )
            return proposal
        self._require_status(proposal, "PRESENTED", transition="confirm")
        if (
            not customer_turn_id
            or customer_turn_id == proposal.originating_customer_turn_id
        ):
            raise ProposalTransitionError(
                "Confirmation must come from a later real customer turn.",
                code="PRESENTATION_EVIDENCE_REQUIRED",
                recovery_class=RecoveryClass.REPRESENT_AND_RECONFIRM,
                customer_message=(
                    "Present the current proposal and obtain a later explicit customer "
                    "decision."
                ),
                proposal=proposal,
            )
        evidence, _ = canonical_payload(protected_evidence)
        if not evidence:
            raise ProposalError(
                "Protected confirmation evidence is required.",
                code="PRESENTATION_EVIDENCE_REQUIRED",
                recovery_class=RecoveryClass.REPRESENT_AND_RECONFIRM,
                customer_message=(
                    "Present the current proposal and obtain a later explicit customer "
                    "decision."
                ),
                proposal=proposal,
            )
        proposal.status = "CONFIRMED"
        proposal.confirmation_customer_turn_id = customer_turn_id
        proposal.confirmation_evidence = evidence
        proposal.confirmed_at = now
        self.db.flush()
        self._record_transition(proposal, "CONFIRMED")
        return proposal

    def decline(
        self,
        proposal_id,
        *,
        customer_turn_id: str,
        now: datetime.datetime | None = None,
    ) -> ActionProposal:
        proposal = self._get_locked(proposal_id)
        now = as_utc(now or utcnow())
        self._expire_if_needed(proposal, now)
        if proposal.status == "DECLINED":
            return proposal
        self._require_status(proposal, "PRESENTED", transition="decline")
        proposal.status = "DECLINED"
        proposal.confirmation_customer_turn_id = customer_turn_id
        proposal.invalidation_reason = "CUSTOMER_DECLINED"
        proposal.completed_at = now
        self.db.flush()
        self._record_disposition_event(proposal)
        return proposal

    def invalidate(
        self,
        proposal_id,
        *,
        reason: str,
        now: datetime.datetime | None = None,
    ) -> ActionProposal:
        proposal = self._get_locked(proposal_id)
        if proposal.status == "INVALIDATED":
            return proposal
        if proposal.status in TERMINAL_STATUSES or proposal.status == "COMMITTING":
            raise ProposalTransitionError(
                f"Cannot invalidate proposal in {proposal.status} status."
            )
        proposal.status = "INVALIDATED"
        proposal.invalidation_reason = reason
        proposal.completed_at = as_utc(now or utcnow())
        self.db.flush()
        self._record_disposition_event(proposal)
        return proposal

    def close_out_for_escalation(
        self,
        *,
        customer_id,
        support_session_id: str,
        now: datetime.datetime | None = None,
    ) -> dict[str, Any] | None:
        """Disposition the scope's proposal when the customer is handed to a human.

        Scope is exactly one customer and one support session. An unresolved
        proposal (PROPOSED, PRESENTED or CONFIRMED) is invalidated with
        ``ESCALATED_TO_HUMAN`` through the standard transition audit and
        evidence snapshot. A COMMITTING or terminal proposal is never changed;
        the most recent proposal in scope is reported as context instead. A
        stale active proposal is expired first, exactly as preparation does.

        Returns an allowlisted, staff-facing summary, or ``None`` when the
        scope has no proposal. Only flushes: the caller owns the transaction.
        """
        now = as_utc(now or utcnow())
        active = self._lock_and_find_active_proposal(
            customer_id=customer_id,
            support_session_id=support_session_id,
            now=now,
        )
        if active is not None and active.status != "COMMITTING":
            status_before = active.status
            self.invalidate(active.id, reason=ESCALATED_TO_HUMAN, now=now)
            return self._handoff_view(
                active,
                status_before=status_before,
                disposition="INVALIDATED",
                audit_event_id=transition_event_id(active.id, "INVALIDATED"),
            )
        latest = active or (
            self.db.query(ActionProposal)
            .filter(
                ActionProposal.customer_id == customer_id,
                ActionProposal.support_session_id == support_session_id,
            )
            .order_by(ActionProposal.created_at.desc(), ActionProposal.id.desc())
            .first()
        )
        if latest is None:
            return None
        return self._handoff_view(
            latest, status_before=latest.status, disposition="UNCHANGED"
        )

    @staticmethod
    def _handoff_view(
        proposal: ActionProposal,
        *,
        status_before: str,
        disposition: str,
        audit_event_id: str | None = None,
    ) -> dict[str, Any]:
        # Code-owned allowlist: identity, lifecycle codes and the banking-authored
        # presentation stored at preparation. Never payload, evidence or results.
        return {
            "proposal_id": str(proposal.id),
            "action_type": proposal.action_type,
            "definition_id": proposal.definition_id,
            "definition_revision": proposal.definition_revision,
            "status_before": status_before,
            "status": proposal.status,
            "disposition": disposition,
            "reason_code": proposal.invalidation_reason,
            "customer_safe_summary": proposal.customer_safe_summary,
            "banking_outcome": bounded_outcome_code(proposal.result_payload)
            if proposal.status == "COMMITTED"
            else None,
            "audit_event_id": audit_event_id,
        }

    def claim_commit(
        self,
        proposal_id,
        *,
        customer_id,
        support_session_id: str,
        runtime_name: str,
        runtime_session_id: str,
        reset_generation: str,
        expected_action_type: str,
        now: datetime.datetime | None = None,
    ) -> CommitClaim:
        proposal = self._get_locked(proposal_id)
        self._validate_scope(
            proposal,
            customer_id=customer_id,
            support_session_id=support_session_id,
            runtime_name=runtime_name,
            runtime_session_id=runtime_session_id,
            expected_action_type=expected_action_type,
        )
        now = as_utc(now or utcnow())
        if proposal.status in {"COMMITTED", "COMMITTING"}:
            return CommitClaim(proposal=proposal, should_execute=False)
        self._expire_if_needed(proposal, now)
        if proposal.reset_generation != reset_generation:
            if proposal.status not in TERMINAL_STATUSES:
                proposal.status = "INVALIDATED"
                proposal.invalidation_reason = "RESET_GENERATION_CHANGED"
                proposal.completed_at = now
                self.db.flush()
            raise ProposalScopeError(
                "Proposal was invalidated by a session reset.",
                code="RESET_GENERATION_CHANGED",
                recovery_class=RecoveryClass.CREATE_NEW_PROPOSAL,
                customer_message=(
                    "The support session was reset. Review current information before "
                    "creating a new proposal."
                ),
                proposal=proposal,
            )
        self._require_status(proposal, "CONFIRMED", transition="commit")
        proposal.status = "COMMITTING"
        proposal.commit_started_at = now
        self.db.flush()
        self._record_transition(proposal, "COMMIT_STARTED")
        return CommitClaim(proposal=proposal, should_execute=True)

    def mark_committed(
        self,
        proposal_id,
        *,
        result_payload: dict[str, Any],
        now: datetime.datetime | None = None,
    ) -> ActionProposal:
        proposal = self._get_locked(proposal_id)
        result, _ = canonical_payload(result_payload)
        if proposal.status == "COMMITTED":
            if proposal.result_payload != result:
                raise ProposalConflictError(
                    "Committed proposal already has a different result."
                )
            return proposal
        self._require_status(proposal, "COMMITTING", transition="complete commit")
        proposal.status = "COMMITTED"
        proposal.result_payload = result
        proposal.completed_at = as_utc(now or utcnow())
        self.db.flush()
        self._record_transition(proposal, "COMMITTED")
        return proposal

    def proposal_view(self, proposal: ActionProposal) -> dict[str, Any]:
        specification = self.registry.for_proposal(proposal)
        return {
            "success": True,
            "proposal_id": str(proposal.id),
            "action_type": proposal.action_type,
            "contract_version": proposal.contract_version,
            "status": proposal.status,
            "confirmation_policy": proposal.confirmation_policy,
            "customer_safe_summary": proposal.customer_safe_summary,
            "display_selection": specification.handler.display_selection(proposal),
            "expires_at": as_utc(proposal.expires_at).isoformat(),
        }

    @staticmethod
    def proposal_result(
        proposal: ActionProposal, *, idempotent_replay: bool
    ) -> dict[str, Any]:
        result = dict(proposal.result_payload or {})
        result.update(
            {
                "proposal_id": str(proposal.id),
                "action_type": proposal.action_type,
                "contract_version": proposal.contract_version,
                "status": proposal.status,
                "idempotent_replay": idempotent_replay,
            }
        )
        return result

    # Compatibility alias retained for characterized internal callers.
    _proposal_result = proposal_result

    def _find_idempotent_proposal(self, values: dict[str, Any]):
        return (
            self.db.query(ActionProposal)
            .filter(
                ActionProposal.customer_id == values["customer_id"],
                ActionProposal.support_session_id == values["support_session_id"],
                ActionProposal.action_type == values["action_type"],
                ActionProposal.idempotency_key == values["idempotency_key"],
            )
            .first()
        )

    def _lock_and_find_active_proposal(
        self,
        *,
        customer_id,
        support_session_id: str,
        now: datetime.datetime,
    ) -> ActionProposal | None:
        # Lock the durable customer row so concurrent inserts cannot both pass
        # the active-scope check. The partial unique index remains the final
        # cross-process backstop.
        (
            self.db.query(User.id)
            .filter(User.id == customer_id)
            .with_for_update()
            .first()
        )
        proposals = (
            self.db.query(ActionProposal)
            .filter(
                ActionProposal.customer_id == customer_id,
                ActionProposal.support_session_id == support_session_id,
                ActionProposal.status.in_(ACTIVE_PROPOSAL_STATUSES),
            )
            .order_by(ActionProposal.created_at, ActionProposal.id)
            .with_for_update()
            .all()
        )
        active: ActionProposal | None = None
        for proposal in proposals:
            if proposal.status != "COMMITTING" and as_utc(proposal.expires_at) <= now:
                proposal.status = "EXPIRED"
                proposal.invalidation_reason = "PROPOSAL_EXPIRED"
                proposal.completed_at = now
                self._record_disposition_event(proposal)
                continue
            if active is None:
                active = proposal
        self.db.flush()
        return active

    def _find_active_proposal(
        self, *, customer_id, support_session_id: str
    ) -> ActionProposal | None:
        return (
            self.db.query(ActionProposal)
            .filter(
                ActionProposal.customer_id == customer_id,
                ActionProposal.support_session_id == support_session_id,
                ActionProposal.status.in_(ACTIVE_PROPOSAL_STATUSES),
            )
            .order_by(ActionProposal.created_at, ActionProposal.id)
            .first()
        )

    @staticmethod
    def _validate_idempotent_replay(
        existing: ActionProposal,
        *,
        values: dict[str, Any],
        fingerprint: str,
    ) -> ActionProposal:
        immutable_match = (
            existing.payload_fingerprint == fingerprint
            and existing.definition_id == values["definition_id"]
            and existing.definition_revision == values["definition_revision"]
            and existing.definition_digest == values["definition_digest"]
            and str(existing.account_id or "") == str(values.get("account_id") or "")
            and existing.contract_version == values["contract_version"]
            and existing.runtime_name == values["runtime_name"]
            and existing.runtime_session_id == values["runtime_session_id"]
            and existing.originating_customer_turn_id
            == values["originating_customer_turn_id"]
            and existing.reset_generation == values["reset_generation"]
            and existing.confirmation_policy == values["confirmation_policy"]
            and existing.customer_safe_summary == values["customer_safe_summary"]
            and existing.catalog_snapshot_id == values.get("catalog_snapshot_id")
        )
        if not immutable_match:
            raise ProposalConflictError(
                "Idempotency key is already bound to a different proposal."
            )
        return existing

    def _record_transition(self, proposal, stage):
        record_transition(
            self.db, proposal, self.registry.for_proposal(proposal),
            stage, recorder=self.audit_recorder,
        )

    def _record_disposition_event(self, proposal):
        self._record_transition(proposal, proposal.status)

    def _get_locked(self, proposal_id) -> ActionProposal:
        proposal = (
            self.db.query(ActionProposal)
            .filter(ActionProposal.id == proposal_id)
            .with_for_update()
            .first()
        )
        if not proposal:
            raise ProposalScopeError(
                "Action proposal was not found.",
                code="PROPOSAL_SCOPE_MISMATCH",
                recovery_class=RecoveryClass.REFRESH_SESSION,
                customer_message=(
                    "The action proposal is not available in this customer support "
                    "session."
                ),
            )
        return proposal

    def _expire_if_needed(
        self, proposal: ActionProposal, now: datetime.datetime
    ) -> None:
        if (
            proposal.status not in TERMINAL_STATUSES
            and as_utc(proposal.expires_at) <= now
        ):
            proposal.status = "EXPIRED"
            proposal.invalidation_reason = "PROPOSAL_EXPIRED"
            proposal.completed_at = now
            self.db.flush()
            raise ProposalTransitionError(
                "Action proposal has expired.",
                code="PROPOSAL_EXPIRED",
                recovery_class=RecoveryClass.CREATE_NEW_PROPOSAL,
                customer_message=(
                    "The action proposal expired. Review current information before "
                    "creating a new proposal."
                ),
                proposal=proposal,
            )

    @staticmethod
    def _require_status(
        proposal: ActionProposal, required: str, *, transition: str
    ) -> None:
        if proposal.status != required:
            raise ProposalTransitionError(
                f"Cannot {transition} proposal in {proposal.status} status; "
                f"expected {required}.",
                proposal=proposal,
            )

    @staticmethod
    def _validate_scope(
        proposal: ActionProposal,
        *,
        customer_id,
        support_session_id: str,
        runtime_name: str,
        runtime_session_id: str,
        expected_action_type: str,
    ) -> None:
        expected = (
            str(customer_id),
            support_session_id,
            runtime_name,
            runtime_session_id,
            expected_action_type,
        )
        actual = (
            str(proposal.customer_id),
            proposal.support_session_id,
            proposal.runtime_name,
            proposal.runtime_session_id,
            proposal.action_type,
        )
        if actual != expected:
            raise ProposalScopeError(
                "Action proposal does not belong to this customer and runtime session.",
                code="PROPOSAL_SCOPE_MISMATCH",
                recovery_class=RecoveryClass.REFRESH_SESSION,
                customer_message=(
                    "The action proposal is not available in this customer support "
                    "session."
                ),
                proposal=proposal,
            )
