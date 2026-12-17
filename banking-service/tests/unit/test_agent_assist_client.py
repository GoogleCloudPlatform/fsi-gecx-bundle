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

"""Zero-mock transport tests for DialogflowCompanionClient and sync script."""

from __future__ import annotations

import base64
import importlib.util
import json
import logging
from pathlib import Path
from types import ModuleType

import pytest
import requests

from models.agent_assist import (
    AgentAssistEnvConfig,
    AgentAssistRuntimeConfig,
    AgentAssistScenarioConfig,
    CompanionUpstreamError,
    ConversationTurn,
    GuidanceInstructionRule,
)
from services.companion_client import DialogflowCompanionClient

SYNC_SCRIPT_PATH: Path = (
    Path(__file__).resolve().parents[2] / "scripts" / "01_00_sync_companion_agent.py"
)


class _StubHttpResponse:
    def __init__(self, status_code: int, body: object, text: str) -> None:
        self.status_code: int = status_code
        self._body: object = body
        self.text: str = text

    def json(self) -> object:
        return self._body


class _RecordingHttpSession:
    def __init__(self, responses: list[_StubHttpResponse | Exception]) -> None:
        self._responses: list[_StubHttpResponse | Exception] = list(responses)
        self.calls: list[dict[str, object]] = []

    def _record(self, method: str, url: str, kwargs: dict[str, object]) -> _StubHttpResponse:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(kwargs["headers"]) if isinstance(kwargs.get("headers"), dict) else {},
                "params": dict(kwargs["params"]) if isinstance(kwargs.get("params"), dict) else {},
                "json": kwargs.get("json"),
                "timeout": kwargs.get("timeout"),
            }
        )
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def get(self, url: str, **kwargs: object) -> _StubHttpResponse:
        return self._record("GET", url, kwargs)

    def post(self, url: str, **kwargs: object) -> _StubHttpResponse:
        return self._record("POST", url, kwargs)

    def patch(self, url: str, **kwargs: object) -> _StubHttpResponse:
        return self._record("PATCH", url, kwargs)


def _runtime_config() -> AgentAssistRuntimeConfig:
    return AgentAssistRuntimeConfig(
        env=AgentAssistEnvConfig(
            enabled=True,
            project_id="demo-proj",
            dialogflow_location="global",
            conversation_profile_id="projects/demo-proj/locations/global/conversationProfiles/p1",
            pubsub_topic_id="projects/demo-proj/topics/t1",
            pubsub_subscription_id="projects/demo-proj/subscriptions/s1",
            scenario_config_path="scenario.json",
        ),
        scenario=AgentAssistScenarioConfig(
            companion_display_name="Copilot",
            conversation_profile_display_name="Profile",
            source_of_truth_reference="banking-service/config/action_definitions/fraud-triage.v2.json",
            overarching_guidance="Guide specialist",
            guidance_instructions=[
                GuidanceInstructionRule(
                    display_name="Reg E SOP",
                    condition="Fraud confirmed",
                    actions=["Freeze card"],
                    suggested_action_key="freeze_card",
                )
            ],
        ),
    )


def _b64_payload(obj: dict[str, object]) -> str:
    return base64.b64encode(json.dumps(obj).encode("utf-8")).decode("ascii")


# Covers: PR334-SF4-337Nit6-SkipPollWhenAct1EndsOnHumanAgent
def test_start_conversation_skips_pubsub_poll_when_prior_turns_end_on_human_agent() -> None:
    conv: str = "projects/demo-proj/locations/global/conversations/c1"
    session = _RecordingHttpSession(
        [
            _StubHttpResponse(200, {"name": conv}, ""),
            _StubHttpResponse(200, {"name": f"{conv}/participants/ha1"}, ""),
            _StubHttpResponse(200, {"name": f"{conv}/participants/eu1"}, ""),
            _StubHttpResponse(200, {}, ""),
            _StubHttpResponse(200, {}, ""),
        ]
    )
    client = DialogflowCompanionClient(_runtime_config(), session)
    state = client.start_conversation(
        "cust-1",
        "Customer ID: cust-1",
        [ConversationTurn(role="HUMAN_AGENT", text="Transferring you now.")],
    )
    assert state.conversation_name == conv
    assert state.guidance_cards == []
    assert all(":pull" not in str(c["url"]) for c in session.calls)
    assert all(c["timeout"] is not None for c in session.calls)


# Covers: PR334-337Nit6-LongPoll504AndDeferredNackWithoutReturnImmediately
def test_poll_omits_return_immediately_treats_504_as_empty_and_defers_nack_once() -> None:
    conv_a: str = "projects/demo-proj/locations/global/conversations/cA"
    conv_b: str = "projects/demo-proj/locations/global/conversations/cB"
    b_entry: dict[str, object] = {
        "ackId": "ack-b",
        "message": {"messageId": "m-b", "data": _b64_payload({"conversation": conv_b})},
    }
    a_payload: dict[str, object] = {
        "conversation": conv_a,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "displayTitle": "Reg E SOP",
                                "suggestedAction": "Freeze card.",
                                "suggestedReply": "Under Reg E...",
                            }
                        ]
                    }
                }
            }
        ],
    }
    a_entry: dict[str, object] = {
        "ackId": "ack-a",
        "message": {"messageId": "m-a", "data": _b64_payload(a_payload)},
    }
    session = _RecordingHttpSession(
        [
            _StubHttpResponse(200, {}, ""),
            _StubHttpResponse(200, {"receivedMessages": [b_entry]}, ""),
            _StubHttpResponse(200, {"receivedMessages": [a_entry]}, ""),
            _StubHttpResponse(200, {}, ""),
            _StubHttpResponse(200, {}, ""),
        ]
    )
    client = DialogflowCompanionClient(_runtime_config(), session)
    cards, reply, ids = client.send_participant_message(
        conv_a, "END_USER", f"{conv_a}/participants/eu1", "Unauthorized charge!"
    )
    assert len(cards) == 1 and cards[0].suggested_action_key == "freeze_card"
    assert reply == "Under Reg E..." and ids == ["m-a"]
    pull_calls = [c for c in session.calls if str(c["url"]).endswith(":pull")]
    assert len(pull_calls) == 2
    for pull in pull_calls:
        body = pull["json"]
        hdrs = pull["headers"]
        assert isinstance(body, dict) and "returnImmediately" not in body
        assert isinstance(hdrs, dict) and "X-Server-Timeout" in hdrs
        assert pull["timeout"] is not None
    nack_calls = [c for c in session.calls if str(c["url"]).endswith(":modifyAckDeadline")]
    assert len(nack_calls) == 1
    assert nack_calls[0]["json"] == {"ackIds": ["ack-b"], "ackDeadlineSeconds": 0}

    empty_session = _RecordingHttpSession([_StubHttpResponse(504, {}, "Deadline")])
    empty_client = DialogflowCompanionClient(_runtime_config(), empty_session)
    assert empty_client.poll_pubsub_events(conv_a) == ([], "", [])


# Covers: PR334-SF5-TypedUpstreamErrorNoBodyLeak
def test_client_raises_typed_upstream_error_without_leaking_response_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="services.companion_client")
    session_500 = _RecordingHttpSession([_StubHttpResponse(500, {}, "SECRET_INTERNAL_STACKTRACE")])
    client_500 = DialogflowCompanionClient(_runtime_config(), session_500)
    with pytest.raises(CompanionUpstreamError) as exc_info:
        client_500.complete_conversation("projects/demo-proj/locations/global/conversations/c1")
    assert exc_info.value.status_code == 500
    assert "SECRET_INTERNAL_STACKTRACE" not in str(exc_info.value)
    assert "SECRET_INTERNAL_STACKTRACE" not in caplog.text
    assert "complete conversation" in caplog.text and "500" in caplog.text

    session_net = _RecordingHttpSession([requests.ConnectionError("socket reset")])
    client_net = DialogflowCompanionClient(_runtime_config(), session_net)
    with pytest.raises(CompanionUpstreamError) as net_exc:
        client_net.complete_conversation("projects/demo-proj/locations/global/conversations/c1")
    assert net_exc.value.status_code == 503


# Covers: Issue337-Task3AndTask4-NackTransportFailureDoesNotDiscardGuidanceAndNoBodyLog
def test_poll_returns_acked_guidance_when_deferred_nack_fails_without_logging_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="services.companion_client")
    conv_a: str = "projects/demo-proj/locations/global/conversations/cA"
    conv_b: str = "projects/demo-proj/locations/global/conversations/cB"
    b_entry: dict[str, object] = {
        "ackId": "ack-b",
        "message": {"messageId": "m-b", "data": _b64_payload({"conversation": conv_b})},
    }
    a_payload: dict[str, object] = {
        "conversation": conv_a,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "displayTitle": "Reg E SOP",
                                "suggestedAction": "Freeze card.",
                                "suggestedReply": "Under Reg E...",
                            }
                        ]
                    }
                }
            }
        ],
    }
    a_entry: dict[str, object] = {
        "ackId": "ack-a",
        "message": {"messageId": "m-a", "data": _b64_payload(a_payload)},
    }
    session = _RecordingHttpSession(
        [
            _StubHttpResponse(200, {}, ""),
            _StubHttpResponse(200, {"receivedMessages": [b_entry]}, ""),
            _StubHttpResponse(200, {"receivedMessages": [a_entry]}, ""),
            _StubHttpResponse(200, {}, ""),
            requests.ConnectionError("nack socket reset"),
        ]
    )
    client = DialogflowCompanionClient(_runtime_config(), session)
    cards, reply, ids = client.send_participant_message(
        conv_a, "END_USER", f"{conv_a}/participants/eu1", "Unauthorized charge!"
    )
    assert len(cards) == 1 and cards[0].suggested_action_key == "freeze_card"
    assert reply == "Under Reg E..." and ids == ["m-a"]
    assert "Pub/Sub modifyAckDeadline" in caplog.text and "503" in caplog.text

    caplog.clear()
    nack_http_err_session = _RecordingHttpSession(
        [_StubHttpResponse(500, {}, "SENSITIVE_PUBSUB_BODY")]
    )
    nack_client = DialogflowCompanionClient(_runtime_config(), nack_http_err_session)
    nack_client._nack_messages(["ack-x"])
    assert "SENSITIVE_PUBSUB_BODY" not in caplog.text
    assert "Pub/Sub modifyAckDeadline" in caplog.text and "500" in caplog.text


# Covers: PR334-SF7-And-337Nit4-SyncScriptDetachAndTimeout
def test_sync_script_detaches_ces_tool_specs_and_fails_fast_on_empty_profile_name() -> None:
    spec = importlib.util.spec_from_file_location("sync_mod_test", SYNC_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    sync_mod: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync_mod)

    session = _RecordingHttpSession(
        [
            _StubHttpResponse(200, {"name": "projects/p/locations/global/companionAgents/c1"}, ""),
            _StubHttpResponse(200, {"name": "projects/p/locations/global/companionAgents/c1"}, ""),
        ]
    )
    payload: dict[str, object] = sync_mod.build_companion_agent_payload(_runtime_config().scenario, "")
    sync_mod.sync_dialogflow_companion(
        session,
        base_url="https://dialogflow.googleapis.com/v2beta1",
        project_id="p",
        location="global",
        companion_id="c1",
        payload=payload,
    )
    patch_call = session.calls[1]
    assert isinstance(patch_call["params"], dict)
    assert "cesToolSpecs" in str(patch_call["params"].get("updateMask", ""))
    assert isinstance(patch_call["json"], dict) and patch_call["json"]["cesToolSpecs"] == []
    assert all(c["timeout"] is not None for c in session.calls)

    bad_session = _RecordingHttpSession(
        [_StubHttpResponse(200, {"conversationProfiles": []}, ""), _StubHttpResponse(200, {}, "")]
    )
    with pytest.raises(RuntimeError, match="name"):
        sync_mod.sync_conversation_profile(
            bad_session,
            base_url="https://dialogflow.googleapis.com/v2beta1",
            project_id="p",
            location="global",
            profile_name="",
            payload={"displayName": "Prof"},
        )
