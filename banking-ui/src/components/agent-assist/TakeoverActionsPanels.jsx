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

import React from 'react';
import { MousePointerClick, Sparkles } from 'lucide-react';
import AnalyticsButton from '../AnalyticsButton.jsx';
import {
  formatSafeLedgerAmount,
  formatSafeMoney,
  isNegativeMoney,
} from '../../utils/agentAssistHelpers.js';

export function CoBrowseControlPanel({
  isConnected,
  transactions = [],
  highlightedTxId,
  isProcessing,
  onHighlightTransaction,
  onReverseFee,
  compact = false,
}) {
  return (
    <div
      className={`flex flex-col border border-slate-200 dark:border-slate-800/80 rounded-2xl p-4 bg-slate-50/50 dark:bg-slate-950/20 ${
        compact ? 'max-h-[230px]' : 'max-h-[330px]'
      }`}
      id="cobrowse-control-panel"
    >
      <div className="flex items-center gap-1.5 mb-3">
        <Sparkles size={13} className="text-yellow-500 dark:text-yellow-400 animate-pulse" />
        <span className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
          Co-Browsing Control Panel
        </span>
      </div>
      <div className="space-y-2 overflow-y-auto flex-grow pr-1 scrollbar-thin">
        {!isConnected ? (
          <div className="text-center py-8 text-slate-400 dark:text-slate-500 italic text-xs">
            Accept the call to unlock co-browsing and highlight items.
          </div>
        ) : transactions.length === 0 ? (
          <p className="text-xs text-slate-500 italic">No transactions available to highlight.</p>
        ) : (
          transactions.map((tx) => {
            const isHighlighted = highlightedTxId === tx.id;
            return (
              <div
                key={tx.id}
                className={`flex justify-between items-center p-2 rounded-xl border transition-all duration-300 ${
                  isHighlighted
                    ? 'border-yellow-500 bg-yellow-500/10'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/30 text-slate-800 dark:text-slate-300'
                }`}
              >
                <div className="max-w-[65%]">
                  <p className="font-semibold text-[11px] truncate">{tx.description}</p>
                  <span className="text-[9px] text-slate-400 dark:text-slate-500">
                    {formatSafeLedgerAmount(tx?.money)}
                  </span>
                </div>
                <div className="flex gap-1.5 shrink-0">
                  <AnalyticsButton
                    analyticsId="agent_support_dashboard_highlight"
                    onClick={() => onHighlightTransaction(tx.id)}
                    className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 active:scale-90 transition-all flex items-center gap-1 text-[10px] font-bold shadow-sm"
                  >
                    <MousePointerClick size={12} className="text-yellow-500 dark:text-yellow-400" />
                    Highlight
                  </AnalyticsButton>
                  {isNegativeMoney(tx?.money) && (
                    <AnalyticsButton
                      analyticsId="agent_support_dashboard_reverse_charge"
                      onClick={() => onReverseFee(tx.id)}
                      disabled={isProcessing}
                      className="p-1.5 rounded-lg border border-emerald-200 dark:border-emerald-800/80 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-600 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 disabled:opacity-50 disabled:cursor-not-allowed active:scale-90 transition-all text-[10px] font-bold shadow-sm"
                    >
                      Reverse Charge
                    </AnalyticsButton>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

export function SupervisorQuickActions({
  customerAccount,
  limitInput,
  onLimitInputChange,
  isProcessing,
  onFreezeCard,
  onUpdateLimit,
  compact = false,
}) {
  return (
    <div
      className={compact ? 'flex flex-col justify-between gap-2.5' : 'border-t border-slate-200 dark:border-slate-800 pt-4 mt-2'}
      id="supervisor-quick-actions"
    >
      <span className={`text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider block ${compact ? 'mb-0.5' : 'mb-3'}`}>
        Supervisor Quick Actions
      </span>
      <div className={compact ? 'flex flex-col gap-3 h-full justify-between' : 'grid grid-cols-1 md:grid-cols-2 gap-6'}>
        <div className={`flex items-center justify-between ${compact ? 'p-3.5' : 'p-4'} rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/30 gap-3`}>
          <div>
            <h4 className="text-xs font-bold text-slate-800 dark:text-slate-200">Card Status Control</h4>
            <p className="text-[10px] text-slate-500 dark:text-slate-400 mt-1">
              Current Status:{' '}
              <span className={`font-mono font-bold ${customerAccount?.cards?.[0]?.status === 'ACTIVE' ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}`}>
                {customerAccount?.cards?.[0]?.status || 'ACTIVE'}
              </span>
            </p>
          </div>
          <AnalyticsButton
            analyticsId="agent_support_dashboard_freeze_credit_card"
            onClick={onFreezeCard}
            disabled={isProcessing || customerAccount?.cards?.[0]?.status !== 'ACTIVE'}
            className="px-3.5 py-2 rounded-xl text-xs font-bold border border-red-500/20 bg-red-50 dark:bg-red-950/20 text-red-600 dark:text-red-400 hover:bg-red-100 dark:hover:bg-red-900/20 disabled:opacity-50 disabled:cursor-not-allowed transition-all active:scale-95 shadow-sm shrink-0"
          >
            Freeze Credit Card
          </AnalyticsButton>
        </div>

        <div className={`flex items-center justify-between ${compact ? 'p-3.5' : 'p-4'} rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/30 gap-3`}>
          <div>
            <h4 className="text-xs font-bold text-slate-800 dark:text-slate-200">Credit Limit Adjustment</h4>
            <p className="text-[10px] text-slate-500 dark:text-slate-400 mt-1">
              Current Limit:{' '}
              <span className="font-mono font-bold text-indigo-600 dark:text-indigo-400">
                {formatSafeMoney(customerAccount?.credit_limit ?? null)}
              </span>
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <div className="relative">
              <span className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[11px] text-slate-400 dark:text-slate-500 font-bold">$</span>
              <input
                type="number"
                value={limitInput}
                onChange={(e) => onLimitInputChange(e.target.value)}
                placeholder="Amount"
                disabled={isProcessing}
                className="w-24 pl-5 pr-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-200 text-xs font-mono focus:outline-none focus:border-slate-400 dark:focus:border-slate-700"
              />
            </div>
            <AnalyticsButton
              analyticsId="agent_support_dashboard_update"
              onClick={onUpdateLimit}
              disabled={isProcessing || !limitInput}
              className="px-3.5 py-2 rounded-xl text-xs font-bold text-white bg-indigo-600 hover:bg-indigo-500 disabled:bg-indigo-950/50 disabled:text-indigo-600 disabled:cursor-not-allowed transition-all active:scale-95 shadow-md"
            >
              Update
            </AnalyticsButton>
          </div>
        </div>
      </div>
    </div>
  );
}
