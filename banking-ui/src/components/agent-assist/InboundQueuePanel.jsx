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
import { CheckCircle2 } from 'lucide-react';

function EscalationCard({ esc, selected, isConnected, onSelect, compact = false }) {
  return (
    <div
      onClick={() => !isConnected && onSelect(esc)}
      className={`${compact ? 'p-3 rounded-xl' : 'p-4 rounded-2xl'} border text-sm cursor-pointer transition-all duration-300 ${
        selected
          ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-950/20 text-slate-900 dark:text-slate-100'
          : 'border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/30 hover:border-slate-300 dark:hover:border-slate-700'
      } ${isConnected ? 'opacity-50 cursor-not-allowed' : ''}`}
    >
      <div className="flex justify-between items-start mb-1.5 gap-2">
        <span className="font-bold text-slate-800 dark:text-slate-200 font-mono text-xs truncate">
          {esc.customer_id}
        </span>
        <span className="text-[10px] bg-red-50 dark:bg-red-950/50 text-red-600 dark:text-red-400 px-2 py-0.5 rounded border border-red-200 dark:border-red-800/30 font-bold uppercase tracking-wider shrink-0">
          Needs Help
        </span>
      </div>
      <p className={`text-xs text-slate-600 dark:text-slate-400 italic mb-1.5 ${compact ? 'line-clamp-1' : 'line-clamp-2'}`}>
        "{esc.reason}"
      </p>
      <div className="flex justify-between items-center text-[10px] text-slate-400 dark:text-slate-500 gap-2">
        <span className="truncate">Room: {esc.room_name}</span>
        <span className="shrink-0">{new Date(esc.created_at).toLocaleTimeString()}</span>
      </div>
    </div>
  );
}

export default function InboundQueuePanel({
  escalations = [],
  selectedEscalation,
  isConnected,
  onSelectEscalation,
  variant = 'sidebar',
}) {
  if (variant === 'strip') {
    return (
      <div
        id="inbound-request-queue"
        className="mb-6 bg-white dark:bg-slate-900/50 backdrop-blur border border-slate-200 dark:border-slate-800 rounded-2xl px-5 py-3.5 shadow-sm"
      >
        {escalations.length === 0 ? (
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span className="font-bold uppercase tracking-wider">Inbound Request Queue (0)</span>
            <span className="inline-flex items-center gap-1.5 italic">
              <CheckCircle2 size={15} className="text-emerald-500" />
              All clear!
            </span>
          </div>
        ) : (
          <div className="space-y-3">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Inbound Request Queue ({escalations.length})
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {escalations.map((esc) => (
                <EscalationCard key={esc.id} esc={esc} selected={selectedEscalation?.id === esc.id} isConnected={isConnected} onSelect={onSelectEscalation} compact />
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <div
      className="bg-white dark:bg-slate-900/50 backdrop-blur border border-slate-200 dark:border-slate-800 rounded-3xl p-6 flex flex-col justify-between min-h-[500px] shadow-sm"
      id="inbound-request-queue"
    >
      <div>
        <h2 className="text-md font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-4 border-b border-slate-200 dark:border-slate-800 pb-2">
          Inbound Request Queue ({escalations.length})
        </h2>
        <div className="space-y-3 max-h-[400px] overflow-y-auto pr-1">
          {escalations.length === 0 ? (
            <div className="text-center py-12 text-slate-500 italic">
              <CheckCircle2 size={36} className="mx-auto text-emerald-500/50 mb-3" />
              No pending escalations. All clear!
            </div>
          ) : (
            escalations.map((esc) => (
              <EscalationCard key={esc.id} esc={esc} selected={selectedEscalation?.id === esc.id} isConnected={isConnected} onSelect={onSelectEscalation} />
            ))
          )}
        </div>
      </div>
    </div>
  );
}
