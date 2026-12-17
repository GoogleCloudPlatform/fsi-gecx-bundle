/**
 * Copyright 2026 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     https://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

import api from './api.js';

export async function abandonEscalation(escalationId) {
  const res = await api.post(`support/escalations/${encodeURIComponent(escalationId)}/abandon`);
  return res.data;
}

export async function getAgentAssistStatus() {
  const res = await api.get('agent-assist/status');
  return res.data;
}

export async function startAgentAssistSession({
  escalation_id,
  customer_id,
  reason,
  transcript,
}) {
  const res = await api.post('agent-assist/sessions/start', {
    escalation_id,
    customer_id,
    reason,
    transcript,
  });
  return res.data;
}

export async function sendAgentAssistUtterance({
  conversation_name,
  participant_name,
  participant_role,
  text,
  end_user_participant = '',
  human_agent_participant = '',
}) {
  const res = await api.post('agent-assist/sessions/utterance', {
    conversation_name,
    participant_name,
    participant_role,
    text,
    end_user_participant,
    human_agent_participant,
  });
  return res.data;
}

export async function pollAgentAssistSession({
  conversation_name,
  end_user_participant,
  human_agent_participant,
}) {
  const res = await api.post('agent-assist/sessions/poll', {
    conversation_name,
    end_user_participant,
    human_agent_participant,
  });
  return res.data;
}

export async function completeAgentAssistSession({ conversation_name }) {
  const res = await api.post('agent-assist/sessions/complete', {
    conversation_name,
  });
  return res.data;
}
