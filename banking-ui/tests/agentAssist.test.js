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

import test from 'node:test';
import assert from 'node:assert/strict';

import {
  appendLiveTranscriptEntry,
  claimPendingEscalationId,
  formatSafeLedgerAmount,
  formatSafeMoney,
  getTranscriptSpeakerPresentation,
  isAgentAssistUiEnabled,
  isAttemptCurrent,
  isNegativeMoney,
  mergeCompanionGuidanceCards,
  mergeCompanionProactiveState,
  partitionCompanionGuidanceCards,
  resolveHitlActionSpec,
  resolveTakeoverDividerIndex,
  shouldStopSpeechRestart,
} from '../src/utils/agentAssistHelpers.js';

// Covers: Stage2-UI-OptInFlag
test('isAgentAssistUiEnabled returns true only for explicit true values', () => {
  assert.equal(isAgentAssistUiEnabled(undefined), false);
  assert.equal(isAgentAssistUiEnabled({}), false);
  assert.equal(isAgentAssistUiEnabled({ ENABLE_AGENT_ASSIST: 'false' }), false);
  assert.equal(
    isAgentAssistUiEnabled({ ENABLE_AGENT_ASSIST: '${VITE_ENABLE_AGENT_ASSIST}' }),
    false,
  );
  assert.equal(isAgentAssistUiEnabled({ ENABLE_AGENT_ASSIST: 'true' }), true);
  assert.equal(isAgentAssistUiEnabled({ ENABLE_AGENT_ASSIST: true }), true);
});

// Covers: Stage2-UI-GuidanceDedup
test('mergeCompanionGuidanceCards deduplicates cards by title and action_text', () => {
  const existing = [
    {
      title: 'KYC SOP',
      condition: 'Start',
      action_text: 'Verify DOB',
      suggested_action_key: '',
    },
  ];
  const incoming = [
    {
      title: 'KYC SOP',
      condition: 'Start',
      action_text: 'Verify DOB',
      suggested_action_key: '',
    },
    {
      title: 'Reg E SOP',
      condition: 'Fraud confirmed',
      action_text: 'Disclose 12 CFR Part 1005',
      suggested_action_key: 'freeze_card',
    },
  ];
  const merged = mergeCompanionGuidanceCards(existing, incoming);
  assert.equal(merged.length, 2);
  assert.equal(merged[1].suggested_action_key, 'freeze_card');
});

// Covers: Stage2-UI-LiveTranscriptAppend
test('appendLiveTranscriptEntry appends trimmed Act 2 utterances and skips blanks', () => {
  const base = [{ author: 'user', text: 'Act 1 line' }];
  assert.deepEqual(appendLiveTranscriptEntry(base, 'user', '   '), base);
  const next = appendLiveTranscriptEntry(base, 'human_agent', ' Hello, I can help. ');
  assert.deepEqual(next, [
    { author: 'user', text: 'Act 1 line' },
    { author: 'human_agent', text: 'Hello, I can help.' },
  ]);
});

// Covers: Stage2-UI-HitlActionMapping
test('resolveHitlActionSpec maps allowed action keys to labels', () => {
  assert.equal(resolveHitlActionSpec('freeze_card')?.label, 'Confirm & Freeze Card');
  assert.equal(resolveHitlActionSpec('reverse_fee')?.label, 'Confirm & Reverse Latest Fee');
  assert.equal(resolveHitlActionSpec('update_limit')?.label, 'Confirm & Apply Limit Update');
  assert.equal(resolveHitlActionSpec(''), null);
  assert.equal(resolveHitlActionSpec('unknown_action'), null);
});

// Covers: Stage2-UI-PreserveParticipantsOnUpdate
test('mergeCompanionProactiveState preserves participant names when partial update omits one', () => {
  const prev = {
    conversation_name: 'projects/p/locations/global/conversations/c1',
    end_user_participant: 'projects/p/locations/global/conversations/c1/participants/eu1',
    human_agent_participant: 'projects/p/locations/global/conversations/c1/participants/ha1',
    guidance_cards: [],
    suggested_reply: '',
    pubsub_message_ids: [],
  };
  const partialUpdate = {
    conversation_name: 'projects/p/locations/global/conversations/c1',
    end_user_participant: 'projects/p/locations/global/conversations/c1/participants/eu1',
    human_agent_participant: '',
    guidance_cards: [
      { title: 'KYC SOP', condition: 'Start', action_text: 'Verify DOB', suggested_action_key: '' },
    ],
    suggested_reply: 'How can I help?',
    pubsub_message_ids: ['m1'],
  };
  const next = mergeCompanionProactiveState(prev, partialUpdate);
  assert.equal(next.end_user_participant, prev.end_user_participant);
  assert.equal(next.human_agent_participant, prev.human_agent_participant);
  assert.equal(next.guidance_cards.length, 1);
  assert.equal(next.suggested_reply, 'How can I help?');
});

// Covers: Stage2-UI-Act2SpeakerAlignmentAndDivider
test('getTranscriptSpeakerPresentation places Customer left and Bank speakers right', () => {
  assert.equal(getTranscriptSpeakerPresentation('user').side, 'left');
  assert.equal(getTranscriptSpeakerPresentation('user').label, 'Customer');
  assert.equal(getTranscriptSpeakerPresentation('human_agent').side, 'right');
  assert.equal(getTranscriptSpeakerPresentation('human_agent').label, 'Specialist');
  assert.equal(getTranscriptSpeakerPresentation('agent').side, 'right');
  assert.equal(getTranscriptSpeakerPresentation('agent').label, 'AI Assistant');

  assert.equal(resolveTakeoverDividerIndex([], 0), -1);
  assert.equal(resolveTakeoverDividerIndex([{ author: 'user', text: 'Hi' }], 1), -1);
  assert.equal(
    resolveTakeoverDividerIndex(
      [
        { author: 'user', text: 'Act 1' },
        { author: 'human_agent', text: 'Act 2' },
      ],
      1,
    ),
    1,
  );
});

// Covers: Stage2-UI-PartitionCompanionCards
test('partitionCompanionGuidanceCards separates guidance cards and deduplicated action cards', () => {
  const cards = [
    {
      title: 'Specialist Guidance',
      condition: '',
      action_text: 'Deliver Reg E disclosure.',
      suggested_action_key: '',
    },
    {
      title: 'Specialist Guidance',
      condition: '',
      action_text: 'Freeze card ending in 3065.',
      suggested_action_key: 'freeze_card',
    },
    {
      title: 'Duplicate Action',
      condition: '',
      action_text: 'Freeze the compromised card now.',
      suggested_action_key: 'freeze_card',
    },
  ];
  const { guidanceCards, actionCards } = partitionCompanionGuidanceCards(cards);
  assert.equal(guidanceCards.length, 1);
  assert.equal(actionCards.length, 1);
  assert.equal(actionCards[0].suggested_action_key, 'freeze_card');
  assert.equal(actionCards[0].actionSpec.label, 'Confirm & Freeze Card');
});

// Covers: PR335-MustFix1-SafeCanonicalMoneyAndNegativeFee
test('safe Money helpers format canonical Money and never throw on malformed values', () => {
  assert.equal(formatSafeMoney({ amount_minor: 1100000, currency_code: 'USD' }), '$11,000.00');
  assert.equal(formatSafeMoney(null), '—');
  assert.equal(formatSafeMoney({}), '—');
  assert.equal(formatSafeMoney({ amount_minor: 100, currency_code: 'ZZZ' }), '—');

  assert.equal(formatSafeLedgerAmount({ amount_minor: -2900, currency_code: 'USD' }), '$29.00');
  assert.equal(formatSafeLedgerAmount({ amount_minor: 22338, currency_code: 'USD' }), '$223.38');
  assert.equal(formatSafeLedgerAmount({}), '—');

  assert.equal(isNegativeMoney({ amount_minor: -2900, currency_code: 'USD' }), true);
  assert.equal(isNegativeMoney({ amount_minor: 22338, currency_code: 'USD' }), false);
  assert.equal(isNegativeMoney(null), false);
});

// Covers: PR335-MustFix2And3-AttemptTokenGuard
test('isAttemptCurrent returns true only when mounted and attempt token matches', () => {
  assert.equal(isAttemptCurrent(3, 3, true), true);
  assert.equal(isAttemptCurrent(4, 3, true), false);
  assert.equal(isAttemptCurrent(3, 3, false), false);
});

// Covers: PR335-337Nit11-SpeechRestartCap
test('shouldStopSpeechRestart caps persistent audio-capture and network errors', () => {
  assert.equal(shouldStopSpeechRestart('not-allowed', 1, 3), true);
  assert.equal(shouldStopSpeechRestart('service-not-allowed', 1, 3), true);
  assert.equal(shouldStopSpeechRestart('audio-capture', 1, 3), false);
  assert.equal(shouldStopSpeechRestart('audio-capture', 2, 3), false);
  assert.equal(shouldStopSpeechRestart('audio-capture', 3, 3), true);
  assert.equal(shouldStopSpeechRestart('network', 3, 3), true);
  assert.equal(shouldStopSpeechRestart('no-speech', 10, 3), false);
});

// Covers: PR335-337Nit12-SingleFireAbandonClaim
test('claimPendingEscalationId fires at most once and never after human join', () => {
  const unjoinedRef = { current: 'esc-123' };
  assert.equal(claimPendingEscalationId(unjoinedRef, false), 'esc-123');
  assert.equal(unjoinedRef.current, null);
  assert.equal(claimPendingEscalationId(unjoinedRef, false), null);

  const joinedRef = { current: 'esc-456' };
  assert.equal(claimPendingEscalationId(joinedRef, true), null);
  assert.equal(joinedRef.current, null);
});
