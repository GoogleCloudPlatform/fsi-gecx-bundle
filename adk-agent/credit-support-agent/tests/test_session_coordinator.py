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

import httpx
import pytest

from agent import session_coordinator
from agent.session_coordinator import should_abandon_escalation
from agent.terminal_outcome import TerminalOutcome


def test_successful_handoff_does_not_abandon_escalation() -> None:
    assert not should_abandon_escalation(
        "escalation-1", TerminalOutcome.HANDOFF
    )


def test_disconnect_before_handoff_abandons_escalation() -> None:
    assert should_abandon_escalation(
        "escalation-1", TerminalOutcome.NORMAL_DISCONNECT
    )


def test_no_active_escalation_needs_no_cleanup() -> None:
    assert not should_abandon_escalation(None, TerminalOutcome.MODEL_FAILURE)


# --- abandon_escalation retry behaviour -------------------------------------


def _transport(responses: list) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        outcome = responses[len(seen) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome)

    return httpx.MockTransport(handler), seen


async def _abandon(transport: httpx.MockTransport) -> bool:
    return await session_coordinator.abandon_escalation(
        banking_service_url="https://banking.example/",
        escalation_id="esc-1",
        headers={"Authorization": "Bearer t"},
        log_context="ctx",
        transport=transport,
    )


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        session_coordinator, "ABANDON_ESCALATION_RETRY_DELAY_SECONDS", 0
    )


@pytest.mark.asyncio
async def test_abandon_succeeds_first_attempt() -> None:
    transport, seen = _transport([200])
    assert await _abandon(transport)
    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert str(seen[0].url) == "https://banking.example/support/escalations/esc-1/abandon"
    assert seen[0].headers["Authorization"] == "Bearer t"


@pytest.mark.asyncio
async def test_abandon_retries_after_read_timeout() -> None:
    transport, seen = _transport([httpx.ReadTimeout("lost"), 200])
    assert await _abandon(transport)
    assert len(seen) == 2


@pytest.mark.asyncio
async def test_abandon_retries_after_server_error() -> None:
    transport, seen = _transport([503, 200])
    assert await _abandon(transport)
    assert len(seen) == 2


@pytest.mark.asyncio
async def test_abandon_treats_404_as_done() -> None:
    transport, seen = _transport([404])
    assert await _abandon(transport)
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_abandon_does_not_retry_client_error() -> None:
    transport, seen = _transport([403])
    assert not await _abandon(transport)
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_abandon_gives_up_after_all_attempts(caplog: pytest.LogCaptureFixture) -> None:
    transport, seen = _transport([httpx.ReadTimeout("a"), httpx.ReadTimeout("b")])
    assert not await _abandon(transport)
    assert len(seen) == session_coordinator.ABANDON_ESCALATION_ATTEMPTS
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1
