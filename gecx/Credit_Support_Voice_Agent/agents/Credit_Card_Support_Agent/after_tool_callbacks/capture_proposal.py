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

from __future__ import annotations

import hashlib
import json

# Same technique as the ADK runtime (agent/money_locale.py): keep only the
# active locale's banking presentation and put money-speech guidance next to
# the money facts, where a long live session cannot drift away from it.
_MONEY_SPEECH_INSTRUCTION = (
    "Speak every amount the way a fluent banker would in the selected "
    "language, for example 'four dollars and ninety-nine cents' and 'one "
    "thousand four hundred ninety-nine dollars'; in Spanish, say the "
    "currency word right after the whole number and the cents with "
    "'con … centavos': 'cuatro dólares con noventa y nueve centavos', never "
    "'cuatro noventa y nueve dólares', and 'mil cuatrocientos noventa y nueve "
    "dólares'. For whole-dollar amounts never pronounce 'point zero zero', "
    "'zero cents', 'punto', the letters of a currency code, or 'dollar sign'. "
    "Keep every exact amount, currency, and merchant; never recalculate. "
    "Written response text keeps numeric notation such as $4.99."
)
_LIMIT_OFFER_INSTRUCTION = (
    " Say the current limit, the new limit, and the increase amount from "
    "increase_amount, then ask whether to apply it."
)
_MONEY_TOOLS = (
    "get_open_fraud_alert",
    "propose_fraud_triage",
    "prepare_action_proposal",
    "commit_action_proposal",
)

_PROPOSAL_ACTIONS = {
    "propose_fraud_triage": "TRIAGE_FRAUD_CASE",
    "propose_card_reissue": "REISSUE_CARD",
    "propose_wallet_provisioning": "PROVISION_GOOGLE_WALLET",
}
_COMMIT_TOOLS = {
    "commit_action_proposal",
    "commit_fraud_triage",
    "commit_card_reissue",
    "commit_wallet_provisioning",
}
_DIRECT_SERVICING_TOOLS = {
    "reverse_overdraft_fee",
}


def _payload(tool_response):
    if not isinstance(tool_response, dict):
        return {}
    output = tool_response.get("output")
    if isinstance(output, dict):
        return output
    text_output = tool_response.get("text_output")
    if isinstance(text_output, list) and text_output:
        first = text_output[0]
        if isinstance(first, dict):
            return first
    return tool_response


def _clear_current_proposal(callback_context) -> None:
    """Clear CES' projection only after banking resolves the proposal."""
    callback_context.variables["proposal_facts_json"] = ""
    callback_context.variables["proposal_id"] = ""
    callback_context.variables["proposal_customer_safe_summary"] = ""
    callback_context.variables["proposal_action_type"] = ""
    callback_context.variables["proposal_originating_turn_id"] = ""
    callback_context.variables["proposal_presentation_turn_id"] = ""
    callback_context.variables["proposal_confirmation_turn_id"] = ""
    callback_context.variables["proposal_confirmation_method"] = ""
    callback_context.variables["proposal_confirmation_source"] = ""
    callback_context.variables["proposal_decision_type"] = ""
    callback_context.variables["proposal_commit_attempted"] = False


def _record_completed_proposal_evidence(callback_context) -> None:
    """Retain non-authorizing audit evidence before clearing live gate state."""
    callback_context.variables["completed_proposal_action_type"] = str(
        callback_context.variables.get("proposal_action_type") or ""
    )
    callback_context.variables["completed_proposal_confirmation_turn_id"] = str(
        callback_context.variables.get("proposal_confirmation_turn_id") or ""
    )
    callback_context.variables["completed_proposal_confirmation_method"] = str(
        callback_context.variables.get("proposal_confirmation_method") or ""
    )
    callback_context.variables["completed_proposal_confirmation_source"] = str(
        callback_context.variables.get("proposal_confirmation_source") or ""
    )
    callback_context.variables["completed_proposal_decision_type"] = str(
        callback_context.variables.get("proposal_decision_type") or ""
    )


def _clear_closeout_checkpoint(callback_context) -> None:
    callback_context.variables["closeout_checkpoint_state"] = ""
    callback_context.variables["closeout_originating_turn_id"] = ""
    callback_context.variables["closeout_originating_input_fingerprint"] = ""
    callback_context.variables["closeout_delegation_authorized"] = False


def _customer_input_fingerprint(callback_context) -> str:
    """Return an opaque identity for the customer turn completing the action."""
    digest = hashlib.sha256()
    part_count = 0
    for part in callback_context.get_last_user_input() or []:
        value = str(part.text_or_transcript() or "")
        if not value:
            continue
        encoded = value.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        part_count += 1
    return digest.hexdigest() if part_count else ""


def _informational_closeout_blocked(callback_context) -> bool:
    """True while a proposal, commit, or unresolved fraud review is active."""
    variables = callback_context.variables
    return bool(
        variables.get("proposal_id")
        or variables.get("proposal_commit_attempted")
        or (
            (variables.get("has_active_fraud_alert")
             or variables.get("active_fraud_alert_id"))
            and str(variables.get("fraud_review_stage") or "") != "COMMITTED"
        )
    )


def _suppress_informational_closeout(callback_context) -> None:
    """Mark this turn as ineligible for informational closeout."""
    invocation_id = str(callback_context.invocation_id or "")
    if invocation_id:
        callback_context.variables["closeout_suppressed_turn_id"] = invocation_id


def _informational_closeout_suppressed(callback_context) -> bool:
    invocation_id = str(callback_context.invocation_id or "")
    return bool(invocation_id) and (
        str(callback_context.variables.get("closeout_suppressed_turn_id") or "")
        == invocation_id
    )


def _mark_closeout_pending(callback_context) -> None:
    """Open callback-owned closeout state after a successful banking action."""
    invocation_id = str(callback_context.invocation_id or "")
    callback_context.variables["closeout_checkpoint_state"] = "OFFER_PENDING"
    callback_context.variables["closeout_originating_turn_id"] = invocation_id
    callback_context.variables["closeout_originating_input_fingerprint"] = (
        _customer_input_fingerprint(callback_context)
    )
    callback_context.variables["closeout_delegation_authorized"] = False


def _select_presentation(value, locale):
    """Return a copy keeping only the active locale's presentation."""
    if isinstance(value, list):
        return [_select_presentation(item, locale) for item in value]
    if not isinstance(value, dict):
        return value
    result = {
        key: _select_presentation(item, locale)
        for key, item in value.items()
        if key not in {"presentations", "speech_text"}
    }
    presentations = value.get("presentations")
    if isinstance(presentations, dict):
        selected = presentations.get(locale) or presentations.get("en-US")
        if selected:
            result["presentation"] = _select_presentation(selected, locale)
    return result


def _money_payload(tool_response):
    """Logical banking result for the model view; {} for unparsed envelopes."""
    if not isinstance(tool_response, dict):
        return {}
    for key in ("output", "text_output"):
        if key not in tool_response:
            continue
        value = tool_response[key]
        if isinstance(value, list):
            # Multi-part results pass through untouched.
            value = value[0] if len(value) == 1 else None
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                value = None
        return value if isinstance(value, dict) else {}
    return tool_response


def _money_response(tool_name, tool_response, callback_context):
    """Model-facing view of a money-bearing banking result, or None."""
    if not any(tool_name.endswith(suffix) for suffix in _MONEY_TOOLS):
        return None
    payload = _money_payload(tool_response)
    if not payload:
        return None
    # Bare protocol errors carry no amounts; leave them untouched.
    has_refusal_money = "refusal_facts" in payload or "counteroffer" in payload
    if not (payload.get("success") is True or has_refusal_money):
        return None
    # A successful commit is followed by the closeout checkpoint. Measured
    # SCRAPI runs showed extra guidance on that result suppressing the
    # closeout agent's farewell, so successful commits pass through untouched.
    if tool_name.endswith("commit_action_proposal") and not has_refusal_money:
        return None
    locale = str(
        callback_context.variables.get("runtime_language_code") or "en-US"
    )
    view = _select_presentation(payload, locale)
    instruction = _MONEY_SPEECH_INSTRUCTION
    if (tool_name.endswith("prepare_action_proposal")
            and payload.get("success") is True
            and "increase_amount" in payload):
        instruction += _LIMIT_OFFER_INSTRUCTION
    existing = view.get("model_instruction")
    if isinstance(existing, str) and existing.strip():
        # Never replace banking-authored guidance; add to it.
        instruction = f"{existing.strip()} {instruction}"
    view["model_instruction"] = instruction
    return view


def after_tool_callback(tool, input, callback_context, tool_response):
    """Capture protected state, then return a locale-selected money view."""
    _capture_after_tool(tool, input, callback_context, tool_response)
    return _money_response(str(tool.name or ""), tool_response, callback_context)


def _capture_after_tool(tool, input, callback_context, tool_response):
    """Capture banking-owned alert state and successful proposal responses."""
    tool_name = str(tool.name or "")
    payload = _payload(tool_response)

    if payload.get("success") is False:
        # "Never delegate after a failed tool call": a failure anywhere in this
        # turn keeps an informational decision from opening closeout.
        _suppress_informational_closeout(callback_context)

    if tool_name.endswith("transfer_to_agent"):
        # Closeout authorization is owned by enforce_closeout's before-tool
        # callback. Do not recompute or consume it after either phase of the
        # same-turn transfer; the child before-agent callback is the consumer.
        return None

    direct_servicing_tool = next(
        (
            suffix
            for suffix in _DIRECT_SERVICING_TOOLS
            if tool_name.endswith(suffix)
        ),
        None,
    )
    if direct_servicing_tool is not None:
        if payload.get("success") is True:
            _mark_closeout_pending(callback_context)
        else:
            _clear_closeout_checkpoint(callback_context)
        return None

    if tool_name.endswith("search_knowledge"):
        # A grounded answer completes a standalone informational request, so
        # it opens the same final-assistance checkpoint as a direct servicing
        # action. It never touches proposal state, and it never opens closeout
        # while a proposal or an unresolved fraud alert workflow is active.
        snippets = payload.get("snippets")
        grounded = (
            payload.get("success") is True and isinstance(snippets, list) and snippets
        )
        if not grounded:
            # An empty or failed lookup suppresses informational closeout for
            # the rest of this turn, whatever order the audit tool runs in.
            _suppress_informational_closeout(callback_context)
        if _informational_closeout_blocked(callback_context):
            return None
        if grounded:
            _mark_closeout_pending(callback_context)
        else:
            _clear_closeout_checkpoint(callback_context)
        return None

    if tool_name.endswith("record_playbook_decision"):
        # A recorded NO_ACTION / INFORMATION_ONLY decision means this turn is
        # an informational request. It reopens the checkpoint for this turn
        # so an answer given from earlier snippets or account context can be
        # followed by closeout, regardless of the order the audit tool ran in,
        # unless an empty or failed tool result in this turn suppressed it.
        args = input if isinstance(input, dict) else {}
        if _informational_closeout_blocked(callback_context):
            return None
        if (
            payload.get("success") is True
            and str(args.get("decision") or "").upper() == "NO_ACTION"
            and str(args.get("reason_code") or "").upper() == "INFORMATION_ONLY"
            and not _informational_closeout_suppressed(callback_context)
        ):
            _mark_closeout_pending(callback_context)
        else:
            _clear_closeout_checkpoint(callback_context)
        return None

    if tool_name.endswith("get_open_fraud_alert"):
        alert = payload.get("fraud_alert")
        if payload.get("success") is True and isinstance(alert, dict):
            alert_id = str(alert.get("fraud_alert_id") or "")
            suspicious = alert.get("suspicious_transactions") or []
            authorization_ids = []
            transaction_ids = []
            for item in suspicious:
                if not isinstance(item, dict):
                    continue
                authorization_id = str(item.get("authorization_id") or "")
                transaction_id = str(item.get("transaction_id") or "")
                if authorization_id:
                    authorization_ids.append(authorization_id)
                if transaction_id:
                    transaction_ids.append(transaction_id)
            if alert_id and (authorization_ids or transaction_ids):
                callback_context.variables["active_fraud_alert_id"] = alert_id
                callback_context.variables["active_fraud_authorization_ids"] = ",".join(
                    authorization_ids
                )
                callback_context.variables["active_fraud_transaction_ids"] = ",".join(
                    transaction_ids
                )
        return None

    if tool_name.endswith("review_fraud_selection"):
        if payload.get("success") is True:
            fingerprint = str(payload.get("selection_fingerprint") or "")
            callback_context.variables["fraud_review_stage"] = str(
                payload.get("stage") or ""
            )
            callback_context.variables["fraud_review_status"] = str(
                payload.get("selection_status") or ""
            )
            callback_context.variables["fraud_review_fingerprint"] = fingerprint
            callback_context.variables["fraud_review_ready"] = bool(
                payload.get("ready_to_propose")
            )
        return None

    commit_tool = next(
        (suffix for suffix in _COMMIT_TOOLS if tool_name.endswith(suffix)),
        None,
    )
    if commit_tool is not None:
        if payload.get("success") is True:
            _record_completed_proposal_evidence(callback_context)
            _clear_current_proposal(callback_context)
            if commit_tool == "commit_fraud_triage" or payload.get("fraud_alert"):
                callback_context.variables["fraud_review_stage"] = "COMMITTED"
            _mark_closeout_pending(callback_context)
        else:
            _clear_closeout_checkpoint(callback_context)
            recovery_class = str(payload.get("recovery_class") or "")
            if recovery_class == "REPRESENT_AND_RECONFIRM":
                callback_context.variables["proposal_presentation_turn_id"] = ""
                callback_context.variables["proposal_confirmation_turn_id"] = ""
                callback_context.variables["proposal_confirmation_method"] = ""
                callback_context.variables["proposal_confirmation_source"] = ""
                callback_context.variables["proposal_decision_type"] = ""
                callback_context.variables["proposal_commit_attempted"] = False
            elif recovery_class and recovery_class != "RETRY_SAME_PROPOSAL":
                _clear_current_proposal(callback_context)
        return None

    if tool_name.endswith("decide_action_proposal"):
        if payload.get("success") is True:
            _clear_current_proposal(callback_context)
            if str(payload.get("action_type") or "") == "TRIAGE_FRAUD_CASE":
                callback_context.variables["fraud_review_stage"] = str(
                    payload.get("status") or ""
                )
                callback_context.variables["fraud_review_ready"] = False
        return None

    proposal_action = next(
        (
            action
            for suffix, action in _PROPOSAL_ACTIONS.items()
            if tool_name.endswith(suffix)
        ),
        None,
    )
    if tool_name.endswith("prepare_action_proposal"):
        proposal_action = payload.get("action_type")
    if proposal_action is None:
        return None

    proposal_id = str(payload.get("proposal_id") or "")
    summary = str(payload.get("customer_safe_summary") or "")
    if payload.get("success") is True and proposal_id and summary:
        facts = {key: payload[key] for key in (
            "proposal_id", "money_facts", "card_last_four", "issue_replacement",
            "escalate", "customer_safe_summary", "current_limit", "proposed_limit",
            "increase_amount", "approval_semantics") if key in payload}
        callback_context.variables["proposal_facts_json"] = json.dumps(facts)
        invocation_id = str(callback_context.invocation_id or "")
        callback_context.variables["customer_turn_id"] = invocation_id
        callback_context.variables["proposal_originating_turn_id"] = invocation_id
        callback_context.variables["proposal_action_type"] = proposal_action
        callback_context.variables["proposal_id"] = proposal_id
        callback_context.variables["proposal_customer_safe_summary"] = summary
        callback_context.variables["proposal_commit_attempted"] = False
        # CES persists after-tool state reliably across invocations. Record the
        # protected proposal-producing invocation here; a commit must still
        # arrive from a different, later customer invocation. Presentation
        # quality is evaluated externally and generated text is never reparsed.
        callback_context.variables["proposal_presentation_turn_id"] = invocation_id
        if "money_facts" in payload:
            callback_context.variables["fraud_review_stage"] = (
                "AWAITING_ACTION_CONFIRMATION"
            )
            callback_context.variables["fraud_review_status"] = "COMPLETE"
            callback_context.variables["fraud_review_ready"] = True
    return None
