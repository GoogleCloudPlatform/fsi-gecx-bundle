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

import { formatMoney } from './money.js';
import { formatVoiceLedgerAmount } from './voiceLedger.js';

const HITL_ACTION_SPECS = Object.freeze({
  freeze_card: Object.freeze({
    key: 'freeze_card',
    label: 'Confirm & Freeze Card',
  }),
  reverse_fee: Object.freeze({
    key: 'reverse_fee',
    label: 'Confirm & Reverse Latest Fee',
  }),
  update_limit: Object.freeze({
    key: 'update_limit',
    label: 'Confirm & Apply Limit Update',
  }),
});

export function isAgentAssistUiEnabled(envObj) {
  return envObj?.ENABLE_AGENT_ASSIST === true || envObj?.ENABLE_AGENT_ASSIST === 'true';
}

export function mergeCompanionGuidanceCards(existingCards = [], incomingCards = []) {
  const base = Array.isArray(existingCards) ? existingCards : [];
  const incoming = Array.isArray(incomingCards) ? incomingCards : [];
  const seen = new Set(
    base.map((card) => `${card?.title ?? ''}::${card?.action_text ?? ''}`)
  );
  const merged = [...base];

  for (const card of incoming) {
    if (!card) continue;
    const dedupeKey = `${card.title ?? ''}::${card.action_text ?? ''}`;
    if (!seen.has(dedupeKey)) {
      seen.add(dedupeKey);
      merged.push(card);
    }
  }

  return merged;
}

export function appendLiveTranscriptEntry(entries = [], author, text) {
  const base = Array.isArray(entries) ? entries : [];
  const trimmed = typeof text === 'string' ? text.trim() : '';
  if (!trimmed) {
    return entries;
  }
  return [...base, { author, text: trimmed }];
}

export function resolveHitlActionSpec(suggestedActionKey) {
  if (typeof suggestedActionKey !== 'string') {
    return null;
  }
  return HITL_ACTION_SPECS[suggestedActionKey] || null;
}

export function mergeCompanionProactiveState(prev, incoming) {
  if (!incoming || typeof incoming !== 'object') {
    return prev;
  }
  const prevIds = Array.isArray(prev?.pubsub_message_ids) ? prev.pubsub_message_ids : [];
  const incomingIds = Array.isArray(incoming.pubsub_message_ids) ? incoming.pubsub_message_ids : [];
  const nextReply = typeof incoming.suggested_reply === 'string' && incoming.suggested_reply.trim()
    ? incoming.suggested_reply
    : prev?.suggested_reply || '';
  return {
    ...(prev || {}),
    ...incoming,
    conversation_name: incoming.conversation_name || prev?.conversation_name || '',
    end_user_participant: incoming.end_user_participant || prev?.end_user_participant || '',
    human_agent_participant: incoming.human_agent_participant || prev?.human_agent_participant || '',
    guidance_cards: mergeCompanionGuidanceCards(prev?.guidance_cards || [], incoming.guidance_cards || []),
    suggested_reply: nextReply,
    pubsub_message_ids: [...prevIds, ...incomingIds],
  };
}

export function getTranscriptSpeakerPresentation(author) {
  if (author === 'user') {
    return { label: 'Customer', side: 'left', role: 'customer' };
  }
  if (author === 'human_agent') {
    return { label: 'Specialist', side: 'right', role: 'specialist' };
  }
  return { label: 'AI Assistant', side: 'right', role: 'ai' };
}

export function resolveTakeoverDividerIndex(entries, preEscalationCount) {
  if (!Array.isArray(entries) || preEscalationCount <= 0 || entries.length <= preEscalationCount) {
    return -1;
  }
  return preEscalationCount;
}

export function partitionCompanionGuidanceCards(cards = []) {
  const guidanceCards = [];
  const actionCards = [];
  const seenActionKeys = new Set();

  for (const card of Array.isArray(cards) ? cards : []) {
    if (!card) continue;
    const actionSpec = resolveHitlActionSpec(card.suggested_action_key);
    if (actionSpec) {
      if (!seenActionKeys.has(actionSpec.key)) {
        seenActionKeys.add(actionSpec.key);
        actionCards.push({ ...card, actionSpec });
      }
    } else {
      guidanceCards.push(card);
    }
  }

  return { guidanceCards, actionCards };
}

export function isNegativeMoney(money) {
  return Boolean(money && Number.isSafeInteger(money.amount_minor) && money.amount_minor < 0);
}

export function formatSafeMoney(money, locale = 'en-US') {
  if (money == null) return '—';
  try {
    return formatMoney(money, locale);
  } catch {
    return '—';
  }
}

export function formatSafeLedgerAmount(money, locale = 'en-US') {
  if (money == null) return '—';
  try {
    return formatVoiceLedgerAmount(money, locale);
  } catch {
    return '—';
  }
}

export function isAttemptCurrent(currentId, capturedId, isMounted) {
  return Boolean(isMounted && currentId === capturedId);
}

export function shouldStopSpeechRestart(errorCode, consecutiveErrors, maxErrors) {
  if (errorCode === 'not-allowed' || errorCode === 'service-not-allowed') {
    return true;
  }
  if ((errorCode === 'audio-capture' || errorCode === 'network') && consecutiveErrors >= maxErrors) {
    return true;
  }
  return false;
}

export function claimPendingEscalationId(activeEscalationIdRef, humanJoined) {
  const id = activeEscalationIdRef?.current || null;
  if (activeEscalationIdRef) activeEscalationIdRef.current = null;
  return !id || humanJoined ? null : id;
}
