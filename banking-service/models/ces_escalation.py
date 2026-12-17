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

"""Frozen Pydantic models for CES escalation signals and LiveKit handoff grants."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CesEndSessionSignal(BaseModel):
    """Parsed CES endSession control signal indicating normal closeout or human escalation."""

    model_config = ConfigDict(frozen=True)

    has_end_session: bool
    session_escalated: bool
    reason: str


class GecxHandoffRoomGrant(BaseModel):
    """Customer-only LiveKit room grant provisioned for a GECX-to-human voice escalation."""

    model_config = ConfigDict(frozen=True)

    escalation_id: str
    room_name: str
    livekit_token: str
