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


def after_model_callback(
    callback_context: object, llm_response: object
) -> object | None:
    """Guarantee spoken transfer notice and end_session(session_escalated=True) on escalation."""
    content: object = getattr(llm_response, "content", None)
    if content is None:
        return None
    raw_parts: object = getattr(content, "parts", None)
    if not isinstance(raw_parts, list):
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
                text="I am transferring you to a human fraud specialist right now."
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
