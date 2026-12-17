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

"""Stateless Agent Assist Companion Agent API router."""

from __future__ import annotations

import logging
import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from models.agent_assist import (
    AgentAssistCompleteRequest,
    AgentAssistCompleteResponse,
    AgentAssistPollRequest,
    AgentAssistRuntimeConfig,
    AgentAssistStartRequest,
    AgentAssistStatusResponse,
    AgentAssistUtteranceRequest,
    CompanionProactiveState,
    CompanionUpstreamError,
    ConversationTurn,
)
from models.authentication import ValidatedToken
from models.identity import User
from repositories.accounts import AccountsRepository
from repositories.credit_card import CreditCardRepository
from repositories.support import SupportRepository
from services.companion_client import (
    DialogflowCompanionClient,
    build_companion_client,
    build_crm_context_summary,
    normalize_act1_transcript_for_backfill,
    validate_dialogflow_resource_name,
)
from utils.agent_assist_config import is_agent_assist_enabled_from_env, load_agent_assist_config_from_env
from utils.auth import require_support_staff
from utils.ces_escalation_parser import sanitize_act1_transcript
from utils.database import get_db

router: APIRouter = APIRouter(prefix="/agent-assist", tags=["Agent Assist"])
LOGGER: logging.Logger = logging.getLogger(__name__)

_UUID_RE: re.Pattern[str] = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_ALLOWED_PARTICIPANT_ROLES: frozenset[str] = frozenset({"END_USER", "HUMAN_AGENT"})
_MAX_TURN_AUTHOR_CHARS: int = 32
_MAX_TURN_TEXT_CHARS: int = 1000
_TURN_FIELD_LIMITS: dict[str, int] = {
    "author": _MAX_TURN_AUTHOR_CHARS,
    "text": _MAX_TURN_TEXT_CHARS,
}


def get_agent_assist_enabled() -> bool:
    """Return whether Agent Assist is enabled from environment settings."""
    return is_agent_assist_enabled_from_env()


def get_enabled_runtime_config() -> AgentAssistRuntimeConfig:
    """Load and validate Agent Assist runtime configuration when enabled."""
    if not is_agent_assist_enabled_from_env():
        raise HTTPException(status_code=503, detail="Agent Assist is disabled.")
    try:
        return load_agent_assist_config_from_env(require_profile_id=True)
    except ValueError as exc:
        LOGGER.error(
            "Agent Assist runtime configuration failed error_type=%s",
            type(exc).__name__,
        )
        raise HTTPException(status_code=500, detail="Agent Assist is misconfigured.") from exc


def get_companion_client(
    config: Annotated[AgentAssistRuntimeConfig, Depends(get_enabled_runtime_config)],
) -> DialogflowCompanionClient:
    """Construct a DialogflowCompanionClient for the active runtime configuration."""
    return build_companion_client(config)


def _upstream_http_exception(exc: CompanionUpstreamError) -> HTTPException:
    status_code: int = 503 if exc.status_code in (429, 503, 504) else 502
    return HTTPException(status_code=status_code, detail=f"Agent Assist upstream request failed during {exc.action}.")


def _validate_resource(resource_name: str, config: AgentAssistRuntimeConfig, resource_type: str) -> str:
    try:
        return validate_dialogflow_resource_name(
            resource_name, config.env.project_id, config.env.dialogflow_location, resource_type
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validate_participant(participant_name: str, conversation_name: str, config: AgentAssistRuntimeConfig) -> str:
    validated: str = _validate_resource(participant_name, config, "participant")
    if not validated.startswith(f"{conversation_name}/participants/"):
        raise HTTPException(status_code=400, detail="participant_name must belong to conversation_name.")
    return validated


def _lookup_user(db: Session, customer_id: str) -> User | None:
    accounts_repo: AccountsRepository = AccountsRepository(db)
    return (
        accounts_repo.get_user_by_id(customer_id)
        if _UUID_RE.fullmatch(customer_id)
        else accounts_repo.get_user_by_auth_provider_uid(customer_id)
    )


def _escalation_belongs_to_customer(db: Session, escalation_customer_id: str, customer_id: str) -> bool:
    if escalation_customer_id == customer_id:
        return True
    user: User | None = _lookup_user(db, customer_id)
    if user is None:
        return False
    owned_ids: set[str] = {str(user.id)}
    if user.auth_provider_uid:
        owned_ids.add(str(user.auth_provider_uid))
    return escalation_customer_id in owned_ids


def _lookup_customer_crm_summary(db: Session, customer_id: str, reason: str) -> str:
    cleaned_id: str = customer_id.strip()
    user: User | None = _lookup_user(db, cleaned_id)
    full_name: str = f"{user.first_name or ''} {user.last_name or ''}".strip() if user else ""
    card_pair = CreditCardRepository(db).get_active_card_for_customer(cleaned_id)
    last_four: str = card_pair[0].last_four if card_pair is not None else ""
    status: str = str(card_pair[0].status or "") if card_pair is not None else ""
    return build_crm_context_summary(cleaned_id, full_name, last_four, status, reason)


def _cap_turn_texts(raw_turns: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {
            key: str(item[key])[:max_len]
            for key, max_len in _TURN_FIELD_LIMITS.items()
            if key in item
        }
        for item in raw_turns
    ]


def _resolve_transcript_turns(db: Session, payload: AgentAssistStartRequest, customer_id: str) -> list[ConversationTurn]:
    raw_turns: list[dict[str, str]] = _cap_turn_texts(list(payload.transcript))
    esc_id: str = payload.escalation_id.strip()
    if esc_id:
        if not _UUID_RE.fullmatch(esc_id):
            raise HTTPException(status_code=400, detail="escalation_id must be a valid UUID.")
        escalation = SupportRepository(db).get_by_id(esc_id)
        if escalation is not None:
            if not _escalation_belongs_to_customer(db, escalation.customer_id, customer_id):
                raise HTTPException(status_code=400, detail="escalation_id does not belong to customer_id.")
            if not raw_turns and isinstance(escalation.transcript, list):
                raw_turns = _cap_turn_texts(
                    [{str(k): str(v) for k, v in item.items()} for item in escalation.transcript if isinstance(item, dict)]
                )
    return normalize_act1_transcript_for_backfill(sanitize_act1_transcript(raw_turns))


@router.get("/status", response_model=AgentAssistStatusResponse)
def get_agent_assist_status(
    user: Annotated[ValidatedToken, Depends(require_support_staff)],
    enabled: Annotated[bool, Depends(get_agent_assist_enabled)],
) -> AgentAssistStatusResponse:
    """Return whether Agent Assist Companion Agent integration is enabled."""
    del user
    return AgentAssistStatusResponse(enabled=enabled)


@router.post("/sessions/start", response_model=CompanionProactiveState)
def start_agent_assist_session(
    payload: AgentAssistStartRequest,
    user: Annotated[ValidatedToken, Depends(require_support_staff)],
    db: Annotated[Session, Depends(get_db)],
    client: Annotated[DialogflowCompanionClient, Depends(get_companion_client)],
) -> CompanionProactiveState:
    """Create a Dialogflow conversation, ingest CRM and Act 1 context, and return state."""
    del user
    customer_id: str = payload.customer_id.strip()
    if not customer_id:
        raise HTTPException(status_code=400, detail="customer_id must not be empty.")
    prior_turns: list[ConversationTurn] = _resolve_transcript_turns(db, payload, customer_id)
    crm_summary: str = _lookup_customer_crm_summary(db, customer_id, payload.reason)
    try:
        return client.start_conversation(customer_id, crm_summary, prior_turns)
    except CompanionUpstreamError as exc:
        raise _upstream_http_exception(exc) from exc


@router.post("/sessions/utterance", response_model=CompanionProactiveState)
def send_agent_assist_utterance(
    payload: AgentAssistUtteranceRequest,
    user: Annotated[ValidatedToken, Depends(require_support_staff)],
    config: Annotated[AgentAssistRuntimeConfig, Depends(get_enabled_runtime_config)],
    client: Annotated[DialogflowCompanionClient, Depends(get_companion_client)],
) -> CompanionProactiveState:
    """Send one live utterance to Dialogflow and return merge-safe participant state."""
    del user
    conv_name: str = _validate_resource(payload.conversation_name, config, "conversation")
    part_name: str = _validate_participant(payload.participant_name, conv_name, config)
    role: str = payload.participant_role.strip()
    if role not in _ALLOWED_PARTICIPANT_ROLES:
        raise HTTPException(status_code=400, detail="participant_role must be END_USER or HUMAN_AGENT.")
    text: str = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text must not be empty.")
    raw_eu: str = payload.end_user_participant.strip()
    raw_ha: str = payload.human_agent_participant.strip()
    eu_part: str = _validate_participant(raw_eu, conv_name, config) if raw_eu else (part_name if role == "END_USER" else "")
    ha_part: str = _validate_participant(raw_ha, conv_name, config) if raw_ha else (part_name if role == "HUMAN_AGENT" else "")
    try:
        cards, reply, msg_ids = client.send_participant_message(conv_name, role, part_name, text)
    except CompanionUpstreamError as exc:
        raise _upstream_http_exception(exc) from exc
    return CompanionProactiveState(
        conversation_name=conv_name,
        end_user_participant=eu_part,
        human_agent_participant=ha_part,
        guidance_cards=cards,
        suggested_reply=reply,
        pubsub_message_ids=msg_ids,
    )


@router.post("/sessions/poll", response_model=CompanionProactiveState)
def poll_agent_assist_session(
    payload: AgentAssistPollRequest,
    user: Annotated[ValidatedToken, Depends(require_support_staff)],
    config: Annotated[AgentAssistRuntimeConfig, Depends(get_enabled_runtime_config)],
    client: Annotated[DialogflowCompanionClient, Depends(get_companion_client)],
) -> CompanionProactiveState:
    """Poll Pub/Sub for asynchronous Companion Agent guidance for one conversation."""
    del user
    conv_name: str = _validate_resource(payload.conversation_name, config, "conversation")
    end_user: str = _validate_participant(payload.end_user_participant, conv_name, config)
    human_agent: str = _validate_participant(payload.human_agent_participant, conv_name, config)
    try:
        cards, reply, msg_ids = client.poll_pubsub_events(conv_name)
    except CompanionUpstreamError as exc:
        raise _upstream_http_exception(exc) from exc
    return CompanionProactiveState(
        conversation_name=conv_name,
        end_user_participant=end_user,
        human_agent_participant=human_agent,
        guidance_cards=cards,
        suggested_reply=reply,
        pubsub_message_ids=msg_ids,
    )


@router.post("/sessions/complete", response_model=AgentAssistCompleteResponse)
def complete_agent_assist_session(
    payload: AgentAssistCompleteRequest,
    user: Annotated[ValidatedToken, Depends(require_support_staff)],
    config: Annotated[AgentAssistRuntimeConfig, Depends(get_enabled_runtime_config)],
    client: Annotated[DialogflowCompanionClient, Depends(get_companion_client)],
) -> AgentAssistCompleteResponse:
    """Complete a Dialogflow Companion Agent conversation."""
    del user
    conv_name: str = _validate_resource(payload.conversation_name, config, "conversation")
    try:
        status: str = client.complete_conversation(conv_name)
    except CompanionUpstreamError as exc:
        raise _upstream_http_exception(exc) from exc
    return AgentAssistCompleteResponse(conversation_name=conv_name, status=status)
