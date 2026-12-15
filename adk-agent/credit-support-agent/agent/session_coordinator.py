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

"""Typed bootstrap coordination for one voice-support consultation."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import random
from typing import Any

import httpx

from agent.fraud_voice import build_fraud_playbook, build_initial_greeting
from agent.terminal_outcome import TerminalOutcome

logger = logging.getLogger("voice_agent")


@dataclass(frozen=True)
class VoiceRuntimeSettings:
    mock_avatar_enabled: bool = False
    avatar_name: str = "Ben"
    max_duration: int = 300
    warning_duration: int = 240
    hard_timeout_enabled: bool = False


@dataclass(frozen=True)
class VoiceSessionBootstrap:
    settings: VoiceRuntimeSettings
    voice_context: dict[str, Any]
    fraud_playbook: dict[str, Any]
    support_guidance: dict[str, Any]
    initial_greeting_prompt: str


DEFAULT_GUIDANCE = {
    "schema_version": 1,
    "snapshot_id": None,
    "source": "none",
    "topic_ids": [],
    "content_version": None,
    "retrieved_at": None,
    "fallback_reason": "VOICE_CONTEXT_NOT_LOADED",
    "freshness": {"status": "UNKNOWN"},
    "topics": [],
    "agent_guidance_summary": "",
}


def should_abandon_escalation(
    active_escalation_id: str | None, terminal_outcome: TerminalOutcome
) -> bool:
    """Return whether cleanup must abandon an escalation with no handoff."""
    return bool(
        active_escalation_id and terminal_outcome != TerminalOutcome.HANDOFF
    )


ABANDON_ESCALATION_TIMEOUT = httpx.Timeout(5.0, connect=3.0)
ABANDON_ESCALATION_ATTEMPTS = 2
ABANDON_ESCALATION_RETRY_DELAY_SECONDS = 0.5


async def abandon_escalation(
    *,
    banking_service_url: str,
    escalation_id: str,
    headers: dict[str, str],
    log_context: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Mark an escalation ABANDONED, retrying transient failures.

    The banking-service endpoint unconditionally sets status=ABANDONED, so a
    retry after a lost response is idempotent. A 404 means there is nothing
    left to abandon. Returns True when the escalation no longer needs cleanup.
    """
    url = (
        f"{banking_service_url.rstrip('/')}/support/escalations/"
        f"{escalation_id}/abandon"
    )
    async with httpx.AsyncClient(
        timeout=ABANDON_ESCALATION_TIMEOUT, transport=transport
    ) as client:
        for attempt in range(1, ABANDON_ESCALATION_ATTEMPTS + 1):
            final = attempt == ABANDON_ESCALATION_ATTEMPTS
            try:
                resp = await client.post(url, headers=headers)
            except httpx.TransportError as ex:
                if final:
                    logger.error(
                        "Failed to call abandon escalation API %s attempt=%d error_type=%s",
                        log_context, attempt, type(ex).__name__, exc_info=True,
                    )
                    return False
                logger.warning(
                    "Abandon escalation API attempt failed; retrying %s attempt=%d error_type=%s",
                    log_context, attempt, type(ex).__name__,
                )
            else:
                if resp.status_code == 200:
                    logger.info(
                        "Active escalation marked as ABANDONED via API %s attempt=%d",
                        log_context, attempt,
                    )
                    return True
                if resp.status_code == 404:
                    logger.info(
                        "Escalation already gone; nothing to abandon %s", log_context
                    )
                    return True
                if final or resp.status_code < 500:
                    logger.error(
                        "Failed to mark escalation as ABANDONED via API %s attempt=%d status=%s",
                        log_context, attempt, resp.status_code,
                    )
                    return False
                logger.warning(
                    "Abandon escalation API returned server error; retrying %s attempt=%d status=%s",
                    log_context, attempt, resp.status_code,
                )
            await asyncio.sleep(ABANDON_ESCALATION_RETRY_DELAY_SECONDS)
    return False


def default_session_bootstrap() -> VoiceSessionBootstrap:
    voice_context = {
        "has_active_fraud_alert": False,
        "fraud_alert": None,
        "reset_generation": {"global_epoch": 0, "customer_epoch": 0, "token": "0:0"},
    }
    playbook = build_fraud_playbook(voice_context)
    return VoiceSessionBootstrap(
        settings=VoiceRuntimeSettings(),
        voice_context=voice_context,
        fraud_playbook=playbook,
        support_guidance=dict(DEFAULT_GUIDANCE),
        initial_greeting_prompt=build_initial_greeting(playbook),
    )


def _parse_settings(payload: dict[str, Any]) -> VoiceRuntimeSettings:
    avatar_mode = str(payload.get("voice_agent_avatar_selection", "random"))
    avatar_name = (
        random.choice(["Ingrid", "Paul", "Sam"])
        if avatar_mode == "random"
        else avatar_mode
    )
    settings = VoiceRuntimeSettings(
        mock_avatar_enabled=payload.get("voice_agent_mock_avatar_enabled") == "true",
        avatar_name=avatar_name,
        max_duration=int(payload.get("voice_agent_max_duration", 300)),
        warning_duration=int(payload.get("voice_agent_warning_duration", 240)),
        hard_timeout_enabled=payload.get("voice_agent_hard_timeout_enabled") == "true",
    )
    if settings.warning_duration >= settings.max_duration:
        raise ValueError("voice warning duration must be less than maximum duration")
    return settings


async def load_session_bootstrap(
    *, banking_service_url: str, headers: dict[str, str]
) -> VoiceSessionBootstrap:
    voice_context: dict[str, Any] = {
        "has_active_fraud_alert": False,
        "fraud_alert": None,
        "reset_generation": {"global_epoch": 0, "customer_epoch": 0, "token": "0:0"},
    }
    settings = VoiceRuntimeSettings()
    guidance = dict(DEFAULT_GUIDANCE)
    async with httpx.AsyncClient(timeout=10.0) as client:
        settings_response = await client.get(
            f"{banking_service_url.rstrip('/')}/api/settings", headers=headers
        )
        settings_response.raise_for_status()
        settings = _parse_settings(settings_response.json())

        context_response = await client.get(
            f"{banking_service_url.rstrip('/')}/credit-card/voice/context",
            headers=headers,
        )
        context_response.raise_for_status()
        voice_context = context_response.json()
        guidance = voice_context.get("support_guidance") or guidance

    playbook = build_fraud_playbook(voice_context)
    return VoiceSessionBootstrap(
        settings=settings,
        voice_context=voice_context,
        fraud_playbook=playbook,
        support_guidance=guidance,
        initial_greeting_prompt=build_initial_greeting(playbook),
    )
