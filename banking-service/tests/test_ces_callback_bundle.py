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

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml


AGENT_DIR = (
    Path(__file__).resolve().parents[2]
    / "gecx"
    / "Credit_Support_Voice_Agent"
    / "agents"
    / "Credit_Card_Support_Agent"
)
APP_DIR = AGENT_DIR.parents[1]
CLOSEOUT_AGENT_DIR = APP_DIR / "agents" / "Session_Closeout_Agent"


def _load(relative_path: str):
    path = AGENT_DIR / relative_path
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _load_closeout(relative_path: str):
    path = CLOSEOUT_AGENT_DIR / relative_path
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class Part:
    def __init__(self, text):
        self.text = text

    def text_or_transcript(self):
        return self.text


class Context:
    def __init__(self, *, invocation_id="turn-2", variables=None, user_text="yes"):
        self.invocation_id = invocation_id
        self.variables = variables if variables is not None else {}
        self._user_parts = [Part(user_text)] if user_text is not None else []

    def get_last_user_input(self):
        return self._user_parts


def test_voice_bundle_has_no_transcript_confirmation_classifier():
    callback = AGENT_DIR / "before_model_callbacks" / "classify_confirmation.py"
    agent = yaml.safe_load((AGENT_DIR / "Credit_Card_Support_Agent.yaml").read_text())

    assert not callback.exists()
    assert "beforeModelCallbacks" not in agent


def test_before_tool_blocks_missing_or_mismatched_confirmation():
    callback = _load("before_tool_callbacks/enforce_proposal_context.py")
    variables = {
        "proposal_id": "proposal-1",
        "proposal_action_type": "TRIAGE_FRAUD_CASE",
        "proposal_originating_turn_id": "turn-1",
        "proposal_presentation_turn_id": "turn-1",
    }
    tool = SimpleNamespace(name="banking_service_mcp_toolset.commit_fraud_triage")

    blocked = callback.before_tool_callback(
        tool, {"proposal_id": "attacker-value"}, Context(variables=variables)
    )
    assert blocked["error"] == "PROTECTED_CONFIRMATION_REQUIRED"

    allowed = callback.before_tool_callback(
        tool, {"proposal_id": "proposal-1"}, Context(variables=variables)
    )
    assert allowed is None
    assert variables["customer_turn_id"] == "turn-2"


@pytest.mark.parametrize(
    ("propose_tool", "commit_tool", "action_type"),
    (
        ("propose_fraud_triage", "commit_fraud_triage", "TRIAGE_FRAUD_CASE"),
        ("propose_card_reissue", "commit_card_reissue", "REISSUE_CARD"),
        (
            "propose_wallet_provisioning",
            "commit_wallet_provisioning",
            "PROVISION_GOOGLE_WALLET",
        ),
    ),
)
def test_ces_uses_one_typed_gate_for_all_action_proposals(
    propose_tool, commit_tool, action_type
):
    callback = _load("before_tool_callbacks/enforce_proposal_context.py")
    variables = {}
    callback.before_tool_callback(
        SimpleNamespace(name=f"banking_service_mcp_toolset.{propose_tool}"),
        {},
        Context(invocation_id="turn-1", variables=variables),
    )
    variables.update(
        {
            "proposal_id": "proposal-1",
            "proposal_action_type": action_type,
            "proposal_originating_turn_id": "turn-1",
            "proposal_presentation_turn_id": "turn-1",
        }
    )

    assert variables["proposal_action_type"] == action_type
    assert (
        callback.before_tool_callback(
            SimpleNamespace(name=f"banking_service_mcp_toolset.{commit_tool}"),
            {"proposal_id": "proposal-1"},
            Context(invocation_id="turn-2", variables=variables),
        )
        is None
    )
    assert variables["proposal_confirmation_source"] == "MODEL_TOOL_INTENT"


@pytest.mark.parametrize("decision", ("DECLINE", "REVISE", "CANCEL"))
def test_ces_non_commit_decisions_use_the_same_typed_later_turn_gate(decision):
    callback = _load("before_tool_callbacks/enforce_proposal_context.py")
    variables = {
        "proposal_id": "proposal-1",
        "proposal_action_type": "TRIAGE_FRAUD_CASE",
        "proposal_originating_turn_id": "turn-1",
        "proposal_presentation_turn_id": "turn-1",
    }
    tool = SimpleNamespace(name="banking_service_mcp_toolset.decide_action_proposal")

    assert (
        callback.before_tool_callback(
            tool,
            {"decision": decision},
            Context(invocation_id="turn-2", variables=variables),
        )
        is None
    )
    assert variables["proposal_confirmation_source"] == "MODEL_TOOL_INTENT"
    assert variables["proposal_confirmation_turn_id"] == "turn-2"

    blocked = callback.before_tool_callback(
        tool,
        {"decision": decision},
        Context(invocation_id="turn-1", variables=variables),
    )
    assert blocked["error"] == "PROTECTED_DECISION_REQUIRED"


def test_ces_successful_non_commit_decision_clears_current_proposal():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = {
        "proposal_id": "proposal-1",
        "proposal_action_type": "TRIAGE_FRAUD_CASE",
        "proposal_originating_turn_id": "turn-1",
        "proposal_presentation_turn_id": "turn-1",
        "proposal_confirmation_turn_id": "turn-2",
        "proposal_confirmation_method": "EXPLICIT_VERBAL",
        "proposal_confirmation_source": "MODEL_TOOL_INTENT",
    }

    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.decide_action_proposal"),
        {"decision": "REVISE"},
        Context(invocation_id="turn-2", variables=variables),
        {
            "output": {
                "success": True,
                "status": "INVALIDATED",
                "action_type": "TRIAGE_FRAUD_CASE",
                "decision": "REVISE",
            }
        },
    )

    assert variables["proposal_id"] == ""
    assert variables["proposal_action_type"] == ""
    assert variables["proposal_presentation_turn_id"] == ""
    assert variables["fraud_review_stage"] == "INVALIDATED"


@pytest.mark.parametrize(
    ("commit_tool", "action_type"),
    (
        ("commit_fraud_triage", "TRIAGE_FRAUD_CASE"),
        ("commit_card_reissue", "REISSUE_CARD"),
        ("commit_wallet_provisioning", "PROVISION_GOOGLE_WALLET"),
    ),
)
def test_ces_successful_commit_clears_current_proposal(commit_tool, action_type):
    capture = _load("after_tool_callbacks/capture_proposal.py")
    callback = _load("before_tool_callbacks/enforce_proposal_context.py")
    variables = {
        "proposal_id": "proposal-1",
        "proposal_customer_safe_summary": "Confirm the action.",
        "proposal_action_type": action_type,
        "proposal_originating_turn_id": "turn-1",
        "proposal_presentation_turn_id": "turn-1",
        "proposal_confirmation_turn_id": "turn-2",
        "proposal_confirmation_method": "EXPLICIT_VERBAL",
        "proposal_confirmation_source": "MODEL_TOOL_INTENT",
        "proposal_decision_type": "COMMIT",
    }

    capture.after_tool_callback(
        SimpleNamespace(name=f"banking_service_mcp_toolset.{commit_tool}"),
        {"proposal_id": "proposal-1"},
        Context(invocation_id="turn-2", variables=variables),
        {
            "text_output": [
                {
                    "success": True,
                    "status": "COMMITTED",
                    "action_type": action_type,
                    "proposal_id": "proposal-1",
                }
            ]
        },
    )

    assert variables["proposal_id"] == ""
    assert variables["proposal_customer_safe_summary"] == ""
    assert variables["proposal_action_type"] == ""
    assert variables["proposal_originating_turn_id"] == ""
    assert variables["proposal_presentation_turn_id"] == ""
    assert variables["proposal_confirmation_turn_id"] == ""
    assert variables["proposal_confirmation_method"] == ""
    assert variables["proposal_confirmation_source"] == ""
    assert variables["proposal_decision_type"] == ""
    assert variables["completed_proposal_action_type"] == action_type
    assert variables["completed_proposal_confirmation_turn_id"] == "turn-2"
    assert variables["completed_proposal_confirmation_method"] == "EXPLICIT_VERBAL"
    assert variables["completed_proposal_confirmation_source"] == "MODEL_TOOL_INTENT"
    assert variables["completed_proposal_decision_type"] == "COMMIT"
    if commit_tool == "commit_fraud_triage":
        assert variables["fraud_review_stage"] == "COMMITTED"

    assert (
        callback.before_tool_callback(
            SimpleNamespace(
                name="banking_service_mcp_toolset.propose_wallet_provisioning"
            ),
            {},
            Context(invocation_id="turn-3", variables=variables),
        )
        is None
    )


def test_ces_failed_commit_preserves_current_proposal_for_retry():
    gate = _load("before_tool_callbacks/enforce_proposal_context.py")
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = {
        "proposal_id": "proposal-1",
        "proposal_action_type": "TRIAGE_FRAUD_CASE",
        "proposal_originating_turn_id": "turn-1",
        "proposal_presentation_turn_id": "turn-1",
    }

    assert (
        gate.before_tool_callback(
            SimpleNamespace(name="banking_service_mcp_toolset.commit_fraud_triage"),
            {"proposal_id": "proposal-1"},
            Context(invocation_id="turn-2", variables=variables),
        )
        is None
    )
    assert variables["proposal_commit_attempted"] is True
    original_confirmation_turn = variables["proposal_confirmation_turn_id"]

    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.commit_fraud_triage"),
        {"proposal_id": "proposal-1"},
        Context(invocation_id="turn-2", variables=variables),
        {
            "text_output": [
                {
                    "success": False,
                    "error": "TRANSIENT_FAILURE",
                }
            ]
        },
    )

    assert variables["proposal_id"] == "proposal-1"
    assert variables["proposal_action_type"] == "TRIAGE_FRAUD_CASE"
    assert variables["proposal_presentation_turn_id"] == "turn-1"
    assert (
        gate.before_tool_callback(
            SimpleNamespace(name="banking_service_mcp_toolset.commit_fraud_triage"),
            {"proposal_id": "proposal-1"},
            Context(invocation_id="turn-3", variables=variables, user_text=None),
        )
        is None
    )
    assert variables["proposal_confirmation_turn_id"] == original_confirmation_turn


def test_ces_questions_preserve_proposal_and_revision_is_explicit():
    callback = _load("before_tool_callbacks/enforce_proposal_context.py")
    variables = {
        "proposal_id": "proposal-1",
        "proposal_action_type": "TRIAGE_FRAUD_CASE",
        "proposal_originating_turn_id": "turn-1",
        "proposal_presentation_turn_id": "turn-1",
    }

    assert (
        callback.before_tool_callback(
            SimpleNamespace(name="banking_service_mcp_toolset.get_transaction_history"),
            {},
            Context(invocation_id="turn-2", variables=variables),
        )
        is None
    )
    assert variables["proposal_id"] == "proposal-1"

    allowed = callback.before_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.review_fraud_selection"),
        {},
        Context(invocation_id="turn-2", variables=variables),
    )
    assert allowed is None
    assert variables["proposal_id"] == "proposal-1"
    closeout_callback = _load("before_tool_callbacks/enforce_closeout.py")
    closeout = closeout_callback.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"),
        {"agent_name": "Session Closeout Agent"},
        Context(invocation_id="turn-2", variables=variables),
    )
    assert closeout["error"] == "PROPOSAL_DECISION_REQUIRED"


def test_ces_closeout_uses_callback_checkpoint_and_later_turn_ordering():
    capture_callback = _load("after_tool_callbacks/capture_proposal.py")
    advance_callback = _load(
        "after_model_callbacks/advance_closeout_checkpoint.py"
    )
    enforce_callback = _load("before_tool_callbacks/enforce_closeout.py")
    authorize_callback = _load_closeout(
        "before_agent_callbacks/authorize_closeout_handoff.py"
    )

    class FakePart:
        @classmethod
        def from_agent_transfer(cls, *, agent):
            return SimpleNamespace(agent_transfer=agent)

    class FakeContent:
        def __init__(self, *, parts):
            self.parts = parts

    authorize_callback.Part = FakePart
    authorize_callback.Content = FakeContent
    variables = {}
    context = Context(invocation_id="turn-1", variables=variables)
    capture_callback.after_tool_callback(
        SimpleNamespace(
            name="banking_service_mcp_toolset.commit_action_proposal"
        ),
        {},
        context,
        {"success": True, "new_limit": 11250},
    )
    assert variables["closeout_checkpoint_state"] == "OFFER_PENDING"
    blocked_handoff = enforce_callback.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"),
        {"agent_name": "Session Closeout Agent"},
        Context(invocation_id="turn-1", variables=variables),
    )
    assert blocked_handoff["error"] == "CLOSEOUT_HANDOFF_NOT_READY"

    response = SimpleNamespace(content=SimpleNamespace(parts=[object()]))
    assert advance_callback.after_model_callback(context, response) is None
    assert variables["closeout_checkpoint_state"] == "OFFERED"
    # The parent validates only that a later customer input exists. The child
    # trusts the persisted checkpoint without interpreting that input.
    authorization = enforce_callback.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"),
        {"agent_name": "Session Closeout Agent"},
        Context(
            invocation_id="turn-2",
            variables=variables,
            user_text="The runtime must not interpret this text.",
        ),
    )
    assert authorization == {
        "success": True,
        "status": "CLOSEOUT_HANDOFF_AUTHORIZED",
    }
    assert variables["closeout_delegation_authorized"] is True
    assert variables["closeout_checkpoint_state"] == "OFFERED"
    assert (
        authorize_callback.before_agent_callback(
            Context(
                invocation_id="turn-2",
                variables=variables,
                user_text="The runtime must not interpret this text.",
            )
        )
        is None
    )


def test_ces_closeout_handoff_accepts_later_input_without_invocation_id():
    capture_callback = _load("after_tool_callbacks/capture_proposal.py")
    advance_callback = _load(
        "after_model_callbacks/advance_closeout_checkpoint.py"
    )
    enforce_callback = _load("before_tool_callbacks/enforce_closeout.py")
    variables = {}
    context = Context(
        invocation_id="",
        variables=variables,
        user_text="Approve the requested limit.",
    )
    capture_callback.after_tool_callback(
        SimpleNamespace(
            name="banking_service_mcp_toolset.commit_action_proposal"
        ),
        {},
        context,
        {"success": True, "new_limit": 11250},
    )
    advance_callback.after_model_callback(
        context,
        SimpleNamespace(content=SimpleNamespace(parts=[object()])),
    )

    authorization = enforce_callback.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"),
        {"agent_name": "Session Closeout Agent"},
        Context(
            invocation_id="",
            variables=variables,
            user_text="No further assistance is needed.",
        ),
    )
    assert authorization == {
        "success": True,
        "status": "CLOSEOUT_HANDOFF_AUTHORIZED",
    }

    assert variables["closeout_delegation_authorized"] is True
    assert variables["closeout_checkpoint_state"] == "OFFERED"
    assert variables["closeout_originating_turn_id"] == ""


def test_ces_non_closeout_tool_consumes_open_closeout_checkpoint():
    callback = _load("before_tool_callbacks/enforce_closeout.py")
    variables = {
        "closeout_checkpoint_state": "OFFERED",
        "closeout_originating_turn_id": "turn-1",
        "closeout_originating_input_fingerprint": "opaque",
    }

    assert (
        callback.before_tool_callback(
            SimpleNamespace(name="banking_service_mcp_toolset.get_transaction_history"),
            {},
            Context(invocation_id="turn-2", variables=variables),
        )
        is None
    )
    assert variables["closeout_checkpoint_state"] == ""
    assert variables["closeout_originating_turn_id"] == ""
    assert variables["closeout_originating_input_fingerprint"] == ""


def test_ces_closeout_transfer_preserves_open_checkpoint_for_child():
    before_callback = _load("before_tool_callbacks/enforce_closeout.py")
    after_callback = _load("after_tool_callbacks/capture_proposal.py")
    variables = {
        "closeout_checkpoint_state": "OFFERED",
        "closeout_originating_turn_id": "turn-1",
        "closeout_originating_input_fingerprint": "opaque",
    }

    transfer = SimpleNamespace(name="transfer_to_agent")
    context = Context(invocation_id="turn-2", variables=variables)
    authorization = before_callback.before_tool_callback(
        transfer,
        {"agent_name": "Session Closeout Agent"},
        context,
    )
    assert authorization == {
        "success": True,
        "status": "CLOSEOUT_HANDOFF_AUTHORIZED",
    }
    after_callback.after_tool_callback(
        transfer,
        {"agent_name": "Session Closeout Agent"},
        context,
        authorization,
    )
    assert variables["closeout_checkpoint_state"] == "OFFERED"
    assert variables["closeout_originating_turn_id"] == "turn-1"
    assert variables["closeout_delegation_authorized"] is True

    # The structural second phase is allowed through without requiring the
    # original customer input a second time.
    assert (
        before_callback.before_tool_callback(
            transfer,
            {"agent_name": "Session Closeout Agent"},
            Context(
                invocation_id="turn-2-continuation",
                variables=variables,
                user_text=None,
            ),
        )
        is None
    )


def test_failed_servicing_action_does_not_open_closeout_checkpoint():
    after_callback = _load("after_tool_callbacks/capture_proposal.py")
    variables = {"closeout_checkpoint_state": "OFFERED"}
    context = Context(invocation_id="servicing-turn", variables=variables)
    tool = SimpleNamespace(
        name="banking_service_mcp_toolset.commit_action_proposal"
    )

    # A bare protocol error carries no amounts, so the response is untouched.
    assert after_callback.after_tool_callback(
        tool,
        {},
        context,
        {"success": False, "error": "request rejected"},
    ) is None
    assert variables["closeout_checkpoint_state"] == ""
    assert variables["closeout_originating_turn_id"] == ""
    assert variables["closeout_delegation_authorized"] is False


def test_proposal_capture_and_non_generative_presentation_recording():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = {}
    context = Context(invocation_id="turn-1", variables=variables, user_text=None)

    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.propose_fraud_triage"),
        {},
        context,
        {
            "output": {
                "success": True,
                "proposal_id": "proposal-1",
                "customer_safe_summary": (
                    "Confirm that you want to dispute $100.00 at Corner Market "
                    "on card ending 4242, and block the current card and issue "
                    "a replacement."
                ),
            }
        },
    )
    assert variables["proposal_id"] == "proposal-1"
    assert variables["proposal_action_type"] == "TRIAGE_FRAUD_CASE"
    assert variables["proposal_originating_turn_id"] == "turn-1"
    assert variables["proposal_presentation_turn_id"] == "turn-1"


def test_proposal_capture_supports_ces_mcp_text_output_shape():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = {}

    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.propose_fraud_triage"),
        {},
        Context(invocation_id="turn-1", variables=variables, user_text=None),
        {
            "text_output": [
                {
                    "success": True,
                    "proposal_id": "proposal-ces-1",
                    "customer_safe_summary": "Confirm the selected charges.",
                }
            ]
        },
    )

    assert variables["proposal_id"] == "proposal-ces-1"
    assert variables["proposal_customer_safe_summary"] == (
        "Confirm the selected charges."
    )


def test_voice_bundle_has_safe_idle_redaction_and_mcp_references():
    app = yaml.safe_load((APP_DIR / "app.yaml").read_text())
    instruction = (AGENT_DIR / "instruction.txt").read_text()
    toolset_template = (
        APP_DIR
        / "toolsets"
        / "banking_service_mcp_toolset"
        / "banking_service_mcp_toolset.yaml.tftpl"
    ).read_text()
    toolset = yaml.safe_load(
        toolset_template.replace(
            "${banking_service_url}",
            "https://banking.example.test",
        )
    )

    assert app["modelSettings"]["model"] == "gemini-3.1-flash-live"
    language_settings = app["languageSettings"]
    # The language tool is the single switch authority; CES prebuilt
    # multilingual instructions would switch implicitly and skip reconfirmation.
    assert language_settings["enableMultilingualSupport"] is False
    assert language_settings["defaultLanguageCode"] == "en-US"
    assert set(language_settings["supportedLanguageCodes"]) == {
        "es-US", "es-MX", "es-ES", "fr-CA", "fr-FR", "de-DE", "pt-BR", "it-IT",
    }
    assert "For an unspecified Spanish request, use es-US" in instruction
    assert "{credit_account_context}" in instruction
    assert "`search_knowledge`" in instruction
    assert "`get_transaction_history`" in instruction
    assert app["audioProcessingConfig"]["inactivityTimeout"] == "300s"
    assert "synthesizeSpeechConfigs" not in app["audioProcessingConfig"]
    assert app["loggingSettings"]["redactionConfig"]["enableRedaction"] is True
    declared_variables = {
        declaration["name"] for declaration in app["variableDeclarations"]
    }
    assert "session_capability" in declared_variables
    assert "credit_account_context" in declared_variables
    assert "user_token" not in declared_variables
    assert "active_fraud_alert_id" in declared_variables
    assert "fraud_selection_pending" not in declared_variables
    assert "fraud_review_stage" in declared_variables
    assert "completed_proposal_action_type" in declared_variables
    assert "completed_proposal_confirmation_source" in declared_variables
    assert "closeout_delegation_authorized" in declared_variables
    assert "closeout_end_attempted" not in declared_variables
    assert "closeout_farewell_ready" not in declared_variables
    assert "closeout_playout_acknowledged" not in declared_variables
    assert "closeout_offer_required" not in declared_variables
    custom_headers = toolset["mcpToolset"]["customHeaders"]
    assert custom_headers == {
        "x-banking-session-capability": "$context.variables.session_capability",
        "x-support-session-id": "$context.variables.support_session_id",
        "x-runtime-name": "$context.variables.runtime_name",
        "x-runtime-session-id": "$context.variables.runtime_session_id",
        "x-customer-turn-id": "$context.variables.customer_turn_id",
        "x-reset-generation": "$context.variables.reset_generation",
        "x-catalog-snapshot-id": "$context.variables.catalog_snapshot_id",
        "x-ces-app-id": "$context.variables.ces_app_id",
        "x-ces-version-or-deployment-id": (
            "$context.variables.ces_version_or_deployment_id"
        ),
        "x-proposal-presentation-turn-id": (
            "$context.variables.proposal_presentation_turn_id"
        ),
        "x-proposal-confirmation-turn-id": (
            "$context.variables.proposal_confirmation_turn_id"
        ),
        "x-proposal-confirmation-method": (
            "$context.variables.proposal_confirmation_method"
        ),
        "x-proposal-confirmation-source": (
            "$context.variables.proposal_confirmation_source"
        ),
    }
    assert "x-forwarded-user-context" not in custom_headers
    assert "user_token" not in instruction
    assert "You own the natural spoken wording" in instruction
    assert "Do not add a preliminary selection confirmation" in instruction
    assert "ask once for confirmation" in instruction.casefold()
    assert (
        "Completing a banking action never means the consultation is finished"
        in instruction
    )
    assert "{fraud_support_guidance_summary}" in instruction
    for tool_name in (
        "get_open_fraud_alert",
        "review_fraud_selection",
        "propose_fraud_triage",
        "commit_fraud_triage",
        "propose_card_reissue",
        "commit_card_reissue",
        "propose_wallet_provisioning",
        "commit_wallet_provisioning",
        "decide_action_proposal",
        "reverse_overdraft_fee",
        "commit_action_proposal",
    ):
        assert f"{{@TOOL: {tool_name}}}" not in instruction

    agent = yaml.safe_load((AGENT_DIR / "Credit_Card_Support_Agent.yaml").read_text())
    assert agent["modelSettings"]["model"] == "gemini-3.1-flash-live"
    assert agent.get("tools", []) == ["set_conversation_language"]
    assert agent["childAgents"] == ["Session Closeout Agent"]
    assert "beforeModelCallbacks" not in agent
    assert set(agent["toolsets"][0]["toolIds"]) == {
        "get_open_fraud_alert",
        "review_fraud_selection",
        "discover_playbooks",
        "record_playbook_decision",
        "prepare_action_proposal",
        "commit_action_proposal",
        "decide_action_proposal",
        "commit_action_proposal",
        "reverse_overdraft_fee",
        "get_transaction_history",
        "search_knowledge",
    }
    assert set(agent["toolsets"][0]["toolIds"]).isdisjoint(
        {
            "report_lost_stolen_card",
            "issue_replacement_card_tool",
            "push_card_to_google_wallet",
            "resolve_fraud_alert",
            "triage_fraud_case",
        }
    )
    callback_paths = {
        callback["pythonCode"]
        for callback_group in (
            agent["beforeToolCallbacks"],
            agent["afterToolCallbacks"],
            agent.get("afterModelCallbacks", []),
        )
        for callback in callback_group
    }
    assert any("enforce_closeout.py" in path for path in callback_paths)
    assert any("enforce_proposal_context.py" in path for path in callback_paths)
    assert any(
        "advance_closeout_checkpoint.py" in path for path in callback_paths
    )
    assert not any("sanitize_voice_output.py" in path for path in callback_paths)
    assert not any("present_commit_result.py" in path for path in callback_paths)
    assert not any("start_fraud_review.py" in path for path in callback_paths)
    assert not any("route_fraud_selection.py" in path for path in callback_paths)


def test_voice_bundle_isolates_native_session_end_in_closeout_agent():
    support_agent = yaml.safe_load(
        (AGENT_DIR / "Credit_Card_Support_Agent.yaml").read_text()
    )
    support_instruction = (AGENT_DIR / "instruction.txt").read_text()
    closeout_agent = yaml.safe_load(
        (CLOSEOUT_AGENT_DIR / "Session_Closeout_Agent.yaml").read_text()
    )
    closeout_instruction = (CLOSEOUT_AGENT_DIR / "instruction.txt").read_text()

    assert "end_session" not in support_agent.get("tools", [])
    assert support_agent["childAgents"] == ["Session Closeout Agent"]
    assert support_agent["transferRules"] == [
        {
            "childAgent": "Session Closeout Agent",
            "direction": "CHILD_TO_PARENT",
            "disablePlannerTransfer": {
                "expressionCondition": {
                    "expression": "closeout_delegation_authorized == true"
                }
            },
        }
    ]
    assert "{@AGENT: Session Closeout Agent}" in support_instruction
    assert "Never say goodbye yourself" in support_instruction

    assert closeout_agent["tools"] == ["end_session"]
    assert "toolsets" not in closeout_agent
    assert closeout_agent["modelSettings"]["model"] == "gemini-3.1-flash-live"
    assert closeout_agent["beforeAgentCallbacks"] == [
        {
            "pythonCode": (
                "agents/Session_Closeout_Agent/"
                "before_agent_callbacks/authorize_closeout_handoff.py"
            ),
            "description": (
                "Reject a closeout handoff unless trusted state proves the "
                "workflow is ready to end."
            ),
        }
    ]
    assert "beforeToolCallbacks" not in closeout_agent
    assert "beforeModelCallbacks" not in closeout_agent
    assert "afterModelCallbacks" not in closeout_agent
    assert "farewell of 2 to 4 words" not in closeout_instruction
    assert "short, polite, context-neutral spoken farewell" in closeout_instruction
    assert "execute {@TOOL: end_session}" in closeout_instruction
    assert "spoken text FIRST" in closeout_instruction
    assert "Never ask whether the customer needs anything else" in (
        closeout_instruction
    )
    assert "Do not assume or refer to any time of day" in closeout_instruction


def test_parent_promotes_pending_closeout_without_mutating_response():
    callback = _load(
        "after_model_callbacks/advance_closeout_checkpoint.py"
    )

    class FakePart:
        def __init__(self, *, text=None, agent_transfer=None):
            self.text = text
            self.agent_transfer = agent_transfer

        @classmethod
        def from_agent_transfer(cls, *, agent):
            return cls(agent_transfer=agent)

    callback.Part = FakePart
    response = SimpleNamespace(
        content=SimpleNamespace(parts=[FakePart(text="Action completed.")])
    )
    variables = {
        "closeout_checkpoint_state": "OFFER_PENDING",
        "proposal_id": "",
        "proposal_commit_attempted": False,
    }
    result = callback.after_model_callback(
        SimpleNamespace(variables=variables),
        response,
    )

    assert result is None
    assert variables["closeout_checkpoint_state"] == "OFFERED"
    assert response.content.parts[0].text == "Action completed."
    assert len(response.content.parts) == 1


def test_authorized_closeout_continuation_becomes_child_transfer():
    callback = _load(
        "after_model_callbacks/advance_closeout_checkpoint.py"
    )

    class FakePart:
        def __init__(self, *, text=None, agent_transfer=None):
            self.text = text
            self.agent_transfer = agent_transfer

        @classmethod
        def from_agent_transfer(cls, *, agent):
            return cls(agent_transfer=agent)

    callback.Part = FakePart
    response = SimpleNamespace(
        content=SimpleNamespace(
            parts=[FakePart(text="Is there anything else I can help you with?")]
        )
    )

    assert (
        callback.after_model_callback(
            SimpleNamespace(
                variables={"closeout_delegation_authorized": True}
            ),
            response,
        )
        is None
    )
    assert len(response.content.parts) == 1
    assert response.content.parts[0].text is None
    assert response.content.parts[0].agent_transfer == "Session Closeout Agent"


def test_closeout_agent_rejects_handoff_during_pending_proposal():
    callback = _load_closeout(
        "before_agent_callbacks/authorize_closeout_handoff.py"
    )

    class FakePart:
        @classmethod
        def from_agent_transfer(cls, *, agent):
            return SimpleNamespace(agent_transfer=agent)

    class FakeContent:
        def __init__(self, *, parts):
            self.parts = parts

    callback.Part = FakePart
    callback.Content = FakeContent
    variables = {
        "closeout_checkpoint_state": "",
        "proposal_id": "wallet-proposal",
        "proposal_commit_attempted": True,
    }

    response = callback.before_agent_callback(
        Context(invocation_id="wallet-confirmation", variables=variables)
    )

    assert response.parts[0].agent_transfer == "Credit Card Support Agent"
    assert variables["closeout_delegation_authorized"] is False


def test_ces_fake_fraud_facts_match_canonical_banking_projection():
    from models.money import Money
    from services.money_presentation import project_transaction_money
    path = APP_DIR / 'toolsets/banking_service_mcp_toolset/evaluation_fake_tools.py'
    spec = importlib.util.spec_from_file_location('money_ces_fakes', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    alert = module.fake_tool_call({'id': 'get_open_fraud_alert'}, {}, None)
    proposal = module.fake_tool_call({'id': 'propose_fraud_triage'}, {}, None)
    facts = alert['fraud_alert']['suspicious_transactions']
    assert proposal['money_facts'] == facts
    for fact, amount in zip(facts, [499, 149900, 215000, 125000, 95000], strict=True):
        money = Money(amount_minor=amount, currency_code='USD')
        for key, expected in project_transaction_money(money, money).items():
            assert fact[key] == expected
        assert set(fact) == {'authorization_id', 'merchant_name', 'money', 'billing_money', 'presentations'}


def _language_tool(context):
    spec = importlib.util.spec_from_file_location("language_tool", APP_DIR / "tools/set_conversation_language/python_code.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.context = context
    return module.set_conversation_language


@pytest.mark.parametrize("locale", ["en-US", "es-MX", "es-ES", "es-US", "fr-CA", "fr-FR", "de-DE", "pt-BR", "it-IT"])
def test_language_switch_preserves_proposal_and_demands_later_confirmation(locale):
    capture = _load("after_tool_callbacks/capture_proposal.py")
    guard = _load("before_tool_callbacks/enforce_proposal_context.py")
    variables = {"runtime_language_code": "en-US"}
    money_facts = [{"money": {"amount_minor": 19900, "currency_code": "MXN"},
                    "billing_money": {"amount_minor": 1053, "currency_code": "USD"}}]
    capture.after_tool_callback(SimpleNamespace(name="propose_fraud_triage"), {},
        Context(invocation_id="turn-1", variables=variables),
        {"success": True, "proposal_id": "proposal-1", "customer_safe_summary": "English summary",
         "money_facts": money_facts})
    context = Context(invocation_id="turn-2", variables=variables, user_text="Sí, en español")
    result = _language_tool(context)(locale)
    assert result["success"] and result["requires_reconfirmation"]
    assert result["customer_safe_summary"] == "English summary"
    assert result["proposal_facts"]["money_facts"] == money_facts
    assert variables["proposal_id"] == "proposal-1"
    assert variables["runtime_language_code"] == locale
    commit = SimpleNamespace(name="commit_fraud_triage")
    assert guard.before_tool_callback(commit, {}, context)["error"] == "PROTECTED_CONFIRMATION_REQUIRED"
    assert guard.before_tool_callback(commit, {}, Context(invocation_id="turn-3", variables=variables)) is None


@pytest.mark.parametrize("locale,variables,error", [
    ("ja-JP", {}, "UNSUPPORTED_LANGUAGE"),
    ("es-MX", {"proposal_commit_attempted": True}, "COMMIT_RESULT_PENDING"),
])
def test_language_switch_rejections_do_not_mutate_protected_state(locale, variables, error):
    before = variables.copy()
    assert _language_tool(Context(variables=variables))(locale)["error"] == error
    assert variables == before


def test_historical_speech_is_not_a_required_script_for_new_conversations():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = {"runtime_language_code": "es-MX"}
    capture.after_tool_callback(SimpleNamespace(name="propose_fraud_triage"), {}, Context(variables=variables),
        {"success": True, "proposal_id": "p", "customer_safe_summary": "English",
         "presentations": {"es-MX": {"speech_text": "Texto bancario exacto."}}})
    assert variables["proposal_customer_safe_summary"] == "English"


def test_generic_ces_proposal_preserves_later_turn_evidence_for_new_action():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    before = _load("before_tool_callbacks/enforce_proposal_context.py")
    variables = {}
    context = Context(invocation_id="turn-1", variables=variables)
    capture.after_tool_callback(SimpleNamespace(name="prepare_action_proposal"), {}, context, {
        "output": {"success": True, "proposal_id": "proposal-1",
                   "action_type": "NEW_CONFIG_ACTION", "customer_safe_summary": "Confirm replacement."}})
    assert variables["proposal_action_type"] == "NEW_CONFIG_ACTION"
    tool = SimpleNamespace(name="commit_action_proposal")
    assert before.before_tool_callback(tool, {"proposal_id": "proposal-1"}, context)["error"] == "PROTECTED_CONFIRMATION_REQUIRED"
    context.invocation_id = "turn-2"
    assert before.before_tool_callback(tool, {"proposal_id": "other"}, context)["error"] == "PROTECTED_CONFIRMATION_REQUIRED"
    assert before.before_tool_callback(tool, {"proposal_id": "proposal-1"}, context) is None
    capture.after_tool_callback(tool, {}, context, {"output": {"success": True}})
    assert not variables.get("proposal_id")


_PENDING_PROPOSAL = {
    "proposal_id": "proposal-1",
    "proposal_action_type": "CREDIT_LIMIT_INCREASE",
    "proposal_originating_turn_id": "turn-1",
    "proposal_presentation_turn_id": "turn-1",
    "proposal_customer_safe_summary": "Increase your limit.",
    "proposal_commit_attempted": False,
}


@pytest.mark.parametrize("tool_name", ["search_knowledge", "get_transaction_history"])
def test_ces_read_tools_never_alter_pending_proposal_evidence(tool_name):
    before = _load("before_tool_callbacks/enforce_proposal_context.py")
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = dict(_PENDING_PROPOSAL)
    tool = SimpleNamespace(name=f"banking_service_mcp_toolset.{tool_name}")
    context = Context(invocation_id="turn-2", variables=variables, user_text="yes")

    assert before.before_tool_callback(tool, {}, context) is None
    capture.after_tool_callback(tool, {}, context, {"output": {
        "success": True,
        "snippets": [{"cite_key": "k", "text_span": "Fee is USD 40.00."}],
        "data": [],
    }})

    for key, value in _PENDING_PROPOSAL.items():
        assert variables[key] == value
    assert not variables.get("proposal_confirmation_turn_id")
    assert variables.get("closeout_checkpoint_state", "") not in {"OFFER_PENDING", "OFFERED"}

    # A grounded answer during a pending proposal must never reach OFFERED.
    advance = _load("after_model_callbacks/advance_closeout_checkpoint.py")
    advance.after_model_callback(
        Context(variables=variables),
        SimpleNamespace(content=SimpleNamespace(parts=[])),
    )
    assert variables.get("closeout_checkpoint_state") != "OFFERED"

    closeout = _load("before_tool_callbacks/enforce_closeout.py")
    ended = closeout.before_tool_callback(
        SimpleNamespace(name="end_session"),
        {},
        Context(invocation_id="turn-3", variables=dict(variables), user_text="bye"),
    )
    assert ended["error"] == "CLOSEOUT_CHECKPOINT_REQUIRED"
    refused = closeout.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"),
        {"agent_name": "Session Closeout Agent"},
        Context(invocation_id="turn-3", variables=variables),
    )
    assert refused["error"] == "PROPOSAL_DECISION_REQUIRED"


def test_ces_grounded_knowledge_answer_opens_final_assistance_checkpoint():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    advance = _load("after_model_callbacks/advance_closeout_checkpoint.py")
    variables = {}
    tool = SimpleNamespace(name="banking_service_mcp_toolset.search_knowledge")
    capture.after_tool_callback(tool, {"query": "late fee"}, Context(
        invocation_id="turn-1", variables=variables, user_text="What is the late fee?"
    ), {"output": {"success": True, "snapshot_id": "s",
                   "snippets": [{"cite_key": "k", "text_span": "Up to USD 40.00."}]}})
    assert variables["closeout_checkpoint_state"] == "OFFER_PENDING"
    assert variables["closeout_originating_turn_id"] == "turn-1"

    advance.after_model_callback(
        Context(variables=variables),
        SimpleNamespace(content=SimpleNamespace(parts=[])),
    )
    assert variables["closeout_checkpoint_state"] == "OFFERED"

    # The answer turn itself cannot hand off; a later customer turn is required.
    closeout = _load("before_tool_callbacks/enforce_closeout.py")
    same_turn = closeout.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"),
        {"agent_name": "Session Closeout Agent"},
        Context(invocation_id="turn-1", variables=variables,
                user_text="What is the late fee?"),
    )
    assert same_turn["error"] == "CLOSEOUT_HANDOFF_NOT_READY"


@pytest.mark.parametrize("response", [
    {"output": {"success": True, "snippets": []}},
    {"output": {"success": False, "error": "KNOWLEDGE_UNAVAILABLE"}},
])
def test_ces_empty_or_failed_knowledge_lookup_clears_checkpoint(response):
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = {
        "closeout_checkpoint_state": "OFFERED",
        "closeout_originating_turn_id": "turn-1",
        "closeout_originating_input_fingerprint": "opaque",
    }
    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.search_knowledge"),
        {}, Context(invocation_id="turn-2", variables=variables), response,
    )
    assert variables["closeout_checkpoint_state"] == ""
    assert variables["closeout_delegation_authorized"] is False


def test_ces_fake_read_tools_match_banking_response_shape():
    path = APP_DIR / "toolsets/banking_service_mcp_toolset/evaluation_fake_tools.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    from services.credit_knowledge_search import KnowledgeSnippet

    knowledge = module.fake_search_knowledge(None, {"query": "late fee"}, None)
    assert knowledge["success"] is True
    canonical = KnowledgeSnippet(
        cite_key="c", snapshot_id="s", doc_id="d", section_id="x",
        citation="t", text_span="y",
    ).as_tool_result()
    assert set(knowledge["snippets"][0]) == set(canonical)
    history = module.fake_get_transaction_history(None, {}, None)
    assert history["success"] is True
    assert {"data", "total_available", "truncated"} <= set(history)
    assert all({"transaction_id", "authorization_id", "money", "pending"} <= set(item)
               for item in history["data"])
    pending = [item for item in history["data"] if item["pending"]]
    assert pending and all(
        item["authorization_id"] and item["transaction_id"] is None for item in pending
    )
    # Managed replays prefix MCP tool ids with the toolset display name.
    prefixed = module.fake_tool_call(
        {"id": "banking_service_mcp_toolset_search_knowledge"}, {}, None
    )
    assert prefixed == knowledge
    assert module.fake_tool_call(
        {"id": "banking_service_mcp_toolset_get_transaction_history"}, {}, None
    ) == history


@pytest.mark.parametrize("alert_state", [
    {"has_active_fraud_alert": True, "fraud_review_stage": ""},
    {"active_fraud_alert_id": "alert-1", "fraud_review_stage": "PARTIAL"},
    {"has_active_fraud_alert": True, "fraud_review_stage": "DECLINED"},
])
def test_ces_knowledge_answer_during_open_fraud_review_never_opens_closeout(alert_state):
    capture = _load("after_tool_callbacks/capture_proposal.py")
    advance = _load("after_model_callbacks/advance_closeout_checkpoint.py")
    variables = dict(alert_state)
    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.search_knowledge"),
        {"query": "replacement card fee"},
        Context(invocation_id="turn-2", variables=variables, user_text="Is there a fee?"),
        {"output": {"success": True, "snippets": [{"cite_key": "k", "text_span": "No fee."}]}},
    )
    advance.after_model_callback(
        Context(variables=variables),
        SimpleNamespace(content=SimpleNamespace(parts=[])),
    )
    assert variables.get("closeout_checkpoint_state", "") not in {"OFFER_PENDING", "OFFERED"}


def test_ces_knowledge_answer_after_committed_fraud_review_can_open_closeout():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    variables = {"has_active_fraud_alert": True, "fraud_review_stage": "COMMITTED"}
    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.search_knowledge"),
        {}, Context(invocation_id="turn-5", variables=variables),
        {"output": {"success": True, "snippets": [{"cite_key": "k", "text_span": "x"}]}},
    )
    assert variables["closeout_checkpoint_state"] == "OFFER_PENDING"


def test_ces_money_results_expose_only_active_locale_with_speech_guidance():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    path = APP_DIR / "toolsets/banking_service_mcp_toolset/evaluation_fake_tools.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    fakes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fakes)
    alert = fakes.fake_tool_call({"id": "get_open_fraud_alert"}, {}, None)
    variables = {"runtime_language_code": "es-US"}

    view = capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.get_open_fraud_alert"),
        {}, Context(invocation_id="turn-1", variables=variables), {"output": alert},
    )

    transactions = view["fraud_alert"]["suspicious_transactions"]
    assert all("presentations" not in item for item in transactions)
    assert all(item["presentation"]["transaction"]["locale"] == "es-US"
               for item in transactions)
    # Exact Money facts are preserved; only the locale fan-out is removed.
    assert [item["money"] for item in transactions] == [
        item["money"] for item in alert["fraud_alert"]["suspicious_transactions"]
    ]
    assert "point zero zero" in view["model_instruction"]
    assert "cuatro dólares con noventa y nueve centavos" in view["model_instruction"]
    # Protected state capture still ran on the unmodified banking payload.
    assert variables["active_fraud_alert_id"] == "eval-alert-1"
    # The original banking response object is not mutated.
    assert "presentations" in alert["fraud_alert"]["suspicious_transactions"][0]


def test_ces_limit_offer_view_requires_increase_amount_and_keeps_proposal_capture():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    path = APP_DIR / "toolsets/banking_service_mcp_toolset/evaluation_fake_tools.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    fakes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fakes)
    offer = fakes.fake_tool_call({"id": "prepare_action_proposal"}, {}, None)
    variables = {}

    view = capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.prepare_action_proposal"),
        {}, Context(invocation_id="turn-1", variables=variables), {"output": offer},
    )

    assert "increase amount from increase_amount" in view["model_instruction"]
    assert view["increase_amount"] == offer["increase_amount"]
    assert variables["proposal_id"] == "eval-limit-proposal-1"


@pytest.mark.parametrize("tool_name", [
    "search_knowledge", "get_transaction_history", "reverse_overdraft_fee", "transfer_to_agent",
])
def test_ces_non_money_tools_keep_original_response(tool_name):
    capture = _load("after_tool_callbacks/capture_proposal.py")
    assert capture.after_tool_callback(
        SimpleNamespace(name=f"banking_service_mcp_toolset.{tool_name}"),
        {}, Context(invocation_id="turn-1", variables={}),
        {"output": {"success": True, "snippets": [], "data": []}},
    ) is None


def _money_view(tool_name, response, variables=None):
    capture = _load("after_tool_callbacks/capture_proposal.py")
    return capture.after_tool_callback(
        SimpleNamespace(name=f"banking_service_mcp_toolset.{tool_name}"),
        {}, Context(invocation_id="turn-1", variables=variables if variables is not None else {}),
        response,
    )


def test_ces_limit_commit_success_passes_through_untouched():
    assert _money_view("commit_action_proposal", {"output": {
        "success": True, "status": "COMMITTED", "action_type": "CREDIT_LIMIT_INCREASE",
        "increase_amount": {"amount_minor": 125000, "currency_code": "USD"},
        "credit_limit": {"amount_minor": 1125000, "currency_code": "USD"},
    }}) is None


def test_ces_commit_refusal_with_money_facts_gets_speech_view():
    view = _money_view("commit_action_proposal", {"output": {
        "success": False, "error": "ACTION_PRECONDITION_CHANGED",
        "refusal_facts": {"reason_code": "BUREAU_DECLINED"},
        "increase_amount": {"amount_minor": 125000, "currency_code": "USD"},
    }})
    assert "point zero zero" in view["model_instruction"]
    assert "whether to apply" not in view["model_instruction"]


def test_ces_refusal_with_money_facts_gets_speech_view_and_keeps_facts():
    refusal = {
        "success": False, "error": "PROPOSAL_POLICY_REJECTED",
        "reason_code": "ABOVE_PRODUCT_MAXIMUM", "retryable": False,
        "refusal_facts": {"product_maximum": {"amount_minor": 1500000, "currency_code": "USD"}},
        "counteroffer": {"offered_limit": 1500000, "requested_limit": 2000000},
    }
    view = _money_view("prepare_action_proposal", {"output": refusal})
    assert {key: view[key] for key in refusal} == refusal
    assert "whether to apply" not in view["model_instruction"]


@pytest.mark.parametrize("response", [
    {"text_output": []},
    {"text_output": ["not json"]},
    {"text_output": [{"success": True}, {"success": True}]},
    {"output": "[]"},
    {"success": False, "error": "TRANSIENT_FAILURE"},
])
def test_ces_money_view_leaves_unparsed_or_bare_errors_untouched(response):
    assert _money_view("get_open_fraud_alert", response) is None


def test_ces_money_view_decodes_json_text_output():
    payload = {"success": True, "fraud_alert": {"fraud_alert_id": "a"}}
    view = _money_view("get_open_fraud_alert", {"text_output": [json.dumps(payload)]})
    assert view["fraud_alert"] == payload["fraud_alert"]
    assert "model_instruction" in view


def test_ces_money_view_appends_to_banking_authored_instruction():
    view = _money_view("prepare_action_proposal", {"output": {
        "success": True, "proposal_id": "p", "customer_safe_summary": "s",
        "action_type": "REISSUE_CARD", "model_instruction": "Bank guidance first.",
    }})
    assert view["model_instruction"].startswith("Bank guidance first. ")
    assert "point zero zero" in view["model_instruction"]


def test_ces_fraud_triage_proposal_money_facts_are_locale_selected():
    path = APP_DIR / "toolsets/banking_service_mcp_toolset/evaluation_fake_tools.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    fakes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fakes)
    proposal = fakes.fake_tool_call({"id": "propose_fraud_triage"}, {}, None)
    view = _money_view("propose_fraud_triage", {"output": proposal},
                       {"runtime_language_code": "fr-CA"})
    assert all("presentations" not in item for item in view["money_facts"])
    assert all(item["presentation"]["transaction"]["locale"] == "fr-CA"
               for item in view["money_facts"])


def _record_info_only(variables, invocation_id="turn-2", decision="NO_ACTION",
                      reason="INFORMATION_ONLY", success=True):
    capture = _load("after_tool_callbacks/capture_proposal.py")
    capture.after_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.record_playbook_decision"),
        {"decision": decision, "reason_code": reason, "discovery_id": "d"},
        Context(invocation_id=invocation_id, variables=variables, user_text="Late fee?"),
        {"output": {"success": success, "decision": decision}},
    )


def test_ces_information_only_decision_reopens_checkpoint_after_cleared_search():
    """search_knowledge -> record_playbook_decision order must still close out."""
    before = _load("before_tool_callbacks/enforce_closeout.py")
    advance = _load("after_model_callbacks/advance_closeout_checkpoint.py")
    variables = {}
    _money_view("search_knowledge", {"output": {"success": True, "snippets": [{"text_span": "x"}]}},
                variables)
    # The audit tool's before-callback clears the checkpoint the search opened.
    before.before_tool_callback(
        SimpleNamespace(name="banking_service_mcp_toolset.record_playbook_decision"),
        {}, Context(invocation_id="turn-1", variables=variables),
    )
    assert variables["closeout_checkpoint_state"] == ""
    _record_info_only(variables, invocation_id="turn-1")
    assert variables["closeout_checkpoint_state"] == "OFFER_PENDING"
    advance.after_model_callback(Context(variables=variables),
                                 SimpleNamespace(content=SimpleNamespace(parts=[])))
    assert variables["closeout_checkpoint_state"] == "OFFERED"
    same_turn = before.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"), {"agent_name": "Session Closeout Agent"},
        Context(invocation_id="turn-1", variables=variables, user_text="Late fee?"),
    )
    assert same_turn["error"] == "CLOSEOUT_HANDOFF_NOT_READY"
    handoff = before.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"), {"agent_name": "Session Closeout Agent"},
        Context(invocation_id="turn-2", variables=variables, user_text="No, that's all."),
    )
    assert handoff["status"] == "CLOSEOUT_HANDOFF_AUTHORIZED"


@pytest.mark.parametrize("decision,reason,success", [
    ("SELECT", "APPLICABLE", True),
    ("CLARIFY", "AMBIGUOUS_INTENT", True),
    ("NO_ACTION", "NO_MATCH", True),
    ("NO_ACTION", "UNSUPPORTED_REQUEST", True),
    ("NO_ACTION", "ALREADY_SATISFIED", True),
    ("NO_ACTION", "INFORMATION_ONLY", False),
])
def test_ces_other_decisions_never_open_closeout(decision, reason, success):
    variables = {}
    _record_info_only(variables, decision=decision, reason=reason, success=success)
    assert variables.get("closeout_checkpoint_state", "") == ""


@pytest.mark.parametrize("state", [
    dict(_PENDING_PROPOSAL),
    {"proposal_commit_attempted": True},
    {"has_active_fraud_alert": True, "fraud_review_stage": "PARTIAL"},
])
def test_ces_information_only_decision_never_opens_closeout_during_workflow(state):
    variables = dict(state)
    _record_info_only(variables)
    assert variables.get("closeout_checkpoint_state", "") == ""


def test_ces_spanish_cents_guidance_names_the_wrong_form():
    capture = _load("after_tool_callbacks/capture_proposal.py")
    instruction = (AGENT_DIR / "instruction.txt").read_text()
    for text in (capture._MONEY_SPEECH_INSTRUCTION, instruction):
        assert "cuatro dólares con noventa y nueve centavos" in text
        assert "never \"cuatro noventa y nueve dólares\"" in text.replace("'", '"')


@pytest.mark.parametrize("search_response", [
    {"output": {"success": True, "snippets": []}},
    {"output": {"success": False, "error": "KNOWLEDGE_UNAVAILABLE"}},
])
@pytest.mark.parametrize("search_first", [True, False])
def test_ces_empty_or_failed_lookup_suppresses_information_only_closeout(
    search_response, search_first
):
    variables = {}

    def search():
        _money_view("search_knowledge", search_response, variables)

    def record():
        _record_info_only(variables, invocation_id="turn-1")

    for step in ((search, record) if search_first else (record, search)):
        step()
    assert variables.get("closeout_checkpoint_state", "") == ""


@pytest.mark.parametrize("tool_name", ["prepare_action_proposal", "reverse_overdraft_fee"])
def test_ces_failed_tool_in_turn_suppresses_information_only_closeout(tool_name):
    variables = {}
    capture = _load("after_tool_callbacks/capture_proposal.py")
    capture.after_tool_callback(
        SimpleNamespace(name=f"banking_service_mcp_toolset.{tool_name}"), {},
        Context(invocation_id="turn-1", variables=variables),
        {"output": {"success": False, "error": "REJECTED"}},
    )
    _record_info_only(variables, invocation_id="turn-1")
    assert variables.get("closeout_checkpoint_state", "") == ""


def test_ces_suppression_does_not_carry_into_a_later_turn():
    variables = {}
    _money_view("search_knowledge", {"output": {"success": True, "snippets": []}}, variables)
    _record_info_only(variables, invocation_id="turn-2")
    assert variables["closeout_checkpoint_state"] == "OFFER_PENDING"


def test_ces_fake_record_playbook_decision_echoes_decision():
    path = APP_DIR / "toolsets/banking_service_mcp_toolset/evaluation_fake_tools.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    fakes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fakes)
    assert fakes.fake_tool_call({"id": "record_playbook_decision"},
                                {"decision": "no_action"}, None)["decision"] == "NO_ACTION"
