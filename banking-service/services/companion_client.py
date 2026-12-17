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

"""Stateless Dialogflow Companion Agent client and Pub/Sub poller."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import logging
import threading
import time
from typing import Protocol

import google.auth
from google.auth.credentials import Credentials
from google.auth.transport.requests import AuthorizedSession
import requests

from models.agent_assist import (
    AgentAssistRuntimeConfig,
    CompanionGuidanceCard,
    CompanionProactiveState,
    CompanionUpstreamError,
    ConversationTurn,
)
from utils.companion_parser import (
    build_batch_create_message_requests,
    build_crm_context_summary,
    dialogflow_api_host,
    normalize_act1_transcript_for_backfill,
    parse_pubsub_companion_payload,
    partition_pubsub_entries,
    validate_dialogflow_resource_name,
)

__all__ = [
    "DEFAULT_HTTP_TIMEOUT_SECONDS",
    "DialogflowCompanionClient",
    "build_batch_create_message_requests",
    "build_companion_client",
    "build_crm_context_summary",
    "dialogflow_api_host",
    "get_default_credentials",
    "get_thread_authorized_session",
    "normalize_act1_transcript_for_backfill",
    "parse_pubsub_companion_payload",
    "validate_dialogflow_resource_name",
]

CLOUD_PLATFORM_SCOPE: str = "https://www.googleapis.com/auth/cloud-platform"
DEFAULT_HTTP_TIMEOUT_SECONDS: float = 15.0
LOGGER: logging.Logger = logging.getLogger(__name__)
_THREAD_LOCAL: threading.local = threading.local()


class _HttpResponse(Protocol):
    status_code: int
    text: str

    def json(self) -> object: ...


class _HttpSession(Protocol):
    def post(
        self, url: str, *, headers: dict[str, str], json: dict[str, object], timeout: float
    ) -> _HttpResponse: ...


@lru_cache(maxsize=1)
def get_default_credentials() -> Credentials:
    """Load and cache GCP application-default credentials once per process."""
    credentials: Credentials
    credentials, _ = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
    return credentials


def get_thread_authorized_session() -> AuthorizedSession:
    """Return a per-thread AuthorizedSession backed by shared cached credentials."""
    existing: object = getattr(_THREAD_LOCAL, "session", None)
    if isinstance(existing, AuthorizedSession):
        return existing
    created: AuthorizedSession = AuthorizedSession(get_default_credentials())
    _THREAD_LOCAL.session = created
    return created


class DialogflowCompanionClient:
    """Stateless REST client for Dialogflow Companion Agent and Pub/Sub guidance."""

    def __init__(self, runtime_config: AgentAssistRuntimeConfig, session: _HttpSession) -> None:
        self.runtime_config: AgentAssistRuntimeConfig = runtime_config
        self._session: _HttpSession = session
        host: str = dialogflow_api_host(runtime_config.env.dialogflow_location)
        self._base_url: str = f"https://{host}/v2beta1"
        self._headers: dict[str, str] = {"x-goog-user-project": runtime_config.env.project_id}

    def _raise_for_http_error(self, action: str, response: _HttpResponse) -> None:
        if response.status_code >= 400:
            LOGGER.error("Agent Assist %s failed status=%s", action, response.status_code)
            raise CompanionUpstreamError(action=action, status_code=response.status_code)

    def _post_raw(
        self, url: str, headers: dict[str, str], payload: dict[str, object], action: str, timeout: float
    ) -> _HttpResponse:
        try:
            return self._session.post(url, headers=headers, json=payload, timeout=timeout)
        except requests.RequestException as exc:
            LOGGER.error("Agent Assist %s transport error error_type=%s", action, type(exc).__name__)
            raise CompanionUpstreamError(action=action, status_code=503) from exc

    def _post_json(self, url: str, payload: dict[str, object], action: str) -> dict[str, object]:
        response: _HttpResponse = self._post_raw(url, self._headers, payload, action, DEFAULT_HTTP_TIMEOUT_SECONDS)
        self._raise_for_http_error(action, response)
        parsed: object = response.json()
        return parsed if isinstance(parsed, dict) else {}

    def _create_participant(self, conversation_name: str, role: str) -> str:
        action: str = f"create {role} participant"
        data: dict[str, object] = self._post_json(f"{self._base_url}/{conversation_name}/participants", {"role": role}, action)
        name: str = str(data.get("name") or "").strip()
        if not name:
            raise CompanionUpstreamError(action=action, status_code=502)
        return name

    def _context_ref(self, content: str) -> dict[str, object]:
        return {"contextContents": [{"content": content, "contentFormat": "PLAIN_TEXT"}], "updateMode": "APPEND", "languageCode": "en-US"}

    def _ingest_crm_context(self, conversation_name: str, customer_id: str, crm_summary: str) -> None:
        payload: dict[str, object] = {
            "contextReferences": {"customer_id": self._context_ref(customer_id), "crm_summary": self._context_ref(crm_summary)}
        }
        self._post_json(f"{self._base_url}/{conversation_name}:ingestContextReferences", payload, "ingestContextReferences")

    def _batch_create_messages(
        self, conversation_name: str, end_user_participant: str, human_agent_participant: str, turns: list[ConversationTurn]
    ) -> None:
        base_time: datetime = datetime.now(timezone.utc) - timedelta(seconds=len(turns) + 2)
        reqs: list[dict[str, object]] = build_batch_create_message_requests(
            conversation_name, end_user_participant, human_agent_participant, turns, base_time
        )
        self._post_json(f"{self._base_url}/{conversation_name}/messages:batchCreate", {"requests": reqs}, "messages:batchCreate")

    def _analyze_text(self, participant_name: str, text: str) -> None:
        self._post_json(
            f"{self._base_url}/{participant_name}:analyzeContent",
            {"textInput": {"text": text, "languageCode": "en-US"}},
            "analyzeContent",
        )

    def _nack_messages(self, ack_ids: list[str]) -> None:
        if not ack_ids:
            return
        sub: str = self.runtime_config.env.pubsub_subscription_id
        action: str = "Pub/Sub modifyAckDeadline"
        try:
            resp: _HttpResponse = self._post_raw(
                f"https://pubsub.googleapis.com/v1/{sub}:modifyAckDeadline",
                self._headers,
                {"ackIds": ack_ids, "ackDeadlineSeconds": 0},
                action,
                DEFAULT_HTTP_TIMEOUT_SECONDS,
            )
        except CompanionUpstreamError as exc:
            LOGGER.warning("Agent Assist %s failed status=%s", exc.action, exc.status_code)
            return
        if resp.status_code >= 400:
            LOGGER.warning("Agent Assist %s failed status=%s", action, resp.status_code)

    def _poll_pubsub_batch(
        self, conversation_name: str, defer_nack: list[str] | None, poll_timeout_seconds: int
    ) -> tuple[list[CompanionGuidanceCard], str, list[str]]:
        sub: str = self.runtime_config.env.pubsub_subscription_id
        headers: dict[str, str] = {**self._headers, "X-Server-Timeout": str(poll_timeout_seconds)}
        resp: _HttpResponse = self._post_raw(
            f"https://pubsub.googleapis.com/v1/{sub}:pull", headers, {"maxMessages": 20}, "Pub/Sub pull", float(poll_timeout_seconds) + 5.0
        )
        if resp.status_code == 504:
            return [], "", []
        self._raise_for_http_error("Pub/Sub pull", resp)
        parsed: object = resp.json()
        raw_messages: object = parsed.get("receivedMessages") if isinstance(parsed, dict) else None
        if not isinstance(raw_messages, list):
            return [], "", []
        ack_ids, nack_ids, matched = partition_pubsub_entries(raw_messages, conversation_name)
        cards: list[CompanionGuidanceCard] = []
        suggested_reply: str = ""
        message_ids: list[str] = []
        for msg_id, payload_dict in matched:
            if msg_id:
                message_ids.append(msg_id)
            msg_cards, msg_reply = parse_pubsub_companion_payload(payload_dict, self.runtime_config.scenario.guidance_instructions)
            cards.extend(msg_cards)
            if msg_reply:
                suggested_reply = msg_reply
        if nack_ids and defer_nack is not None:
            defer_nack.extend(nack_ids)
        if ack_ids:
            self._post_json(f"https://pubsub.googleapis.com/v1/{sub}:acknowledge", {"ackIds": ack_ids}, "Pub/Sub acknowledge")
        if nack_ids and defer_nack is None:
            self._nack_messages(nack_ids)
        return cards, suggested_reply, message_ids

    def poll_pubsub_events(self, conversation_name: str) -> tuple[list[CompanionGuidanceCard], str, list[str]]:
        """Pull Pub/Sub events, ack matched messages, and immediately nack others."""
        return self._poll_pubsub_batch(conversation_name, None, 1)

    def _poll_with_retries(
        self, conversation_name: str, max_attempts: int, poll_timeout_seconds: int, budget_seconds: float
    ) -> tuple[list[CompanionGuidanceCard], str, list[str]]:
        cards: list[CompanionGuidanceCard] = []
        suggested_reply: str = ""
        message_ids: list[str] = []
        deferred_nack_ids: list[str] = []
        deadline: float = time.monotonic() + budget_seconds
        try:
            for attempt in range(max_attempts):
                if attempt > 0 and time.monotonic() >= deadline:
                    break
                batch_cards, batch_reply, batch_ids = self._poll_pubsub_batch(
                    conversation_name, deferred_nack_ids, poll_timeout_seconds
                )
                cards.extend(batch_cards)
                if batch_reply:
                    suggested_reply = batch_reply
                message_ids.extend(batch_ids)
                if cards or suggested_reply:
                    break
        finally:
            self._nack_messages(deferred_nack_ids)
        return cards, suggested_reply, message_ids

    def start_conversation(
        self, customer_id: str, crm_summary: str, prior_turns: list[ConversationTurn]
    ) -> CompanionProactiveState:
        """Create a Dialogflow conversation, ingest CRM + Act 1 history, and poll guidance."""
        env = self.runtime_config.env
        parent: str = f"projects/{env.project_id}/locations/{env.dialogflow_location}"
        conv_data: dict[str, object] = self._post_json(
            f"{self._base_url}/{parent}/conversations", {"conversationProfile": env.conversation_profile_id}, "create conversation"
        )
        conversation_name: str = str(conv_data.get("name") or "").strip()
        if not conversation_name:
            raise CompanionUpstreamError(action="create conversation", status_code=502)
        human_agent_participant: str = self._create_participant(conversation_name, "HUMAN_AGENT")
        end_user_participant: str = self._create_participant(conversation_name, "END_USER")
        self._ingest_crm_context(conversation_name, customer_id, crm_summary)
        triggered_analysis: bool = bool(prior_turns and prior_turns[-1].role == "END_USER")
        if prior_turns:
            if triggered_analysis:
                if prior_turns[:-1]:
                    self._batch_create_messages(conversation_name, end_user_participant, human_agent_participant, prior_turns[:-1])
                self._analyze_text(end_user_participant, prior_turns[-1].text)
            else:
                self._batch_create_messages(conversation_name, end_user_participant, human_agent_participant, prior_turns)
        cards: list[CompanionGuidanceCard] = []
        suggested_reply: str = ""
        message_ids: list[str] = []
        if triggered_analysis:
            cards, suggested_reply, message_ids = self._poll_with_retries(
                conversation_name, max_attempts=3, poll_timeout_seconds=2, budget_seconds=4.0
            )
        return CompanionProactiveState(
            conversation_name=conversation_name,
            end_user_participant=end_user_participant,
            human_agent_participant=human_agent_participant,
            guidance_cards=cards,
            suggested_reply=suggested_reply,
            pubsub_message_ids=message_ids,
        )

    def send_participant_message(
        self, conversation_name: str, participant_role: str, participant_name: str, text: str
    ) -> tuple[list[CompanionGuidanceCard], str, list[str]]:
        """Send one live utterance to Dialogflow analyzeContent and poll Pub/Sub."""
        self._analyze_text(participant_name, text)
        if participant_role == "END_USER":
            return self._poll_with_retries(conversation_name, max_attempts=3, poll_timeout_seconds=2, budget_seconds=4.0)
        return self._poll_with_retries(conversation_name, max_attempts=1, poll_timeout_seconds=1, budget_seconds=2.0)

    def complete_conversation(self, conversation_name: str) -> str:
        """Mark the Dialogflow conversation as completed."""
        self._post_json(f"{self._base_url}/{conversation_name}:complete", {}, "complete conversation")
        return "COMPLETED"


def build_companion_client(runtime_config: AgentAssistRuntimeConfig) -> DialogflowCompanionClient:
    """Construct a DialogflowCompanionClient bound to a thread-local AuthorizedSession."""
    return DialogflowCompanionClient(runtime_config, get_thread_authorized_session())
