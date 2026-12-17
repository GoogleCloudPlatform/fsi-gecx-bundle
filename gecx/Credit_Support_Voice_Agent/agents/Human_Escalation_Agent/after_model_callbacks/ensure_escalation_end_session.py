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

"""CES after-model callback ensuring spoken transfer confirmation and escalation end_session."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

_DEFAULT_FALLBACK_TRANSFER: str = (
    "I am transferring you to a human support specialist right now."
)
_FALLBACK_TRANSFER_BY_LOCALE: dict[str, str] = {
    "en-US": _DEFAULT_FALLBACK_TRANSFER,
    "es-MX": "Le estoy transfiriendo con un especialista de soporte humano en este momento.",
    "es-ES": "Le estoy transfiriendo con un especialista de soporte humano en este momento.",
    "es-US": "Le estoy transfiriendo con un especialista de soporte humano en este momento.",
    "fr-CA": "Je vous transfère vers un spécialiste du support humain dès maintenant.",
    "fr-FR": "Je vous transfère vers un spécialiste du support humain dès maintenant.",
    "de-DE": "Ich verbinde Sie jetzt mit einer menschlichen Support-Fachkraft.",
    "pt-BR": "Estou transferindo você para um especialista de suporte humano agora mesmo.",
    "it-IT": "La sto trasferendo a uno specialista del supporto umano in questo momento.",
}


def _resolve_fallback_transfer_text(callback_context: object) -> str:
    variables: object = getattr(callback_context, "variables", None)
    raw_locale: object = (
        variables.get("runtime_language_code")
        if isinstance(variables, Mapping)
        else None
    )
    locale: str = raw_locale.strip() if isinstance(raw_locale, str) else ""
    return _FALLBACK_TRANSFER_BY_LOCALE.get(locale, _DEFAULT_FALLBACK_TRANSFER)


def after_model_callback(
    callback_context: object, llm_response: object
) -> object | None:
    """Guarantee spoken transfer notice and end_session(session_escalated=True) on escalation."""
    content: object = getattr(llm_response, "content", None)
    if content is None:
        return None
    raw_parts: object = getattr(content, "parts", None)
    if not isinstance(raw_parts, Sequence) or isinstance(raw_parts, (str, bytes)):
        return None

    parts: list[object] = list(raw_parts)
    modified: bool = False

    has_text: bool = any(
        bool(part.text_or_transcript() and str(part.text_or_transcript()).strip())
        for part in parts
    )
    if not has_text:
        parts.insert(
            0,
            Part.from_text(  # noqa: F821
                text=_resolve_fallback_transfer_text(callback_context)
            ),
        )
        modified = True

    has_valid_end_session: bool = False
    for part in parts:
        if part.has_function_call("end_session"):
            fc: object = getattr(part, "function_call", None)
            fc_args: object = getattr(fc, "args", None) if fc is not None else None
            if isinstance(fc_args, dict) and fc_args.get("session_escalated") is True:
                has_valid_end_session = True
                break

    if not has_valid_end_session:
        parts = [p for p in parts if not p.has_function_call("end_session")]
        parts.append(
            Part.from_function_call(  # noqa: F821
                name="end_session",
                args={"reason": "escalate_to_human", "session_escalated": True},
            )
        )
        modified = True

    if modified:
        return LlmResponse.from_parts(parts=parts)  # noqa: F821

    return None
