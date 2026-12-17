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

import { describeEscalationOffer } from '../src/utils/escalationProposalContext.js';

const SUMMARY = 'Raise your limit from $5,000.00 to $6,000.00.';

test('an offer withdrawn at handoff names its prior state', () => {
  assert.equal(
    describeEscalationOffer({
      disposition: 'INVALIDATED',
      status_before: 'PRESENTED',
      status: 'INVALIDATED',
      customer_safe_summary: SUMMARY,
    }),
    `${SUMMARY} (withdrawn at handoff (was presented, awaiting customer decision))`,
  );
});

test('an untouched offer reports its current state', () => {
  assert.equal(
    describeEscalationOffer({
      disposition: 'UNCHANGED',
      status: 'COMMITTING',
      customer_safe_summary: SUMMARY,
    }),
    `${SUMMARY} (execution in progress; check the outcome before acting)`,
  );
});

test('a failed close-out is surfaced instead of hidden', () => {
  assert.match(
    describeEscalationOffer({ disposition: 'CLOSEOUT_FAILED' }),
    /close-out failed/,
  );
});

test('no proposal context renders nothing', () => {
  assert.equal(describeEscalationOffer(null), null);
  assert.equal(describeEscalationOffer({ disposition: 'UNCHANGED', status: 'EXPIRED' }), null);
});
