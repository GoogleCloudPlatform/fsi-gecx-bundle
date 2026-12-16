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

import asyncio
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
    ConversationTurn,
)
from models.authentication import ValidatedToken
from models.identity import User
from repositories.accounts import AccountsRepository
from repositories.credit_card import CreditCardRepository
from repositories.support import SupportRepository
from services.companion_client import (
    DialogflowCompanionClient,
    build_crm_context_summary,
    normalize_act1_transcript_for_backfill,
    validate_dialogflow_resource_name,
)
from utils.agent_assist_config import (
    is_agent_assist_enabled_from_env,
    load_agent_assist_config_from_env,
)
from utils.auth import get_current_user, has_admin_access
from utils.database import get_db
from utils.env import is_running_locally

router: APIRouter = APIRouter(prefix="/agent-assist", tags=["Agent Assist"])

_UUID_RE: re.Pattern[str] = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_ALLOWED_PARTICIPANT_ROLES: frozenset[str] = frozenset({"END_USER", "HUMAN_AGENT"})


def _require_supervisor(user: ValidatedToken) -> None:
    if not (has_admin_access(user) or is_running_locally()):
        raise HTTPException(
            status_code=403, detail="Supervisor access is required for Agent Assist."
        )


def _load_enabled_runtime_config() -> AgentAssistRuntimeConfig:
    if not is_agent_assist_enabled_from_env():
        raise HTTPException(status_code=503, detail="Agent Assist is disabled.")
    try:
        return load_agent_assist_config_from_env(require_profile_id=True)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _validate_resource(
    resource_name: str, config: AgentAssistRuntimeConfig, resource_type: str
) -> str:
    try:
        return validate_dialogflow_resource_name(resource_name, config.env.project_id, config.env.dialogflow_location, resource_type)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validate_participant(participant_name: str, conversation_name: str, config: AgentAssistRuntimeConfig) -> str:
    validated: str = _validate_resource(participant_name, config, "participant")
    if not validated.startswith(f"{conversation_name}/participants/"):
        raise HTTPException(status_code=400, detail="participant_name must belong to conversation_name.")
    return validated


def _lookup_customer_crm_summary(db: Session, customer_id: str, reason: str) -> str:
    cleaned_id: str = customer_id.strip()
    accounts_repo: AccountsRepository = AccountsRepository(db)
    user: User | None = (
        accounts_repo.get_user_by_id(cleaned_id)
        if _UUID_RE.fullmatch(cleaned_id)
        else accounts_repo.get_user_by_auth_provider_uid(cleaned_id)
    )
    full_name: str = f"{user.first_name or ''} {user.last_name or ''}".strip() if user else ""
    card_pair = CreditCardRepository(db).get_active_card_for_customer(cleaned_id)
    last_four: str = card_pair[0].last_four if card_pair is not None else ""
    status: str = str(card_pair[0].status or "") if card_pair is not None else ""
    return build_crm_context_summary(cleaned_id, full_name, last_four, status, reason)


def _resolve_transcript_turns(
    db: Session, payload: AgentAssistStartRequest
) -> list[ConversationTurn]:
    raw_turns: list[dict[str, str]] = list(payload.transcript)
    esc_id: str = payload.escalation_id.strip()
    if not raw_turns and esc_id and _UUID_RE.fullmatch(esc_id):
        escalation = SupportRepository(db).get_by_id(esc_id)
        if escalation is not None and isinstance(escalation.transcript, list):
            raw_turns = [
                {str(k): str(v) for k, v in item.items()}
                for item in escalation.transcript
                if isinstance(item, dict)
            ]
    return normalize_act1_transcript_for_backfill(raw_turns)


@router.get("/status", response_model=AgentAssistStatusResponse)
def get_agent_assist_status(
    user: Annotated[ValidatedToken, Depends(get_current_user)],
) -> AgentAssistStatusResponse:
    """Return whether Agent Assist Companion Agent integration is enabled."""
    _require_supervisor(user)
    return AgentAssistStatusResponse(enabled=is_agent_assist_enabled_from_env())


@router.post("/sessions/start", response_model=CompanionProactiveState)
async def start_agent_assist_session(
    payload: AgentAssistStartRequest,
    user: Annotated[ValidatedToken, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CompanionProactiveState:
    """Create a Dialogflow conversation, ingest CRM and Act 1 context, and return state."""
    _require_supervisor(user)
    config: AgentAssistRuntimeConfig = _load_enabled_runtime_config()
    customer_id: str = payload.customer_id.strip()
    if not customer_id:
        raise HTTPException(status_code=400, detail="customer_id must not be empty.")
    crm_summary: str = _lookup_customer_crm_summary(db, customer_id, payload.reason)
    prior_turns: list[ConversationTurn] = _resolve_transcript_turns(db, payload)
    client: DialogflowCompanionClient = DialogflowCompanionClient(config)
    return await asyncio.to_thread(client.start_conversation, customer_id, crm_summary, prior_turns)


@router.post("/sessions/utterance", response_model=CompanionProactiveState)
async def send_agent_assist_utterance(
    payload: AgentAssistUtteranceRequest,
    user: Annotated[ValidatedToken, Depends(get_current_user)],
) -> CompanionProactiveState:
    """Send one live utterance to Dialogflow analyzeContent and poll Pub/Sub events."""
    _require_supervisor(user)
    config: AgentAssistRuntimeConfig = _load_enabled_runtime_config()
    conv_name: str = _validate_resource(payload.conversation_name, config, "conversation")
    part_name: str = _validate_participant(payload.participant_name, conv_name, config)
    role: str = payload.participant_role.strip()
    if role not in _ALLOWED_PARTICIPANT_ROLES:
        raise HTTPException(status_code=400, detail="participant_role must be END_USER or HUMAN_AGENT.")
    text: str = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text must not be empty.")
    client: DialogflowCompanionClient = DialogflowCompanionClient(config)
    cards, reply, msg_ids = await asyncio.to_thread(client.send_participant_message, conv_name, role, part_name, text)
    return CompanionProactiveState(
        conversation_name=conv_name,
        end_user_participant=part_name if role == "END_USER" else "",
        human_agent_participant=part_name if role == "HUMAN_AGENT" else "",
        guidance_cards=cards,
        suggested_reply=reply,
        pubsub_message_ids=msg_ids,
    )


@router.post("/sessions/poll", response_model=CompanionProactiveState)
async def poll_agent_assist_session(
    payload: AgentAssistPollRequest,
    user: Annotated[ValidatedToken, Depends(get_current_user)],
) -> CompanionProactiveState:
    """Poll Pub/Sub for asynchronous Companion Agent guidance for one conversation."""
    _require_supervisor(user)
    config: AgentAssistRuntimeConfig = _load_enabled_runtime_config()
    conv_name: str = _validate_resource(payload.conversation_name, config, "conversation")
    end_user: str = _validate_participant(payload.end_user_participant, conv_name, config)
    human_agent: str = _validate_participant(payload.human_agent_participant, conv_name, config)
    client: DialogflowCompanionClient = DialogflowCompanionClient(config)
    cards, reply, msg_ids = await asyncio.to_thread(client.poll_pubsub_events, conv_name)
    return CompanionProactiveState(
        conversation_name=conv_name,
        end_user_participant=end_user,
        human_agent_participant=human_agent,
        guidance_cards=cards,
        suggested_reply=reply,
        pubsub_message_ids=msg_ids,
    )


@router.post("/sessions/complete", response_model=AgentAssistCompleteResponse)
async def complete_agent_assist_session(
    payload: AgentAssistCompleteRequest,
    user: Annotated[ValidatedToken, Depends(get_current_user)],
) -> AgentAssistCompleteResponse:
    """Complete a Dialogflow Companion Agent conversation."""
    _require_supervisor(user)
    config: AgentAssistRuntimeConfig = _load_enabled_runtime_config()
    conv_name: str = _validate_resource(payload.conversation_name, config, "conversation")
    client: DialogflowCompanionClient = DialogflowCompanionClient(config)
    status: str = await asyncio.to_thread(client.complete_conversation, conv_name)
    return AgentAssistCompleteResponse(conversation_name=conv_name, status=status)
