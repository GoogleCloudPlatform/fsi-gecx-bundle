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

import uuid

import pytest
from fastapi import status
from httpx import AsyncClient, ASGITransport
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from main import app
import utils.auth as auth
from utils.auth import PROJECT_ID, get_current_user, is_support_staff
from utils.database import Base, get_db
from models.authentication import ValidatedToken
from models.identity import User
from models.support import Escalation

# In-memory SQLite with StaticPool for thread-safe session sharing
TEST_DATABASE_URL = "sqlite:///:memory:"
test_engine = create_engine(
    TEST_DATABASE_URL, 
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

@pytest.fixture(name="db_session", autouse=True)
def fixture_db_session():
    # Create tables
    Base.metadata.create_all(bind=test_engine)
    db = TestingSessionLocal()
    
    # Override FastAPI get_db dependency
    def override_get_db():
        try:
            yield db
        finally:
            pass
            
    app.dependency_overrides[get_db] = override_get_db
    
    try:
        yield db
    finally:
        db.close()
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=test_engine)

@pytest.fixture
async def async_client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client

@pytest.mark.asyncio
async def test_list_pending_escalations_empty(async_client):
    """Verify list escalations returns an empty array when none exist."""
    response = await async_client.get("/support/escalations")
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == []

@pytest.mark.asyncio
async def test_list_pending_escalations_success(async_client, db_session):
    """Verify list escalations returns correct pending rows in order."""
    esc1 = Escalation(
        room_name="room-test-1",
        customer_id="cust-1",
        reason="Limit Dispute",
        status="PENDING",
        transcript=[{"author": "user", "text": "hello"}]
    )
    esc2 = Escalation(
        room_name="room-test-2",
        customer_id="cust-2",
        reason="Fraud Lock",
        status="PENDING",
        transcript=[]
    )
    # This one should be ignored since status is already ACCEPTED
    esc3 = Escalation(
        room_name="room-test-3",
        customer_id="cust-3",
        reason="Other",
        status="ACCEPTED",
        transcript=[]
    )
    db_session.add_all([esc1, esc2, esc3])
    db_session.commit()

    response = await async_client.get("/support/escalations")
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert len(data) == 2
    # Ordered desc by creation, so esc2 should be first
    assert data[0]["room_name"] == "room-test-2"
    assert data[1]["room_name"] == "room-test-1"
    assert data[1]["transcript"] == [{"author": "user", "text": "hello"}]
    assert data[1]["proposal"] is None


@pytest.mark.asyncio
async def test_staff_list_includes_the_proposal_handoff_summary(async_client, db_session):
    proposal_id = uuid.uuid4()
    handoff = {
        "proposal_id": str(proposal_id),
        "action_type": "ADJUST_CREDIT_LIMIT",
        "status_before": "PRESENTED",
        "status": "INVALIDATED",
        "disposition": "INVALIDATED",
        "reason_code": "ESCALATED_TO_HUMAN",
        "customer_safe_summary": "Raise your limit from $5,000.00 to $6,000.00.",
    }
    db_session.add(
        Escalation(
            room_name="room-offer",
            customer_id="cust-1",
            status="PENDING",
            proposal_id=proposal_id,
            proposal_handoff=handoff,
        )
    )
    db_session.commit()

    response = await async_client.get("/support/escalations")

    assert response.status_code == status.HTTP_200_OK
    assert response.json()[0]["proposal"] == handoff


async def test_escalate_refuses_a_pending_room_owned_by_another_customer(
    async_client, db_session, deployed, act_as, escalation
):
    act_as(VOICE_AGENT_SA)

    response = await async_client.post(
        "/support/escalate",
        json={"room_name": escalation.room_name, "customer_id": CUSTOMER_B_UID, "reason": "x"},
    )

    assert response.status_code == status.HTTP_409_CONFLICT
    assert db_session.query(Escalation).count() == 1

@pytest.mark.asyncio
async def test_get_agent_token_success(async_client, db_session):
    """Verify supervisor token generation and DB state updates to ACCEPTED."""
    esc = Escalation(
        room_name="room-test-1",
        customer_id="cust-1",
        reason="Supervisor Takeover",
        status="PENDING",
        transcript=[]
    )
    db_session.add(esc)
    db_session.commit()

    # Pass mock auth bearer token
    headers = {"Authorization": "Bearer supervisor_agent"}
    response = await async_client.post("/support/token?room_name=room-test-1", headers=headers)
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert "token" in data
    assert data["room_name"] == "room-test-1"
    
    # Assert database state updated
    db_session.refresh(esc)
    assert esc.status == "ACCEPTED"
    assert esc.assigned_to == "supervisor_agent@example.com"

@pytest.mark.asyncio
async def test_get_agent_token_not_found(async_client):
    """Verify requesting token for non-existent room returns 404."""
    headers = {"Authorization": "Bearer supervisor_agent"}
    response = await async_client.post("/support/token?room_name=room-non-existent", headers=headers)
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["detail"] == "No active or pending escalation found for this room."


# --- Authorization (deployed mode) ---------------------------------------

CUSTOMER_A_UID = "firebase-uid-customer-a"
CUSTOMER_B_UID = "firebase-uid-customer-b"
STAFF = ValidatedToken(
    claims={"sub": "staff-uid", "email": "support.agent@google.com", "email_verified": True}
)
VOICE_AGENT_SA = ValidatedToken(
    claims={
        "sub": "voice-agent-sa-id",
        "email": f"voice-agent-sa@{PROJECT_ID}.iam.gserviceaccount.com",
    }
)
CUSTOMER_A = ValidatedToken(claims={"sub": CUSTOMER_A_UID, "email": "a@gmail.com"})
CUSTOMER_B = ValidatedToken(claims={"sub": CUSTOMER_B_UID, "email": "b@gmail.com"})


@pytest.fixture
def deployed(monkeypatch):
    """Run as Cloud Run does, so the local-development relaxation is off."""
    monkeypatch.setenv("K_SERVICE", "banking-service")


@pytest.fixture
def act_as():
    previous = app.dependency_overrides.get(get_current_user)

    def _act_as(token: ValidatedToken):
        app.dependency_overrides[get_current_user] = lambda: token

    yield _act_as
    if previous is None:
        app.dependency_overrides.pop(get_current_user, None)
    else:
        app.dependency_overrides[get_current_user] = previous


@pytest.fixture
def customers(db_session):
    users = {
        uid: User(auth_provider_uid=uid, email=f"{uid}@gmail.com")
        for uid in (CUSTOMER_A_UID, CUSTOMER_B_UID)
    }
    db_session.add_all(users.values())
    db_session.commit()
    return users


@pytest.fixture
def escalation(db_session):
    esc = Escalation(
        room_name=f"room-{CUSTOMER_A_UID}",
        customer_id=CUSTOMER_A_UID,
        reason="Supervisor Takeover",
        status="PENDING",
        transcript=[{"author": "user", "text": "original"}],
    )
    db_session.add(esc)
    db_session.commit()
    return esc


def _staff_only_requests(esc: Escalation) -> list[tuple[str, str, dict | None]]:
    return [
        ("GET", "/support/escalations", None),
        ("POST", f"/support/token?room_name={esc.room_name}", None),
        ("POST", f"/support/escalations/{esc.id}/complete", None),
        (
            "POST",
            "/support/escalate",
            {
                "room_name": "room-other",
                "customer_id": CUSTOMER_B_UID,
                "reason": "overwrite",
                "transcript": [],
                "escalation_id": str(esc.id),
            },
        ),
        (
            "POST",
            "/support/escalate",
            {"room_name": "room-new", "customer_id": CUSTOMER_B_UID, "reason": "new"},
        ),
    ]


@pytest.mark.parametrize(
    "request_index",
    range(5),
    ids=["list", "token", "complete", "escalate_update", "escalate_create"],
)
async def test_customer_is_forbidden_from_staff_routes(
    async_client, db_session, deployed, act_as, escalation, request_index
):
    act_as(CUSTOMER_A)
    method, url, body = _staff_only_requests(escalation)[request_index]

    response = await async_client.request(method, url, json=body)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    db_session.refresh(escalation)
    assert escalation.status == "PENDING"
    assert escalation.assigned_to is None
    assert escalation.transcript == [{"author": "user", "text": "original"}]
    assert db_session.query(Escalation).count() == 1


async def test_staff_can_list_take_over_and_complete(
    async_client, db_session, deployed, act_as, escalation
):
    act_as(STAFF)

    listed = await async_client.get("/support/escalations")
    assert listed.status_code == status.HTTP_200_OK
    assert [row["id"] for row in listed.json()] == [escalation.id]

    token = await async_client.post(f"/support/token?room_name={escalation.room_name}")
    assert token.status_code == status.HTTP_200_OK
    assert token.json()["escalation_id"] == escalation.id

    completed = await async_client.post(f"/support/escalations/{escalation.id}/complete")
    assert completed.status_code == status.HTTP_200_OK
    db_session.refresh(escalation)
    assert escalation.status == "COMPLETED"
    assert escalation.assigned_to == "support.agent@google.com"


@pytest.mark.parametrize("identity", [STAFF, VOICE_AGENT_SA], ids=["staff", "voice_agent_sa"])
async def test_staff_identities_can_escalate_and_abandon(
    async_client, db_session, deployed, act_as, identity
):
    act_as(identity)
    payload = {"room_name": "room-x", "customer_id": CUSTOMER_A_UID, "reason": "handoff"}

    created = await async_client.post("/support/escalate", json=payload)
    assert created.status_code == status.HTTP_200_OK
    escalation_id = created.json()["escalation_id"]

    updated = await async_client.post(
        "/support/escalate",
        json={**payload, "escalation_id": escalation_id, "transcript": [{"author": "user", "text": "hi"}]},
    )
    assert updated.status_code == status.HTTP_200_OK

    abandoned = await async_client.post(f"/support/escalations/{escalation_id}/abandon")
    assert abandoned.status_code == status.HTTP_200_OK
    stored = db_session.get(Escalation, escalation_id)
    assert stored.status == "ABANDONED"
    assert stored.transcript == [{"author": "user", "text": "hi"}]


def _owner_reference(customers, stored_as: str) -> str:
    user = customers[CUSTOMER_A_UID]
    return CUSTOMER_A_UID if stored_as == "auth_uid" else str(user.id)


@pytest.mark.parametrize("stored_as", ["auth_uid", "user_uuid"])
async def test_customer_can_abandon_own_escalation(
    async_client, db_session, deployed, act_as, customers, escalation, stored_as
):
    escalation.customer_id = _owner_reference(customers, stored_as)
    db_session.commit()
    act_as(CUSTOMER_A)

    response = await async_client.post(f"/support/escalations/{escalation.id}/abandon")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"status": "SUCCESS", "escalation_id": escalation.id}
    db_session.refresh(escalation)
    assert escalation.status == "ABANDONED"


@pytest.mark.parametrize("stored_as", ["auth_uid", "user_uuid"])
async def test_customer_cannot_abandon_another_customers_escalation(
    async_client, db_session, deployed, act_as, customers, escalation, stored_as
):
    escalation.customer_id = _owner_reference(customers, stored_as)
    db_session.commit()
    act_as(CUSTOMER_B)

    response = await async_client.post(f"/support/escalations/{escalation.id}/abandon")
    missing = await async_client.post(f"/support/escalations/{uuid.uuid4()}/abandon")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json() == missing.json()
    db_session.refresh(escalation)
    assert escalation.status == "PENDING"


async def test_customer_without_user_record_cannot_abandon_by_uuid(
    async_client, db_session, deployed, act_as, customers, escalation
):
    escalation.customer_id = str(customers[CUSTOMER_A_UID].id)
    db_session.commit()
    act_as(ValidatedToken(claims={"sub": "unregistered-uid", "email": "c@gmail.com"}))

    response = await async_client.post(f"/support/escalations/{escalation.id}/abandon")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    db_session.refresh(escalation)
    assert escalation.status == "PENDING"


@pytest.mark.parametrize(
    "claims",
    [{"email": "c@gmail.com"}, {"sub": "", "email": "c@gmail.com"}],
    ids=["no_sub", "empty_sub"],
)
async def test_caller_without_uid_cannot_abandon(
    async_client, db_session, deployed, act_as, escalation, claims
):
    escalation.customer_id = ""
    db_session.commit()
    act_as(ValidatedToken(claims=claims))

    response = await async_client.post(f"/support/escalations/{escalation.id}/abandon")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    db_session.refresh(escalation)
    assert escalation.status == "PENDING"


CES_AGENT_EMAIL = "service-123@gcp-sa-ces.iam.gserviceaccount.com"


@pytest.mark.parametrize(
    "claims",
    [
        {"email": "x@google.com.evil.test", "email_verified": True},
        {"email": "x@notgoogle.com", "email_verified": True},
        {"email": "x@novahorizon.com", "email_verified": True},
        {"email_verified": True},
        {"email": CES_AGENT_EMAIL, "email_verified": True},
        {"email": "x@google.com", "email_verified": False},
        {"email": "x@google.com"},
        {"email": "underwriter@nova.horizon"},
    ],
    ids=[
        "suffix_lookalike",
        "prefix_lookalike",
        "removed_domain",
        "no_email",
        "ces_service_agent",
        "unverified_staff_domain",
        "missing_verified_claim",
        "local_only_profile",
    ],
)
async def test_non_staff_identities_are_forbidden(
    async_client, deployed, act_as, monkeypatch, claims
):
    monkeypatch.setenv("CES_SERVICE_AGENT_EMAIL", CES_AGENT_EMAIL)
    act_as(ValidatedToken(claims={"sub": "caller", **claims}))

    response = await async_client.get("/support/escalations")

    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.parametrize(
    "email", ["Support.Agent@GOOGLE.COM", "agent@altostrat.com", "agent@gcp.solutions"]
)
async def test_verified_staff_domains_are_accepted(async_client, deployed, act_as, email):
    act_as(ValidatedToken(claims={"sub": "staff", "email": email, "email_verified": True}))

    response = await async_client.get("/support/escalations")

    assert response.status_code == status.HTTP_200_OK


def test_staff_domain_configuration_is_normalized():
    assert auth._parse_email_domains(" Google.com, ,ALTOSTRAT.com,") == frozenset(
        {"google.com", "altostrat.com"}
    )


def test_local_support_profile_is_only_staff_when_running_locally(monkeypatch):
    token = ValidatedToken(claims={"email": "underwriter@nova.horizon"})

    monkeypatch.delenv("K_SERVICE", raising=False)
    assert is_support_staff(token) is True
    monkeypatch.setenv("K_SERVICE", "banking-service")
    assert is_support_staff(token) is False


@pytest.mark.parametrize("verified", [True, False, None])
def test_firebase_validation_preserves_email_verified(monkeypatch, verified):
    decoded = {"uid": "uid-1", "aud": "proj", "email": "a@google.com", "exp": 1}
    if verified is not None:
        decoded["email_verified"] = verified
    monkeypatch.setattr(auth.firebase_auth, "verify_id_token", lambda _token: decoded)

    claims = auth.validate_firebase_token("token").claims

    assert claims["email_verified"] is (verified is True)
