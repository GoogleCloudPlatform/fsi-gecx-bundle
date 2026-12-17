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

// Staff-facing labels for the proposal state banking recorded at handoff.
const STATUS_LABELS = {
  PROPOSED: 'prepared, not yet presented',
  PRESENTED: 'presented, awaiting customer decision',
  CONFIRMED: 'confirmed, not executed',
  COMMITTING: 'execution in progress; check the outcome before acting',
  COMMITTED: 'completed',
  DECLINED: 'declined by customer',
  INVALIDATED: 'withdrawn',
  EXPIRED: 'expired',
};

/**
 * Describe the offer that was on the table when the customer was escalated.
 *
 * Returns null when the escalation carries no proposal context. The text
 * comes only from banking-authored fields; the server stays authoritative.
 */
export function describeEscalationOffer(proposal) {
  if (!proposal || typeof proposal !== 'object') return null;
  if (proposal.disposition === 'CLOSEOUT_FAILED') {
    return 'Offer state unknown: automatic close-out failed. Any pending offer expires on its own.';
  }
  const summary = typeof proposal.customer_safe_summary === 'string'
    ? proposal.customer_safe_summary.trim()
    : '';
  if (!summary) return null;
  const withdrawnAtHandoff = proposal.disposition === 'INVALIDATED';
  const status = withdrawnAtHandoff
    ? `withdrawn at handoff (was ${STATUS_LABELS[proposal.status_before] ?? 'unresolved'})`
    : STATUS_LABELS[proposal.status] ?? 'status unavailable';
  return `${summary} (${status})`;
}
