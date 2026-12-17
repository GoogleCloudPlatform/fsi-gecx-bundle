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

import { useCallback, useEffect, useRef, useState } from 'react';
import useBrowserSpeechRecognition from './useBrowserSpeechRecognition.js';
import {
  completeAgentAssistSession, getAgentAssistStatus, pollAgentAssistSession,
  sendAgentAssistUtterance, startAgentAssistSession,
} from '../utils/agentAssistApi.js';
import {
  appendLiveTranscriptEntry, isAgentAssistUiEnabled, isAttemptCurrent,
  mergeCompanionGuidanceCards, mergeCompanionProactiveState,
} from '../utils/agentAssistHelpers.js';
import { DataChannelEvent } from '../utils/constants.js';

export default function useSupervisorAgentAssist({ selectedEscalation, isConnected, roomRef }) {
  const [agentAssistEnabled, setAgentAssistEnabled] = useState(false);
  const [liveTranscript, setLiveTranscript] = useState([]);
  const [preEscalationCount, setPreEscalationCount] = useState(0);
  const [companionState, setCompanionState] = useState(null);
  const [assistError, setAssistError] = useState('');
  const [isStartingAssist, setIsStartingAssist] = useState(false);
  const [executedActions, setExecutedActions] = useState(() => new Set());
  const agentAssistEnabledRef = useRef(false);
  const companionStateRef = useRef(null);
  const sessionAttemptRef = useRef(0);
  const isMountedRef = useRef(true);

  useEffect(() => {
    agentAssistEnabledRef.current = agentAssistEnabled;
    companionStateRef.current = companionState;
  }, [agentAssistEnabled, companionState]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      sessionAttemptRef.current += 1;
      const conversationName = companionStateRef.current?.conversation_name;
      companionStateRef.current = null;
      if (conversationName) {
        completeAgentAssistSession({ conversation_name: conversationName }).catch((err) => {
          console.error('Failed to complete Agent Assist session on unmount:', err);
        });
      }
    };
  }, []);

  useEffect(() => {
    if (!isAgentAssistUiEnabled(typeof window !== 'undefined' ? window.env : undefined)) {
      setAgentAssistEnabled(false);
      return undefined;
    }
    let cancelled = false;
    getAgentAssistStatus()
      .then((res) => { if (!cancelled && isMountedRef.current) setAgentAssistEnabled(res?.enabled === true); })
      .catch(() => { if (!cancelled && isMountedRef.current) setAgentAssistEnabled(false); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (isConnected) return;
    const initial = Array.isArray(selectedEscalation?.transcript) ? selectedEscalation.transcript : [];
    setLiveTranscript(initial);
    setPreEscalationCount(initial.length);
  }, [selectedEscalation, isConnected]);

  const dispatchUtteranceToCompanion = useCallback(async (participantRole, text) => {
    const state = companionStateRef.current;
    if (!agentAssistEnabledRef.current || !state?.conversation_name) return;
    const participantName = participantRole === 'END_USER' ? state.end_user_participant : state.human_agent_participant;
    if (!participantName) return;
    const attemptId = sessionAttemptRef.current;
    try {
      const updated = await sendAgentAssistUtterance({
        conversation_name: state.conversation_name,
        participant_name: participantName,
        participant_role: participantRole,
        text,
        end_user_participant: state.end_user_participant || '',
        human_agent_participant: state.human_agent_participant || '',
      });
      if (!isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) return;
      setCompanionState((prev) => (
        prev?.conversation_name === state.conversation_name ? mergeCompanionProactiveState(prev, updated) : prev
      ));
    } catch (err) {
      if (!isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) return;
      console.error('Failed to send utterance to Agent Assist:', err);
      setAssistError(err?.response?.data?.detail || 'Failed to sync utterance with Agent Assist.');
    }
  }, []);

  const broadcastTranscriptTurn = useCallback((author, text) => {
    const participant = roomRef?.current?.localParticipant;
    if (!participant) return;
    const payload = new TextEncoder().encode(JSON.stringify({ type: DataChannelEvent.TRANSCRIPT, author, text }));
    participant.publishData(payload, { reliable: true }).catch((err) => {
      console.error('Failed to broadcast supervisor transcript:', err);
    });
  }, [roomRef]);

  const handleSupervisorSpeech = useCallback((text) => {
    if (!isMountedRef.current) return;
    const trimmed = text.trim();
    if (!trimmed) return;
    setLiveTranscript((prev) => appendLiveTranscriptEntry(prev, 'human_agent', trimmed));
    broadcastTranscriptTurn('human_agent', trimmed);
    void dispatchUtteranceToCompanion('HUMAN_AGENT', trimmed);
  }, [broadcastTranscriptTurn, dispatchUtteranceToCompanion]);

  const { status: speechStatus, error: speechError } = useBrowserSpeechRecognition({
    enabled: Boolean(isConnected && agentAssistEnabled),
    language: 'en-US',
    onFinalTranscript: handleSupervisorSpeech,
  });

  const startAssistForEscalation = useCallback(async (esc) => {
    if (!agentAssistEnabledRef.current || !esc) return;
    const attemptId = ++sessionAttemptRef.current;
    setIsStartingAssist(true);
    setAssistError('');
    setExecutedActions(new Set());
    try {
      const started = await startAgentAssistSession({
        escalation_id: esc.id,
        customer_id: esc.customer_id,
        reason: esc.reason || 'Human specialist takeover requested',
        transcript: Array.isArray(esc.transcript) ? esc.transcript : [],
      });
      if (!isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) {
        if (started?.conversation_name) {
          completeAgentAssistSession({ conversation_name: started.conversation_name }).catch((err) => {
            console.error('Failed to complete stale Agent Assist session:', err);
          });
        }
        return;
      }
      const initial = {
        ...started,
        guidance_cards: mergeCompanionGuidanceCards([], started?.guidance_cards || []),
        suggested_reply: started?.suggested_reply || '',
      };
      companionStateRef.current = initial;
      setCompanionState(initial);
    } catch (err) {
      if (!isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) return;
      console.error('Failed to start Agent Assist session:', err);
      setAssistError(err?.response?.data?.detail || 'Unable to start Agent Assist session.');
    } finally {
      if (isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) {
        setIsStartingAssist(false);
      }
    }
  }, []);

  const handleRemoteDataPacket = useCallback((payload) => {
    if (!isMountedRef.current) return;
    try {
      const event = JSON.parse(new TextDecoder().decode(payload));
      if (event?.type === DataChannelEvent.TRANSCRIPT && event?.author === 'user' && typeof event?.text === 'string') {
        const trimmed = event.text.trim();
        if (!trimmed) return;
        setLiveTranscript((prev) => appendLiveTranscriptEntry(prev, 'user', trimmed));
        void dispatchUtteranceToCompanion('END_USER', trimmed);
      }
    } catch { /* Ignore unrelated data channel packets. */ }
  }, [dispatchUtteranceToCompanion]);

  const submitManualUtterance = useCallback(async (role, text) => {
    const trimmed = typeof text === 'string' ? text.trim() : '';
    if (!trimmed) return;
    const author = role === 'END_USER' ? 'user' : 'human_agent';
    setLiveTranscript((prev) => appendLiveTranscriptEntry(prev, author, trimmed));
    if (author === 'human_agent') broadcastTranscriptTurn('human_agent', trimmed);
    await dispatchUtteranceToCompanion(role, trimmed);
  }, [broadcastTranscriptTurn, dispatchUtteranceToCompanion]);

  const activeConversationName = companionState?.conversation_name || '';
  const activeEndUserParticipant = companionState?.end_user_participant || '';
  const activeHumanAgentParticipant = companionState?.human_agent_participant || '';

  useEffect(() => {
    if (!isConnected || !agentAssistEnabled || !activeConversationName) return undefined;
    let cancelled = false;
    let timer = null;
    const attemptId = sessionAttemptRef.current;
    const runPoll = async () => {
      try {
        const data = await pollAgentAssistSession({
          conversation_name: activeConversationName,
          end_user_participant: activeEndUserParticipant,
          human_agent_participant: activeHumanAgentParticipant,
        });
        if (!cancelled && isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) {
          setCompanionState((prev) => (
            prev?.conversation_name === activeConversationName ? mergeCompanionProactiveState(prev, data) : prev
          ));
        }
      } catch (err) {
        if (!cancelled && isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) {
          console.error('Failed to poll Agent Assist session:', err);
        }
      } finally {
        if (!cancelled && isAttemptCurrent(sessionAttemptRef.current, attemptId, isMountedRef.current)) {
          timer = window.setTimeout(runPoll, 3000);
        }
      }
    };
    timer = window.setTimeout(runPoll, 3000);
    return () => {
      cancelled = true;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [activeConversationName, activeEndUserParticipant, activeHumanAgentParticipant, agentAssistEnabled, isConnected]);

  const completeAssistSession = useCallback(() => {
    sessionAttemptRef.current += 1;
    const conversationName = companionStateRef.current?.conversation_name;
    companionStateRef.current = null;
    setCompanionState(null);
    setIsStartingAssist(false);
    setPreEscalationCount(0);
    setExecutedActions(new Set());
    setAssistError('');
    if (conversationName) {
      completeAgentAssistSession({ conversation_name: conversationName }).catch((err) => {
        console.error('Failed to complete Agent Assist session:', err);
      });
    }
  }, []);

  const markActionExecuted = useCallback((actionKey) => {
    if (!actionKey) return;
    setExecutedActions((prev) => { const next = new Set(prev); next.add(actionKey); return next; });
  }, []);

  return {
    agentAssistEnabled, liveTranscript, preEscalationCount, companionState, assistError,
    isStartingAssist, speechStatus, speechError, executedActions, markActionExecuted,
    startAssistForEscalation, handleRemoteDataPacket, submitManualUtterance, completeAssistSession,
  };
}
