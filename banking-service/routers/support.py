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

import logging
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from utils.database import get_db
from utils.auth import get_current_user, has_support_staff_access, require_support_staff
from models.authentication import ValidatedToken
from services.support import SupportService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/support", tags=["Support Escalations"], dependencies=[Depends(get_current_user)])


def get_support_service(db: Session = Depends(get_db)) -> SupportService:
    return SupportService(db)


class EscalationPayload(BaseModel):
    room_name: str
    customer_id: str
    reason: str
    transcript: list = Field(default_factory=list)
    escalation_id: str | None = None
    # Trusted voice-runtime scope used to close out the session's proposal.
    support_session_id: str | None = Field(default=None, max_length=255)


@router.get("/escalations", dependencies=[Depends(require_support_staff)])
def list_pending_escalations(
    service: SupportService = Depends(get_support_service)
):
    return service.list_pending_escalations()


@router.post("/token")
def get_human_agent_token(
    room_name: str,
    service: SupportService = Depends(get_support_service),
    user_data: ValidatedToken = Depends(require_support_staff)
):
    return service.get_human_agent_token(room_name, user_data)


@router.post("/escalations/{escalation_id}/complete", dependencies=[Depends(require_support_staff)])
def complete_escalation(
    escalation_id: str,
    service: SupportService = Depends(get_support_service)
):
    return service.complete_escalation(escalation_id)


@router.post("/escalate", dependencies=[Depends(require_support_staff)])
def escalate_session(
    payload: EscalationPayload,
    service: SupportService = Depends(get_support_service)
):
    return service.escalate_session(payload)


@router.post("/escalations/{escalation_id}/abandon")
def abandon_escalation(
    escalation_id: str,
    service: SupportService = Depends(get_support_service),
    caller: ValidatedToken = Depends(get_current_user),
):
    if has_support_staff_access(caller):
        return service.abandon_escalation(escalation_id)
    return service.abandon_customer_escalation(escalation_id, caller.user_id)
