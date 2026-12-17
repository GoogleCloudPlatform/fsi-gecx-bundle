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

import React, { useState } from 'react';
import {
  AlertCircle, CheckCircle2, Mic, Send, ShieldCheck, Sparkles, Zap,
} from 'lucide-react';
import { isNegativeMoney, partitionCompanionGuidanceCards } from '../../utils/agentAssistHelpers.js';

function findLatestFeeTransaction(transactions = []) {
  const negativeTxs = transactions.filter((tx) => isNegativeMoney(tx?.money));
  return (
    negativeTxs.find((tx) => String(tx.description || '').toLowerCase().includes('fee'))
    || negativeTxs[0]
    || null
  );
}

function getSttBadge(speechStatus) {
  if (speechStatus === 'listening') {
    return {
      label: 'Live STT: Listening',
      className: 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-700/60',
    };
  }
  if (speechStatus === 'unsupported' || speechStatus === 'error') {
    return {
      label: 'Live STT: Text Fallback',
      className: 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-700/60',
    };
  }
  return {
    label: 'Live STT: Standby',
    className: 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700',
  };
}

export default function CompanionAssistPanel({
  companionState, isConnected, isStartingAssist, assistError, speechStatus, speechError,
  transactions, customerAccount, limitInput, isProcessing, executedActions,
  onFreezeCard, onReverseFee, onUpdateLimit, onMarkActionExecuted, onSubmitUtterance,
}) {
  const [manualRole, setManualRole] = useState('END_USER');
  const [manualText, setManualText] = useState('');

  const { guidanceCards, actionCards } = partitionCompanionGuidanceCards(companionState?.guidance_cards || []);
  const suggestedReply = companionState?.suggested_reply || '';
  const sttBadge = getSttBadge(speechStatus);
  const latestFeeTx = findLatestFeeTransaction(transactions);
  const allActionsExecuted = actionCards.length > 0
    && actionCards.every((c) => executedActions?.has?.(c.actionSpec.key));

  const handleManualSubmit = async (event) => {
    event.preventDefault();
    const trimmed = manualText.trim();
    if (!trimmed) return;
    setManualText('');
    await onSubmitUtterance(manualRole, trimmed);
  };

  const executeHitlAction = async (actionKey) => {
    let succeeded = false;
    if (actionKey === 'freeze_card') succeeded = Boolean(await onFreezeCard());
    else if (actionKey === 'reverse_fee' && latestFeeTx) succeeded = Boolean(await onReverseFee(latestFeeTx.id));
    else if (actionKey === 'update_limit' && limitInput) succeeded = Boolean(await onUpdateLimit());
    if (succeeded) onMarkActionExecuted(actionKey);
  };

  const isActionDisabled = (actionKey) => {
    if (isProcessing) return true;
    if (actionKey === 'freeze_card') return customerAccount?.cards?.[0]?.status !== 'ACTIVE';
    if (actionKey === 'reverse_fee') return !latestFeeTx;
    if (actionKey === 'update_limit') return !limitInput;
    return false;
  };

  return (
    <aside className="rounded-3xl border border-indigo-200/80 dark:border-indigo-900/60 bg-white dark:bg-slate-900/70 shadow-sm overflow-hidden flex flex-col">
      <div className="px-5 py-4 bg-gradient-to-r from-indigo-50/90 via-white to-slate-50 dark:from-indigo-950/40 dark:via-slate-900 dark:to-slate-900 border-b border-indigo-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="p-1.5 rounded-xl bg-indigo-600/10 text-indigo-600 dark:text-indigo-400">
            <ShieldCheck className="w-4 h-4" />
          </div>
          <span className="text-xs font-extrabold uppercase tracking-wider text-slate-800 dark:text-slate-100">
            AGENT ASSIST COMPANION
          </span>
        </div>
        <span
          className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-bold border ${sttBadge.className}`}
          title={speechError || undefined}
        >
          <Mic className="w-3 h-3" />
          {sttBadge.label}
        </span>
      </div>

      <div className="p-5 space-y-5 flex-1">
        {isStartingAssist && (
          <p className="text-xs text-indigo-600 dark:text-indigo-400 italic">
            Backfilling pre-escalation transcript and initializing Companion Agent...
          </p>
        )}

        {assistError && (
          <div className="rounded-xl border border-red-200 dark:border-red-800/50 bg-red-50 dark:bg-red-950/30 px-3 py-2 text-xs text-red-700 dark:text-red-300 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{assistError}</span>
          </div>
        )}

        {!isConnected ? (
          <div className="rounded-2xl border border-dashed border-slate-200 dark:border-slate-800 p-6 text-center text-xs text-slate-500 dark:text-slate-400">
            Select an inbound escalation and click <span className="font-bold text-indigo-600 dark:text-indigo-400">Accept Takeover</span> to stream live SOP guidance, voice cues, and manual supervisor actions.
          </div>
        ) : (
          <>
            <section className="space-y-2.5">
              <div className="flex items-center justify-between">
                <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Proactive Guidance
                </h3>
                <span className="text-[9px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300 border border-indigo-200/80 dark:border-indigo-800/50">
                  PROACTIVE GUIDANCE
                </span>
              </div>
              <div className="max-h-[220px] overflow-y-auto space-y-2.5 pr-1 scrollbar-thin">
                {guidanceCards.length === 0 && !isStartingAssist ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 italic">
                    Listening for customer context and policy triggers...
                  </p>
                ) : (
                  guidanceCards.map((card, index) => (
                    <div
                      key={`${card.title}-${index}`}
                      data-testid="companion-guidance-card"
                      className="rounded-xl border border-slate-200 dark:border-slate-800 border-l-4 border-l-indigo-500 bg-slate-50/70 dark:bg-slate-950/40 p-3 space-y-1.5"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <h4 className="text-xs font-bold text-slate-900 dark:text-slate-100">{card.title}</h4>
                        {card.condition && (
                          <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 font-semibold shrink-0">
                            {card.condition}
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">{card.action_text}</p>
                    </div>
                  ))
                )}
              </div>
            </section>

            {suggestedReply && (
              <section className="space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-amber-500" />
                    Suggested Response
                  </h3>
                  <span className="text-[9px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800/50">
                    SUGGESTED RESPONSE
                  </span>
                </div>
                <div className="rounded-xl border border-amber-200 dark:border-amber-800/60 bg-amber-50/70 dark:bg-amber-950/20 p-3.5">
                  <p className="text-xs text-slate-800 dark:text-slate-100 leading-relaxed font-medium">
                    {suggestedReply}
                  </p>
                </div>
              </section>
            )}

            <section className="space-y-2.5">
              <div className="space-y-0.5">
                <div className="flex items-center justify-between">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                    <Zap className="w-3.5 h-3.5 text-indigo-500" />
                    Manual Supervisor Actions
                  </h3>
                  <span className={`text-[9px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded-full border ${
                    allActionsExecuted
                      ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/50'
                      : 'bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300 border-indigo-200 dark:border-indigo-800/50'
                  }`}>
                    {allActionsExecuted ? 'EXECUTED' : 'ACTION REQUIRED'}
                  </span>
                </div>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  Runs directly as a supervisor account action (not a customer-confirmed proposal).
                </p>
              </div>
              {actionCards.length === 0 ? (
                <p className="text-xs text-slate-500 dark:text-slate-400 italic">
                  No account action required yet.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {actionCards.map((card) => {
                    const { actionSpec } = card;
                    const executed = Boolean(executedActions?.has?.(actionSpec.key));
                    return (
                      <div
                        key={actionSpec.key}
                        data-testid="companion-action-card"
                        className="rounded-xl border border-indigo-200/80 dark:border-indigo-800/50 bg-indigo-50/40 dark:bg-indigo-950/20 p-3.5 space-y-2.5"
                      >
                        <div className="space-y-1">
                          <h4 className="text-xs font-bold text-slate-900 dark:text-slate-100">{card.title}</h4>
                          <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">{card.action_text}</p>
                        </div>
                        <button
                          type="button"
                          onClick={() => void executeHitlAction(actionSpec.key)}
                          disabled={executed || isActionDisabled(actionSpec.key)}
                          className={`w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold text-white transition-all ${
                            executed
                              ? 'bg-emerald-600 cursor-default shadow-sm'
                              : 'bg-indigo-600 hover:bg-indigo-500 shadow-sm shadow-indigo-500/20 active:scale-[0.99] cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed'
                          }`}
                        >
                          {executed && <CheckCircle2 className="w-4 h-4" />}
                          {actionSpec.label}
                        </button>
                        {actionSpec.key === 'update_limit' && !limitInput && !executed && (
                          <p className="text-[10px] text-amber-600 dark:text-amber-400">
                            Enter limit amount in Quick Actions first.
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </>
        )}
      </div>

      {isConnected && (
        <form
          onSubmit={handleManualSubmit}
          className="px-5 py-3.5 bg-slate-50/80 dark:bg-slate-950/40 border-t border-slate-200 dark:border-slate-800 flex items-center gap-2"
        >
          <select
            aria-label="Utterance speaker role"
            value={manualRole}
            onChange={(event) => setManualRole(event.target.value)}
            className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-xs font-semibold text-slate-700 dark:text-slate-200"
          >
            <option value="END_USER">Customer</option>
            <option value="HUMAN_AGENT">Specialist</option>
          </select>
          <input
            type="text"
            value={manualText}
            onChange={(event) => setManualText(event.target.value)}
            placeholder="Send manual transcript turn..."
            className="h-9 flex-1 min-w-0 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs text-slate-800 dark:text-slate-200 focus:outline-none focus:border-indigo-500"
          />
          <button
            type="submit"
            disabled={!manualText.trim()}
            aria-label="Send manual utterance"
            className="inline-flex items-center justify-center h-9 px-3 rounded-lg bg-slate-800 dark:bg-indigo-600 hover:bg-slate-700 dark:hover:bg-indigo-500 text-white text-xs font-bold disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer shrink-0"
          >
            <Send className="w-3.5 h-3.5" />
          </button>
        </form>
      )}
    </aside>
  );
}
