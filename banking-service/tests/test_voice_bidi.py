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

import asyncio
import base64
import json
import pytest
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock, MagicMock
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from main import app
from services.ces_session_bootstrap import CesSessionBootstrap
from services.voice_bidi import (
    _configured_noise_suppression_level,
    _configured_session_timeout_seconds,
    _pcm_peak,
)

client = TestClient(app)


def test_pcm_peak_reports_signal_without_recording_audio():
    assert _pcm_peak(bytes(8)) == 0
    assert _pcm_peak((1024).to_bytes(2, "little", signed=True) + bytes(2)) == 1024
    assert _pcm_peak(b"odd") == 0


def test_ces_noise_suppression_level_is_validated(monkeypatch):
    monkeypatch.setenv("CES_INPUT_NOISE_SUPPRESSION_LEVEL", "high")
    assert _configured_noise_suppression_level() == "high"

    monkeypatch.setenv("CES_INPUT_NOISE_SUPPRESSION_LEVEL", "maximum")
    with pytest.raises(ValueError, match="must be low, moderate, high, or very_high"):
        _configured_noise_suppression_level()


def test_voice_session_timeout_is_named_and_validated(monkeypatch):
    monkeypatch.delenv("VOICE_BIDI_SESSION_TIMEOUT_SECONDS", raising=False)
    assert _configured_session_timeout_seconds() == 600

    monkeypatch.setenv("VOICE_BIDI_SESSION_TIMEOUT_SECONDS", "480")
    assert _configured_session_timeout_seconds() == 480

    monkeypatch.setenv("VOICE_BIDI_SESSION_TIMEOUT_SECONDS", "3599")
    with pytest.raises(ValueError, match="between 60 and 3540"):
        _configured_session_timeout_seconds()


@pytest.fixture
def mock_firebase_app():
    """Mock firebase_admin initialize_app to prevent actual connection attempts."""
    with patch("firebase_admin.initialize_app") as mock_init:
        yield mock_init


@patch("routers.voice_bidi.validate_firebase_token")
@patch("services.voice_bidi.token_manager.get_token")
@patch("services.voice_bidi.build_ces_session_bootstrap")
@patch("websockets.connect")
@patch("services.voice_bidi.get_project_id")
def test_gecx_voice_stream_success(
    mock_get_project_id,
    mock_ws_connect,
    mock_build_bootstrap,
    mock_get_token,
    mock_validate_token,
    mock_firebase_app,
    monkeypatch,
):
    """Verify GECX WebSocket proxy successfully authenticates first-frame and forwards messages."""
    monkeypatch.setenv("GECX_APP_ID", "42345105-29cb-492d-8a60-07171bb72190")
    monkeypatch.setattr(
        "services.voice_bidi.mint_ces_session_capability",
        lambda _bootstrap: "opaque-session-capability",
    )
    monkeypatch.setattr(
        "services.voice_bidi.CES_TERMINAL_DRAIN_IDLE_SECONDS",
        0.01,
    )

    # 1. Setup Mock user validation claims
    mock_get_project_id.return_value = "evo-genai-workspace"
    mock_validate_token.return_value = MagicMock(claims={"sub": "borrower-123"})
    mock_get_token.return_value = "mock-gcp-bearer-token"
    mock_build_bootstrap.side_effect = lambda _db, **kwargs: CesSessionBootstrap(
        support_session_id="support-session-1",
        runtime_name="CES_GEMINI_LIVE",
        runtime_session_id=kwargs["runtime_session_id"],
        customer_identity="borrower-123",
        customer_id="11111111-1111-1111-1111-111111111111",
        customer_ref="customer:abc123",
        reset_generation="0:7",
        catalog_snapshot_id="catalog-snapshot-1",
        catalog_content_version="2.1",
        entry_reason="fraud_alert",
        has_active_fraud_alert=True,
        guidance_summary="Use the active fraud workflow.",
        ces_app_id="42345105-29cb-492d-8a60-07171bb72190",
        ces_version_or_deployment_id="UNPINNED_APP",
    )

    # 2. Setup GECX Mock server WebSocket connection instance
    mock_gecx_ws = AsyncMock()
    trailing_audio = b"\x01\x02\x03\x04"

    async def gecx_responses():
        yield json.dumps({"sessionOutput": {"text": "Welcome to Horizon"}})
        yield json.dumps(
            {
                "sessionOutput": {
                    "text": " Financial support.",
                    "diagnosticInfo": {
                        "rootSpan": {
                            "childSpans": [
                                {"name": "Tool", "attributes": {
                                    "name": "set_conversation_language",
                                    "response": {"result": {"success": True, "locale": "it-IT"}},
                                }},
                                {
                                    "attributes": {
                                        "agent": "Session Closeout Agent"
                                    }
                                }
                            ]
                        }
                    },
                    "turnCompleted": True,
                }
            }
        )
        yield json.dumps(
            {"endSession": {"metadata": {"reason": "customer_query_ended"}}}
        )
        yield json.dumps(
            {
                "sessionOutput": {
                    "audio": base64.b64encode(trailing_audio).decode("ascii")
                }
            }
        )
        # CES can leave the Bidi socket open after EndSession without sending
        # another turnCompleted frame. The gateway must finish after a bounded
        # idle drain instead of waiting for the provider socket timeout.
        await asyncio.Event().wait()

    mock_gecx_ws.__aiter__.side_effect = gecx_responses
    mock_ws_connect.return_value.__aenter__.return_value = mock_gecx_ws

    # 3. Trigger WebSocket connection using FastAPI TestClient
    with client.websocket_connect("/voice/gecx-stream") as websocket:
        # A. Send FIRST-FRAME auth packet
        websocket.send_text(
            json.dumps({"type": "AUTH", "token": "valid-firebase-session-token"})
        )

        # B. The server advertises the exact audio contract it negotiated.
        audio_config = websocket.receive_json()
        assert audio_config == {
            "type": "AUDIO_CONFIG",
            "input_sample_rate_hz": 16000,
            "output_sample_rate_hz": 16000,
            "encoding": "LINEAR16",
            "support_session_id": "support-session-1",
            "proposal_trace_allowed": True,
        }

        # C. Await response message forwarded from GECX
        response = websocket.receive_json()

        # D. Verify forwarded transcript properties
        assert response["type"] == "TRANSCRIPT"
        assert response["text"] == "Welcome to Horizon"
        assert response["author"] == "agent"
        assert response["replace_previous"] is True
        assert response["transcript_id"].endswith(":agent:1")

        cumulative_response = websocket.receive_json()
        assert cumulative_response == {
            "type": "TRANSCRIPT",
            "text": "Welcome to Horizon Financial support.",
            "author": "agent",
            "transcript_id": response["transcript_id"],
            "replace_previous": True,
        }

        assert websocket.receive_json() == {
            "type": "VOICE_DIAGNOSTICS",
            "tool_ms": None,
            "provider_first_chunk_ms": None,
        }

        assert websocket.receive_json() == {"type": "VOICE_LANGUAGE_CHANGED", "locale": "it-IT"}

        # EndSession stops further input but does not truncate provider output.
        assert websocket.receive_bytes() == trailing_audio

        end_response = websocket.receive_json()
        assert end_response == {
            "type": "SESSION_END",
            "reason": "CES_END_SESSION",
        }

        # E. Verify backend handshake call payload parameters
        sent_messages = [json.loads(c[0][0]) for c in mock_gecx_ws.send.call_args_list]
        config_msg = next((msg for msg in sent_messages if "config" in msg), None)
        assert config_msg is not None
        assert config_msg["config"]["session"].startswith(
            "projects/evo-genai-workspace/locations/us/apps/"
            "42345105-29cb-492d-8a60-07171bb72190/sessions/ces-"
        )

        variables_msg = next(
            (
                msg
                for msg in sent_messages
                if "realtimeInput" in msg and "variables" in msg["realtimeInput"]
            ),
            None,
        )
        assert variables_msg is not None
        variables = variables_msg["realtimeInput"]["variables"]
        assert variables["session_capability"] == "opaque-session-capability"
        assert "user_token" not in variables
        assert "access_token" not in variables
        assert variables["support_session_id"] == "support-session-1"
        assert variables["runtime_name"] == "CES_GEMINI_LIVE"
        assert variables["reset_generation"] == "0:7"
        assert variables["catalog_snapshot_id"] == "catalog-snapshot-1"
        assert variables["language_code"] == "en"
        assert variables["runtime_language_code"] == "en-US"
        assert variables["language_selection_source"] == "default"

        welcome_msg = next(
            (
                msg
                for msg in sent_messages
                if "realtimeInput" in msg and "event" in msg["realtimeInput"]
            ),
            None,
        )
        assert welcome_msg is not None
        assert welcome_msg["realtimeInput"]["event"]["event"] == "sys.welcome"
        assert sent_messages.index(variables_msg) < sent_messages.index(welcome_msg)
    runtime_session_id = mock_build_bootstrap.call_args.kwargs["runtime_session_id"]
    assert runtime_session_id.startswith("ces-")
    assert mock_build_bootstrap.call_args.kwargs["auth_provider_uid"] == (
        "borrower-123"
    )


def test_gecx_voice_stream_auth_missing(mock_firebase_app):
    """Verify that client is rejected with code 4001 if authentication fails or is malformed."""
    with client.websocket_connect("/voice/gecx-stream") as websocket:
        # Send malformed AUTH frame (missing token)
        websocket.send_text(json.dumps({"type": "AUTH"}))

        # Client connection should be instantly closed
        with pytest.raises(Exception):
            websocket.receive_json()


@patch("routers.voice_bidi.validate_firebase_token")
def test_gecx_voice_stream_rejects_missing_subject(
    mock_validate_token, mock_firebase_app, monkeypatch
):
    monkeypatch.setenv("GECX_APP_ID", "app-1")
    mock_validate_token.return_value = SimpleNamespace(claims={})

    with client.websocket_connect("/voice/gecx-stream") as websocket:
        websocket.send_text(json.dumps({"type": "AUTH", "token": "valid-token"}))
        with pytest.raises(Exception):
            websocket.receive_json()


@patch("routers.voice_bidi.VoiceBidiSession")
@patch("routers.voice_bidi.validate_firebase_token")
def test_gecx_voice_stream_fails_closed_when_bootstrap_rejects_session(
    mock_validate_token,
    mock_voice_session,
    mock_firebase_app,
    monkeypatch,
):
    monkeypatch.setenv("GECX_APP_ID", "app-1")
    mock_validate_token.return_value = SimpleNamespace(claims={"sub": "unknown-user"})
    mock_voice_session.return_value.start = AsyncMock(
        side_effect=ValueError("unknown identity")
    )

    with client.websocket_connect("/voice/gecx-stream") as websocket:
        websocket.send_text(json.dumps({"type": "AUTH", "token": "valid-token"}))
        assert websocket.receive_json() == {
            "type": "ERROR",
            "message": "Unable to start voice consultation.",
        }
        with pytest.raises(WebSocketDisconnect) as disconnect:
            websocket.receive_json()

    assert disconnect.value.code == 1011


@pytest.mark.parametrize("locale", ["en-US", "es-MX", None])
@patch("routers.voice_bidi.VoiceBidiSession")
@patch("routers.voice_bidi.validate_firebase_token")
def test_ces_auth_passes_only_supported_consultation_override(validate, session, mock_firebase_app, monkeypatch, locale):
    monkeypatch.setenv("GECX_APP_ID", "app-1")
    validate.return_value = SimpleNamespace(claims={"sub": "customer"})
    session.return_value.start = AsyncMock(side_effect=ValueError("stop before provider"))
    with client.websocket_connect("/voice/gecx-stream") as ws:
        ws.send_text(json.dumps({"type": "AUTH", "token": "valid-token", "locale": locale}))
        ws.receive_json()
    assert session.call_args.kwargs["locale"] == locale
    assert session.call_args.kwargs["user_id"] == "customer"


@patch("routers.voice_bidi.VoiceBidiSession")
@patch("routers.voice_bidi.validate_firebase_token")
def test_ces_auth_rejects_unsupported_language(validate, session, mock_firebase_app):
    validate.return_value = SimpleNamespace(claims={"sub": "customer"})
    with client.websocket_connect("/voice/gecx-stream") as ws:
        ws.send_text(json.dumps({"type": "AUTH", "token": "valid-token", "locale": "ja-JP"}))
        with pytest.raises(WebSocketDisconnect) as rejected:
            ws.receive_json()
    assert rejected.value.code == 1008
    session.assert_not_called()


# --- VoiceBidiSession terminal loop with fake websockets -------------------

class _FakeClientWebSocket:
    """Browser side: stays connected and records every frame sent to it."""

    def __init__(self):
        self.json_frames: list[dict] = []
        self._closed = asyncio.Event()

    async def receive(self):
        await self._closed.wait()
        raise WebSocketDisconnect()

    async def send_json(self, payload):
        self.json_frames.append(payload)

    async def send_bytes(self, _payload):
        return None


class _FakeGecxWebSocket:
    """CES side: replays scripted frames, then idles like a lingering socket."""

    def __init__(self, frames):
        self._frames = frames
        self.sent: list[str] = []

    async def send(self, message):
        self.sent.append(message)

    def __aiter__(self):
        async def frames():
            for frame in self._frames:
                yield frame
            await asyncio.Event().wait()

        return frames()


class _Connect:
    def __init__(self, gecx_ws):
        self._gecx_ws = gecx_ws

    async def __aenter__(self):
        return self._gecx_ws

    async def __aexit__(self, *_exc):
        return False


def _loop_bootstrap():
    return CesSessionBootstrap(
        support_session_id="support-session-loop",
        runtime_name="CES_GEMINI_LIVE",
        runtime_session_id="ces-runtime-loop",
        customer_identity="borrower-123",
        customer_id="11111111-1111-1111-1111-111111111111",
        customer_ref="customer:abc123",
        reset_generation="0:7",
        catalog_snapshot_id="catalog-snapshot-1",
        catalog_content_version="2.1",
        entry_reason="general_support",
        has_active_fraud_alert=False,
        guidance_summary="",
        ces_app_id="app-loop",
        ces_version_or_deployment_id="UNPINNED_APP",
    )


async def _run_loop(monkeypatch, frames, provisioner):
    from services import voice_bidi

    gecx_ws = _FakeGecxWebSocket(frames)
    client_ws = _FakeClientWebSocket()
    monkeypatch.setattr(voice_bidi, "CES_TERMINAL_DRAIN_IDLE_SECONDS", 0.01)
    monkeypatch.setattr(voice_bidi, "get_project_id", lambda: "project-loop")
    monkeypatch.setattr(voice_bidi, "mint_ces_session_capability", lambda _b: "cap")
    monkeypatch.setattr(voice_bidi, "provision_gecx_handoff", provisioner)
    monkeypatch.setattr(voice_bidi.token_manager, "get_token", AsyncMock(return_value="t"))
    monkeypatch.setattr(voice_bidi.websockets, "connect", lambda *_a, **_k: _Connect(gecx_ws))
    session = voice_bidi.VoiceBidiSession(
        user_id="borrower-123",
        session_id="ces-runtime-loop",
        websocket=client_ws,
        gecx_app_id="app-loop",
        location="us",
    )
    session.bootstrap = _loop_bootstrap()
    session.customer_id = session.bootstrap.customer_id
    await asyncio.wait_for(session._run_pipeline(), timeout=5)
    return [
        frame for frame in client_ws.json_frames
        if frame.get("type") in {"SESSION_END", "SESSION_ESCALATED", "ERROR"}
    ]


_TURN_DONE = json.dumps({"sessionOutput": {"text": "Transferring you now.", "turnCompleted": True}})
_ESCALATED = json.dumps(
    {"endSession": {"metadata": {"session_escalated": True, "reason": "escalate_to_human"}}}
)
_NORMAL_END = json.dumps({"endSession": {"metadata": {"reason": "customer_query_ended"}}})
_MALFORMED = "{not json"


def _unexpected_provisioner(*_args):
    raise AssertionError("a normal closeout must not provision a handoff")


async def test_normal_end_session_that_errors_while_draining_still_ends_cleanly(monkeypatch):
    terminal = await _run_loop(monkeypatch, [_NORMAL_END, _MALFORMED], _unexpected_provisioner)

    assert terminal == [{"type": "SESSION_END", "reason": "CES_END_SESSION"}]


async def test_escalation_that_errors_while_draining_reports_handoff_failure(monkeypatch):
    terminal = await _run_loop(monkeypatch, [_ESCALATED, _MALFORMED], _unexpected_provisioner)

    assert terminal == [
        {
            "type": "ERROR",
            "message": "Unable to transfer to a human specialist right now. Please try again.",
        },
        {"type": "SESSION_END", "reason": "HANDOFF_PROVISIONING_FAILED"},
    ]


async def test_escalation_provisions_with_the_trusted_support_session(monkeypatch):
    calls = []

    def provisioner(customer_id, session_id, support_session_id, reason, transcript):
        calls.append((customer_id, session_id, support_session_id, reason))
        return SimpleNamespace(
            escalation_id="esc-1", room_name="room-1", livekit_token="jwt-1"
        )

    terminal = await _run_loop(monkeypatch, [_ESCALATED, _TURN_DONE], provisioner)

    assert calls == [(
        "11111111-1111-1111-1111-111111111111",
        "ces-runtime-loop",
        "support-session-loop",
        "escalate_to_human",
    )]
    assert [frame["type"] for frame in terminal] == ["SESSION_ESCALATED"]
    assert terminal[0]["escalation_id"] == "esc-1"


async def test_failed_handoff_is_reported_once_and_not_repeated(monkeypatch):
    def provisioner(*_args):
        raise RuntimeError("insert failed [parameters: transcript]")

    terminal = await _run_loop(monkeypatch, [_ESCALATED, _TURN_DONE], provisioner)

    assert [frame.get("reason") for frame in terminal] == [
        None, "HANDOFF_PROVISIONING_FAILED"
    ]
