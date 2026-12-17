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

"""Tier 1 unit tests for CX Agent Studio Human Escalation Agent callbacks and wiring."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace

import yaml

APP_DIR: Path = (
    Path(__file__).resolve().parents[3] / "gecx" / "Credit_Support_Voice_Agent"
)
SUPPORT_AGENT_DIR: Path = APP_DIR / "agents" / "Credit_Card_Support_Agent"
ESCALATION_AGENT_DIR: Path = APP_DIR / "agents" / "Human_Escalation_Agent"


class _StubPart:
    def __init__(
        self,
        text: str,
        func_name: str,
        func_args: dict[str, object] | None,
    ) -> None:
        self._text: str = text
        self.function_call: SimpleNamespace | None = (
            SimpleNamespace(name=func_name, args=func_args or {})
            if func_name
            else None
        )

    def text_or_transcript(self) -> str:
        return self._text

    def has_function_call(self, name: str) -> bool:
        return self.function_call is not None and self.function_call.name == name

    @classmethod
    def from_text(cls, *, text: str) -> _StubPart:
        return cls(text=text, func_name="", func_args=None)

    @classmethod
    def from_function_call(
        cls, *, name: str, args: dict[str, object]
    ) -> _StubPart:
        return cls(text="", func_name=name, func_args=args)


class _StubLlmResponse:
    def __init__(self, parts: list[_StubPart]) -> None:
        self.content: SimpleNamespace = SimpleNamespace(parts=parts)

    @classmethod
    def from_parts(cls, *, parts: list[_StubPart]) -> _StubLlmResponse:
        return cls(parts=parts)


def _load_module(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_escalation_callback() -> ModuleType:
    callback_path: Path = (
        ESCALATION_AGENT_DIR
        / "after_model_callbacks"
        / "ensure_escalation_end_session.py"
    )
    module: ModuleType = _load_module(callback_path)
    setattr(module, "Part", _StubPart)
    setattr(module, "LlmResponse", _StubLlmResponse)
    return module


# Covers: Stage2-CES-Escalation-Agent-Bundle
def test_human_escalation_agent_bundle_and_parent_wiring() -> None:
    support_yaml = yaml.safe_load(
        (SUPPORT_AGENT_DIR / "Credit_Card_Support_Agent.yaml").read_text(
            encoding="utf-8"
        )
    )
    support_instruction: str = (SUPPORT_AGENT_DIR / "instruction.txt").read_text(
        encoding="utf-8"
    )
    escalation_yaml = yaml.safe_load(
        (ESCALATION_AGENT_DIR / "Human_Escalation_Agent.yaml").read_text(
            encoding="utf-8"
        )
    )
    escalation_instruction: str = (
        ESCALATION_AGENT_DIR / "instruction.txt"
    ).read_text(encoding="utf-8")

    assert "Human Escalation Agent" in support_yaml["childAgents"]
    assert "{@AGENT: Human Escalation Agent}" in support_instruction
    assert escalation_yaml["displayName"] == "Human Escalation Agent"
    assert escalation_yaml["modelSettings"]["model"] == "gemini-3.1-flash-live"
    assert escalation_yaml["tools"] == ["end_session"]
    assert "toolsets" not in escalation_yaml
    assert any(
        "ensure_escalation_end_session.py" in cb["pythonCode"]
        for cb in escalation_yaml.get("afterModelCallbacks", [])
    )
    assert "session_escalated=True" in escalation_instruction
    assert "human fraud specialist" not in escalation_instruction.casefold()
    assert "human support specialist" in escalation_instruction.casefold()
    assert "human fraud specialist" not in support_instruction.casefold()
    desc_cf: str = str(escalation_yaml.get("description", "")).casefold()
    assert "human fraud specialist" not in desc_cf
    assert "human support specialist" in desc_cf
    assert "explicitly requests a human" in desc_cf


# Covers: Stage2-CES-Escalation-Callback-ValidPassthrough
def test_escalation_callback_returns_none_when_text_and_valid_end_session_present() -> (
    None
):
    callback: ModuleType = _load_escalation_callback()
    response = _StubLlmResponse(
        parts=[
            _StubPart.from_text(text="Transferring you to a human specialist now."),
            _StubPart.from_function_call(
                name="end_session",
                args={"reason": "escalate_to_human", "session_escalated": True},
            ),
        ]
    )
    result: object = callback.after_model_callback(SimpleNamespace(), response)
    assert result is None


# Covers: Stage2-CES-Escalation-Callback-InjectMissingEndSession
def test_escalation_callback_injects_end_session_and_preserves_spoken_text() -> None:
    callback: ModuleType = _load_escalation_callback()
    response = _StubLlmResponse(
        parts=[_StubPart.from_text(text="Connecting you to a specialist right away.")]
    )
    updated = callback.after_model_callback(SimpleNamespace(), response)
    assert updated is not None
    parts = updated.content.parts
    assert parts[0].text_or_transcript() == "Connecting you to a specialist right away."
    assert parts[-1].has_function_call("end_session")
    assert parts[-1].function_call.args == {
        "reason": "escalate_to_human",
        "session_escalated": True,
    }


# Covers: Stage2-CES-Escalation-Callback-RepairInvalidArgsAndEmptyText
def test_escalation_callback_repairs_missing_flag_and_empty_text() -> None:
    callback: ModuleType = _load_escalation_callback()
    response = _StubLlmResponse(
        parts=[
            _StubPart.from_function_call(
                name="end_session",
                args={"reason": "done", "session_escalated": False},
            )
        ]
    )
    updated = callback.after_model_callback(SimpleNamespace(), response)
    assert updated is not None
    parts = updated.content.parts
    assert parts[0].text_or_transcript().strip() != ""
    assert len([p for p in parts if p.has_function_call("end_session")]) == 1
    assert parts[-1].function_call.args["session_escalated"] is True


# Covers: Stage2-CES-Closeout-DoesNotBlock-Escalation
def test_enforce_closeout_does_not_block_transfer_to_human_escalation_agent() -> None:
    enforce_closeout: ModuleType = _load_module(
        SUPPORT_AGENT_DIR / "before_tool_callbacks" / "enforce_closeout.py"
    )
    context = SimpleNamespace(
        invocation_id="turn-1",
        variables={"closeout_checkpoint_state": "OFFERED"},
        get_last_user_input=lambda: [],
    )
    result: object = enforce_closeout.before_tool_callback(
        SimpleNamespace(name="transfer_to_agent"),
        {"agent_name": "Human Escalation Agent"},
        context,
    )
    assert result is None


# Covers: PR333-SF7-And-337Nit1-SequenceAndLocalization
def test_escalation_callback_handles_tuple_parts_and_localizes_fallback() -> None:
    callback: ModuleType = _load_escalation_callback()
    tuple_response = SimpleNamespace(
        content=SimpleNamespace(
            parts=(
                _StubPart.from_function_call(
                    name="end_session",
                    args={"reason": "done", "session_escalated": False},
                ),
            )
        )
    )
    es_ctx = SimpleNamespace(variables={"runtime_language_code": "es-MX"})
    es_updated = callback.after_model_callback(es_ctx, tuple_response)
    assert es_updated is not None
    es_text: str = es_updated.content.parts[0].text_or_transcript()
    assert "especialista" in es_text.casefold()
    assert "fraud" not in es_text.casefold()
    assert es_updated.content.parts[-1].function_call.args["session_escalated"] is True

    fr_ctx = SimpleNamespace(variables={"runtime_language_code": "fr-FR"})
    fr_updated = callback.after_model_callback(fr_ctx, tuple_response)
    assert fr_updated is not None
    assert "spécialiste" in fr_updated.content.parts[0].text_or_transcript().casefold()

    en_updated = callback.after_model_callback(SimpleNamespace(), tuple_response)
    assert en_updated is not None
    en_text: str = en_updated.content.parts[0].text_or_transcript().casefold()
    assert "human support specialist" in en_text
    assert "fraud" not in en_text
