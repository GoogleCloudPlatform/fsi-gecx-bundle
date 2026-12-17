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

"""Zero-mock FastAPI TestClient unit tests for routers/agent_assist.py."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated, Generator

from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session, sessionmaker

from models.agent_assist import (
    AgentAssistEnvConfig,
    AgentAssistRuntimeConfig,
    AgentAssistScenarioConfig,
    CompanionGuidanceCard,
    CompanionProactiveState,
    CompanionUpstreamError,
    ConversationTurn,
    GuidanceInstructionRule,
)
from models.authentication import ValidatedToken
from models.credit_card import CreditAccount, IssuedCard
from models.identity import User
from models.support import Escalation
from routers import agent_assist
from utils.auth import get_current_user, is_support_staff, require_support_staff
from utils.database import create_db_engine, get_db

CONV_NAME: str = "projects/demo-proj/locations/global/conversations/conv-1"
EU_PART: str = f"{CONV_NAME}/participants/eu-1"
HA_PART: str = f"{CONV_NAME}/participants/ha-1"


class _StubCompanionClient:
    def __init__(self, fail_status: int, recorded_turns: list[list[ConversationTurn]] | None = None) -> None:
        self.fail_status: int = fail_status
        self.recorded_turns: list[list[ConversationTurn]] | None = recorded_turns

    def _maybe_fail(self, action: str) -> None:
        if self.fail_status >= 400:
            raise CompanionUpstreamError(action=action, status_code=self.fail_status)

    def start_conversation(
        self, customer_id: str, crm_summary: str, prior_turns: list[ConversationTurn]
    ) -> CompanionProactiveState:
        self._maybe_fail("create conversation")
        if self.recorded_turns is not None:
            self.recorded_turns.append(list(prior_turns))
        return CompanionProactiveState(
            conversation_name=CONV_NAME,
            end_user_participant=EU_PART,
            human_agent_participant=HA_PART,
            guidance_cards=[],
            suggested_reply="",
            pubsub_message_ids=[],
        )

    def send_participant_message(
        self, conversation_name: str, role: str, participant_name: str, text: str
    ) -> tuple[list[CompanionGuidanceCard], str, list[str]]:
        self._maybe_fail("analyzeContent")
        return [], "Reply", ["m-1"]

    def poll_pubsub_events(
        self, conversation_name: str
    ) -> tuple[list[CompanionGuidanceCard], str, list[str]]:
        self._maybe_fail("Pub/Sub pull")
        return [], "", []

    def complete_conversation(self, conversation_name: str) -> str:
        self._maybe_fail("complete conversation")
        return "COMPLETED"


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
                    display_name="SOP",
                    condition="Start",
                    actions=["Verify"],
                    suggested_action_key="",
                )
            ],
        ),
    )


def _build_client(
    tmp_path: Path,
    caller_token: ValidatedToken,
    enabled: bool,
    fail_status: int,
    recorded_turns: list[list[ConversationTurn]] | None = None,
) -> tuple[TestClient, Session]:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'router_test.db'}")
    User.__table__.create(bind=engine, checkfirst=True)
    CreditAccount.__table__.create(bind=engine, checkfirst=True)
    IssuedCard.__table__.create(bind=engine, checkfirst=True)
    Escalation.__table__.create(bind=engine, checkfirst=True)
    db: Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    app = FastAPI()
    app.include_router(agent_assist.router)

    def _override_db() -> Generator[Session, None, None]:
        yield db

    def _override_user() -> ValidatedToken:
        return caller_token

    def _strict_staff(
        user: Annotated[ValidatedToken, Depends(get_current_user)],
    ) -> ValidatedToken:
        if not is_support_staff(user):
            raise HTTPException(status_code=403, detail="Support staff access is required.")
        return user

    def _override_enabled() -> bool:
        return enabled

    def _override_config() -> AgentAssistRuntimeConfig:
        if not enabled:
            raise HTTPException(status_code=503, detail="Agent Assist is disabled.")
        return _runtime_config()

    def _override_client(
        config: Annotated[AgentAssistRuntimeConfig, Depends(agent_assist.get_enabled_runtime_config)],
    ) -> _StubCompanionClient:
        return _StubCompanionClient(fail_status, recorded_turns)

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user
    app.dependency_overrides[require_support_staff] = _strict_staff
    app.dependency_overrides[agent_assist.get_agent_assist_enabled] = _override_enabled
    app.dependency_overrides[agent_assist.get_enabled_runtime_config] = _override_config
    app.dependency_overrides[agent_assist.get_companion_client] = _override_client
    return TestClient(app), db


def _staff_token() -> ValidatedToken:
    return ValidatedToken(
        claims={"sub": "staff-1", "email": "sup@google.com", "email_verified": True}
    )


def _customer_token() -> ValidatedToken:
    return ValidatedToken(
        claims={"sub": "cust-1", "email": "cust@example.com", "email_verified": True}
    )


# Covers: PR334-SF6-337Nit7Nit8-RequireSupportStaffAnd403
@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/agent-assist/status", None),
        ("POST", "/agent-assist/sessions/start", {"customer_id": "cust-1"}),
        ("POST", "/agent-assist/sessions/utterance", {"conversation_name": CONV_NAME, "participant_name": EU_PART, "participant_role": "END_USER", "text": "hi"}),
        ("POST", "/agent-assist/sessions/poll", {"conversation_name": CONV_NAME, "end_user_participant": EU_PART, "human_agent_participant": HA_PART}),
        ("POST", "/agent-assist/sessions/complete", {"conversation_name": CONV_NAME}),
    ],
)
def test_all_five_endpoints_depend_on_require_support_staff_and_reject_non_staff(
    tmp_path: Path, method: str, path: str, body: dict[str, object] | None
) -> None:
    route_deps = {
        r.path: [d.call for d in r.dependant.dependencies]
        for r in agent_assist.router.routes
    }
    assert require_support_staff in route_deps[path]
    client, db = _build_client(tmp_path, _customer_token(), True, 200)
    try:
        resp = client.request(method, path, json=body)
        assert resp.status_code == 403
    finally:
        db.close()


# Covers: PR334-SF6-DisabledStatusAnd503
def test_disabled_flag_returns_false_on_status_and_503_on_sessions(tmp_path: Path) -> None:
    client, db = _build_client(tmp_path, _staff_token(), False, 200)
    try:
        assert client.get("/agent-assist/status").json() == {"enabled": False}
        assert client.post("/agent-assist/sessions/start", json={"customer_id": "c1"}).status_code == 503
        assert client.post("/agent-assist/sessions/complete", json={"conversation_name": CONV_NAME}).status_code == 503
    finally:
        db.close()


# Covers: PR334-337Nit9-EscalationOwnershipAndInputValidation
def test_start_validates_escalation_ownership_uuid_and_bounds(tmp_path: Path) -> None:
    client, db = _build_client(tmp_path, _staff_token(), True, 200)
    try:
        user = User(auth_provider_uid="firebase-uid-1", email="u@example.com")
        db.add(user)
        db.commit()
        esc = Escalation(room_name="r1", customer_id=str(user.id), reason="help", status="PENDING", transcript=[])
        db.add(esc)
        db.commit()

        assert client.post("/agent-assist/sessions/start", json={"customer_id": ""}).status_code == 422
        assert client.post("/agent-assist/sessions/start", json={"customer_id": "   "}).status_code == 400
        assert client.post("/agent-assist/sessions/start", json={"customer_id": "firebase-uid-1", "escalation_id": "not-a-uuid"}).status_code == 400
        assert client.post("/agent-assist/sessions/start", json={"customer_id": "other-cust", "escalation_id": str(esc.id), "transcript": [{"author": "user", "text": "hi"}]}).status_code == 400
        assert client.post("/agent-assist/sessions/start", json={"customer_id": "firebase-uid-1", "reason": "x" * 300}).status_code == 422
        ok_resp = client.post("/agent-assist/sessions/start", json={"customer_id": "firebase-uid-1", "escalation_id": str(esc.id)})
        assert ok_resp.status_code == 200
        assert ok_resp.json()["conversation_name"] == CONV_NAME
    finally:
        db.close()


# Covers: PR334-SF5-337Nit5-ResourceGuardsUtteranceParticipantsAndUpstreamStatus
def test_utterance_participants_resource_guards_and_upstream_error_mapping(
    tmp_path: Path,
) -> None:
    client, db = _build_client(tmp_path, _staff_token(), True, 200)
    try:
        assert client.post("/agent-assist/sessions/utterance", json={"conversation_name": "projects/evil/locations/global/conversations/c1", "participant_name": EU_PART, "participant_role": "END_USER", "text": "hi"}).status_code == 400
        assert client.post("/agent-assist/sessions/utterance", json={"conversation_name": CONV_NAME, "participant_name": EU_PART, "participant_role": "BOT", "text": "hi"}).status_code == 400
        assert client.post("/agent-assist/sessions/utterance", json={"conversation_name": CONV_NAME, "participant_name": EU_PART, "participant_role": "END_USER", "text": "   "}).status_code == 400
        assert client.post("/agent-assist/sessions/utterance", json={"conversation_name": CONV_NAME, "participant_name": EU_PART, "participant_role": "END_USER", "text": ""}).status_code == 422
        ok = client.post("/agent-assist/sessions/utterance", json={"conversation_name": CONV_NAME, "participant_name": EU_PART, "participant_role": "END_USER", "text": "hi", "end_user_participant": EU_PART, "human_agent_participant": HA_PART})
        assert ok.status_code == 200
        assert ok.json()["end_user_participant"] == EU_PART
        assert ok.json()["human_agent_participant"] == HA_PART
    finally:
        db.close()

    client_502, db_502 = _build_client(tmp_path, _staff_token(), True, 500)
    try:
        r502 = client_502.post("/agent-assist/sessions/complete", json={"conversation_name": CONV_NAME})
        assert r502.status_code == 502
        assert "complete conversation" in r502.json()["detail"]
    finally:
        db_502.close()

    client_503, db_503 = _build_client(tmp_path, _staff_token(), True, 503)
    try:
        r503 = client_503.post("/agent-assist/sessions/complete", json={"conversation_name": CONV_NAME})
        assert r503.status_code == 503
    finally:
        db_503.close()


# Covers: Issue337-Task5-GenericConfig500Detail
def test_get_enabled_runtime_config_returns_generic_500_and_logs_error_type(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger="routers.agent_assist")
    monkeypatch.setenv("ENABLE_AGENT_ASSIST", "true")
    monkeypatch.setenv("PROJECT_ID", "demo-proj")
    monkeypatch.setenv("AGENT_ASSIST_DIALOGFLOW_LOCATION", "global")
    monkeypatch.delenv("AGENT_ASSIST_CONVERSATION_PROFILE_ID", raising=False)
    monkeypatch.setenv("AGENT_ASSIST_PUBSUB_TOPIC_ID", "projects/demo-proj/topics/t1")
    monkeypatch.setenv("AGENT_ASSIST_PUBSUB_SUBSCRIPTION_ID", "projects/demo-proj/subscriptions/s1")
    monkeypatch.setenv("AGENT_ASSIST_SCENARIO_CONFIG_PATH", "/etc/secret/internal_scenario.json")

    with pytest.raises(HTTPException) as exc_info:
        agent_assist.get_enabled_runtime_config()

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Agent Assist is misconfigured."
    assert "/etc/secret/internal_scenario.json" not in str(exc_info.value.detail)
    assert "AGENT_ASSIST_CONVERSATION_PROFILE_ID" not in str(exc_info.value.detail)
    assert "error_type=ValueError" in caplog.text
    assert "/etc/secret/internal_scenario.json" not in caplog.text


# Covers: Issue337-Task5-CapTurnTextsBoundsKeysAndValues
def test_cap_turn_texts_allows_only_expected_keys_and_bounds_lengths() -> None:
    oversized_key: str = "k" * 200
    capped: list[dict[str, str]] = agent_assist._cap_turn_texts(
        [
            {
                "author": "user" + ("x" * 100),
                "text": "hello " + ("y" * 1500),
                "extra_field": "z" * 500,
                oversized_key: "secret",
            }
        ]
    )
    assert len(capped) == 1
    assert set(capped[0].keys()) == {"author", "text"}
    assert len(capped[0]["author"]) == 32
    assert len(capped[0]["text"]) == 1000


# Covers: Issue337-Task6-RealRequireSupportStaffInDeployedMode
def test_deployed_mode_runs_real_require_support_staff_overriding_only_get_current_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("K_SERVICE", "banking-service")
    monkeypatch.delenv("ENABLE_AGENT_ASSIST", raising=False)

    app = FastAPI()
    app.include_router(agent_assist.router)
    current_token: dict[str, ValidatedToken] = {"value": _customer_token()}
    app.dependency_overrides[get_current_user] = lambda: current_token["value"]
    client = TestClient(app)

    assert client.get("/agent-assist/status").status_code == 403
    assert (
        client.post(
            "/agent-assist/sessions/complete",
            json={"conversation_name": CONV_NAME},
        ).status_code
        == 403
    )

    current_token["value"] = ValidatedToken(
        claims={"sub": "staff-unverified", "email": "sup@google.com", "email_verified": False}
    )
    assert client.get("/agent-assist/status").status_code == 403

    current_token["value"] = _staff_token()
    status_resp = client.get("/agent-assist/status")
    assert status_resp.status_code == 200
    assert status_resp.json() == {"enabled": False}

    disabled_resp = client.post(
        "/agent-assist/sessions/complete",
        json={"conversation_name": CONV_NAME},
    )
    assert disabled_resp.status_code == 503
    assert disabled_resp.json()["detail"] == "Agent Assist is disabled."


# Covers: Issue337-ReviewFollowup-BackfillTranscriptSanitization
def test_start_sanitizes_client_and_db_backfill_transcripts_before_dialogflow(
    tmp_path: Path,
) -> None:
    recorded_turns: list[list[ConversationTurn]] = []
    client, db = _build_client(tmp_path, _staff_token(), True, 200, recorded_turns)
    try:
        esc = Escalation(
            room_name="r-backfill",
            customer_id="cust-backfill",
            reason="help",
            status="PENDING",
            transcript=[
                {"author": "user", "text": "my card number is 4111 1111"},
                {"author": "user", "text": "1111 1111 and cvv is 731"},
            ],
        )
        db.add(esc)
        db.commit()

        db_resp = client.post(
            "/agent-assist/sessions/start",
            json={"customer_id": "cust-backfill", "escalation_id": str(esc.id)},
        )
        assert db_resp.status_code == 200

        client_resp = client.post(
            "/agent-assist/sessions/start",
            json={
                "customer_id": "cust-backfill",
                "transcript": [
                    {"author": "user", "text": "4111, 1111, 1111, 1111"},
                    {"author": "agent", "text": "Thanks, my pin is one two three four"},
                ],
            },
        )
        assert client_resp.status_code == 200

        assert len(recorded_turns) == 2
        assert [(t.role, t.text) for t in recorded_turns[0]] == [
            ("END_USER", "my card number is [REDACTED-CARD]"),
            ("END_USER", "[REDACTED-CARD] and cvv is [REDACTED]"),
        ]
        assert [(t.role, t.text) for t in recorded_turns[1]] == [
            ("END_USER", "[REDACTED-CARD]"),
            ("HUMAN_AGENT", "Thanks, my pin is [REDACTED]"),
        ]
    finally:
        db.close()
