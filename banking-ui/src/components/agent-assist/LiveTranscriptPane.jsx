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

import React, { useEffect, useRef } from 'react';
import {
  getTranscriptSpeakerPresentation,
  resolveTakeoverDividerIndex,
} from '../../utils/agentAssistHelpers.js';

function resolveBubblePresentation(role) {
  if (role === 'customer') {
    return {
      header: 'CUSTOMER',
      bubbleClass:
        'bg-white dark:bg-slate-900/90 text-slate-800 dark:text-slate-100 rounded-bl-none border border-slate-200 dark:border-slate-700/70 border-l-4 border-l-amber-400 dark:border-l-amber-500 shadow-xs',
      headerClass: 'text-amber-700 dark:text-amber-300',
    };
  }
  if (role === 'specialist') {
    return {
      header: 'SPECIALIST (YOU)',
      bubbleClass: 'bg-indigo-600 text-white rounded-br-none shadow-sm',
      headerClass: 'text-indigo-100',
    };
  }
  return {
    header: 'AI ASSISTANT · PRE-ESCALATION',
    bubbleClass:
      'bg-slate-100 dark:bg-slate-800/80 text-slate-800 dark:text-slate-200 rounded-br-none border border-slate-200 dark:border-slate-700',
    headerClass: 'text-slate-500 dark:text-slate-400',
  };
}

export default function LiveTranscriptPane({
  transcript = [],
  preEscalationCount = 0,
  expanded = false,
}) {
  const scrollRef = useRef(null);
  const dividerIndex = resolveTakeoverDividerIndex(transcript, preEscalationCount);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [transcript]);

  return (
    <div
      ref={scrollRef}
      id="live-chat-history"
      className={`flex flex-col border border-slate-200 dark:border-slate-800/80 rounded-2xl p-4 bg-slate-50/50 dark:bg-slate-950/20 overflow-y-auto scrollbar-thin ${
        expanded ? 'h-[340px] max-h-[360px]' : 'max-h-[330px]'
      }`}
    >
      <span className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider mb-3 block">
        {expanded ? 'Live Conversation' : 'Conversation History'}
      </span>
      <div className="space-y-3">
        {!transcript || transcript.length === 0 ? (
          <p className="text-xs text-slate-500 italic">No chat history recorded.</p>
        ) : (
          transcript.map((msg, index) => {
            const { side, role } = getTranscriptSpeakerPresentation(msg.author);
            const { header, bubbleClass, headerClass } = resolveBubblePresentation(role);
            const isRight = side === 'right';
            return (
              <React.Fragment key={index}>
                {index === dividerIndex && (
                  <div className="flex items-center gap-3 py-1.5" role="separator">
                    <div className="h-px flex-1 bg-indigo-200 dark:bg-indigo-800/60" />
                    <span className="text-[9px] font-extrabold tracking-widest uppercase px-2.5 py-0.5 rounded-full bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800/60">
                      LIVE SPECIALIST TAKEOVER
                    </span>
                    <div className="h-px flex-1 bg-indigo-200 dark:bg-indigo-800/60" />
                  </div>
                )}
                <div className={`flex ${isRight ? 'justify-end' : 'justify-start'}`}>
                  <div className={`max-w-[85%] rounded-xl px-3.5 py-2.5 text-xs ${bubbleClass}`}>
                    <p className={`text-[9px] uppercase tracking-wider font-bold mb-1 ${headerClass}`}>
                      {header}
                    </p>
                    <p className="leading-relaxed">{msg.text}</p>
                  </div>
                </div>
              </React.Fragment>
            );
          })
        )}
      </div>
    </div>
  );
}
