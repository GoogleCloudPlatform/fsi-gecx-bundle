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
import { Room, RoomEvent } from 'livekit-client';
import useBrowserSpeechRecognition from './useBrowserSpeechRecognition.js';
import { abandonEscalation } from '../utils/agentAssistApi.js';
import { appendLiveTranscriptEntry, isAttemptCurrent } from '../utils/agentAssistHelpers.js';
import { DataChannelEvent } from '../utils/constants.js';
import { microphoneConstraints, microphoneErrorMessage } from '../utils/gecxAudio.js';
import { mergeGecxTranscript } from '../utils/gecxTranscript.js';
import { formatMoney } from '../utils/money.js';

function formatFriendlyAgentName(identity) {
  const namePart = String(identity || '').replace('agent-human-', '').split('@')[0] || 'Specialist';
  return namePart.split(/[._-]/).filter(Boolean).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

export default function useGecxEscalationHandoff({
  roomRef, cleanupGecxSession, selectedAudioInputId, micEnabled, voiceLocale, voiceLocaleRef,
  setIsConnected, setIsConnecting, setIsHumanAgentActive, setHumanAgentName, setTranscripts,
  setErrorMessage, setCreditLimit, setAvailableCredit, setClearedBalance, setHighlightedTxId,
  refreshCreditCardData, handleOperationalVoiceEvent,
}) {
  const [isHandoffActive, setIsHandoffActive] = useState(false);
  const [isHumanJoined, setIsHumanJoined] = useState(false);
  const [handoffSignal, setHandoffSignal] = useState(null);
  const handoffSignalSeqRef = useRef(0);
  const humanJoinedRef = useRef(false);
  const activeEscalationIdRef = useRef(null);
  const leaveTimerRef = useRef(null);
  const highlightTimerRef = useRef(null);
  const isConnectingHandoffRef = useRef(false);
  const handoffAttemptRef = useRef(0);
  const isMountedRef = useRef(true);
  const micEnabledRef = useRef(micEnabled);
  const selectedAudioInputIdRef = useRef(selectedAudioInputId);

  useEffect(() => {
    micEnabledRef.current = micEnabled;
    selectedAudioInputIdRef.current = selectedAudioInputId;
  }, [micEnabled, selectedAudioInputId]);

  const clearTimers = useCallback(() => {
    if (leaveTimerRef.current) {
      window.clearTimeout(leaveTimerRef.current);
      leaveTimerRef.current = null;
    }
    if (highlightTimerRef.current) {
      window.clearTimeout(highlightTimerRef.current);
      highlightTimerRef.current = null;
    }
  }, []);

  const abandonPendingEscalationIfUnjoined = useCallback(() => {
    const id = activeEscalationIdRef.current;
    const joined = humanJoinedRef.current;
    activeEscalationIdRef.current = null;
    if (!id || joined) return;
    abandonEscalation(id).catch((err) => console.warn('Failed to abandon escalation:', err));
  }, []);

  const resetHandoffState = useCallback(({ abandonIfPending = false } = {}) => {
    handoffAttemptRef.current += 1;
    clearTimers();
    if (abandonIfPending) abandonPendingEscalationIfUnjoined();
    humanJoinedRef.current = false;
    activeEscalationIdRef.current = null;
    isConnectingHandoffRef.current = false;
    if (isMountedRef.current) {
      setIsHumanJoined(false);
      setIsHandoffActive(false);
      setHandoffSignal(null);
      setIsConnecting(false);
    }
  }, [abandonPendingEscalationIfUnjoined, clearTimers, setIsConnecting]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      handoffAttemptRef.current += 1;
      clearTimers();
      abandonPendingEscalationIfUnjoined();
      const activeRoom = roomRef.current;
      if (activeRoom) {
        activeRoom.removeAllListeners?.();
        try { activeRoom.disconnect(); } catch { /* Ignore disconnect errors during unmount. */ }
        roomRef.current = null;
      }
    };
  }, [abandonPendingEscalationIfUnjoined, clearTimers, roomRef]);

  const handleFinalCustomerSpeech = useCallback((text) => {
    if (!isMountedRef.current) return;
    setTranscripts((prev) => appendLiveTranscriptEntry(prev, 'user', text));
    const room = roomRef.current;
    if (!room?.localParticipant) return;
    const payload = new TextEncoder().encode(JSON.stringify({ type: DataChannelEvent.TRANSCRIPT, author: 'user', text }));
    room.localParticipant.publishData(payload, { reliable: true }).catch((err) => {
      console.error('Failed to publish customer speech transcript:', err);
    });
  }, [roomRef, setTranscripts]);

  const { status: speechStatus } = useBrowserSpeechRecognition({
    enabled: isHandoffActive && isHumanJoined && micEnabled,
    language: voiceLocale || 'en-US',
    onFinalTranscript: handleFinalCustomerSpeech,
  });

  const cleanupStaleRoom = useCallback((room) => {
    if (room) {
      room.removeAllListeners?.();
      room.localParticipant?.setMicrophoneEnabled?.(false).catch(() => {});
      try { room.disconnect(); } catch { /* Ignore disconnect errors during stale cleanup. */ }
      if (roomRef.current === room) roomRef.current = null;
    }
    abandonPendingEscalationIfUnjoined();
  }, [abandonPendingEscalationIfUnjoined, roomRef]);

  const connectToHandoffRoom = useCallback(async (payload, attemptId) => {
    const isCurrent = () => isAttemptCurrent(handoffAttemptRef.current, attemptId, isMountedRef.current);
    if (!isCurrent()) {
      abandonPendingEscalationIfUnjoined();
      return;
    }
    let room = null;
    try {
      room = new Room({ adaptiveStream: true, dynacast: true });
      roomRef.current = room;
      const markHumanJoined = (participant) => {
        if (!isCurrent() || !participant?.identity?.startsWith('agent-human') || humanJoinedRef.current) return;
        humanJoinedRef.current = true;
        setIsHumanJoined(true);
        setIsHumanAgentActive(true);
        const friendlyName = formatFriendlyAgentName(participant.identity);
        setHumanAgentName(friendlyName);
        setTranscripts((prev) => [...prev, { author: 'system', text: `Representative ${friendlyName} joined the session.` }]);
      };

      room.on(RoomEvent.TrackSubscribed, (track) => { if (isCurrent() && track.kind === 'audio') document.body.appendChild(track.attach()); });
      room.on(RoomEvent.TrackUnsubscribed, (track) => { track.detach().forEach((el) => el.remove()); });
      room.on(RoomEvent.ParticipantConnected, markHumanJoined);
      room.on(RoomEvent.ParticipantDisconnected, (participant) => {
        if (!isCurrent() || !participant?.identity?.startsWith('agent-human')) return;
        setIsHumanJoined(false);
        setIsHumanAgentActive(false);
        setTranscripts((prev) => [...prev, { author: 'system', text: 'Representative left. Session closing...' }]);
        leaveTimerRef.current = window.setTimeout(() => {
          if (isCurrent()) setHandoffSignal({ type: 'end', seq: ++handoffSignalSeqRef.current });
        }, 3000);
      });
      room.on(RoomEvent.DataReceived, (data) => {
        if (!isCurrent() || roomRef.current !== room) return;
        try {
          const event = JSON.parse(new TextDecoder().decode(data));
          if (handleOperationalVoiceEvent(event)) return;
          if (event.type === DataChannelEvent.LIMIT_UPDATED) {
            if (event.credit_limit) setCreditLimit(event.credit_limit);
            if (event.available_credit) setAvailableCredit(event.available_credit);
            refreshCreditCardData().catch(console.error);
            const amt = event.credit_limit ? ` to ${formatMoney(event.credit_limit, voiceLocaleRef.current)}` : '';
            setTranscripts((prev) => [...prev, { author: 'system', text: `ACCOUNT UPDATE: Credit limit updated${amt}.` }]);
          } else if (event.type === DataChannelEvent.FEE_REVERSED) {
            if (event.cleared_balance) setClearedBalance(event.cleared_balance);
            if (event.available_credit) setAvailableCredit(event.available_credit);
            refreshCreditCardData().catch(console.error);
            setTranscripts((prev) => [...prev, { author: 'system', text: 'LEDGER UPDATE: Late fee reversed. Available credit adjusted.' }]);
          } else if (event.type === DataChannelEvent.HIGHLIGHT_TRANSACTION && typeof event.id === 'string' && /^[a-zA-Z0-9\-_]{8,64}$/.test(event.id)) {
            if (highlightTimerRef.current) window.clearTimeout(highlightTimerRef.current);
            setHighlightedTxId(event.id);
            setTranscripts((prev) => [...prev, { author: 'system', text: 'Representative highlighted a transaction.' }]);
            highlightTimerRef.current = window.setTimeout(() => {
              highlightTimerRef.current = null;
              if (isMountedRef.current) setHighlightedTxId(null);
            }, 4000);
          } else if (event.type === DataChannelEvent.SESSION_END) {
            setHandoffSignal({ type: 'countdown', seq: ++handoffSignalSeqRef.current });
          } else if (event.type === DataChannelEvent.TRANSCRIPT) {
            setTranscripts((prev) => mergeGecxTranscript(prev, event));
          }
        } catch (err) {
          console.error('Error parsing handoff data channel packet:', err);
        }
      });
      room.on(RoomEvent.Disconnected, () => {
        if (!isCurrent()) return;
        abandonPendingEscalationIfUnjoined();
        resetHandoffState();
        setIsConnected(false);
        setIsHumanAgentActive(false);
        setHumanAgentName('');
        setTranscripts((prev) => [...prev, { author: 'system', text: 'Disconnected from voice room.' }]);
      });

      await room.connect(window.env?.LIVEKIT_URL || 'ws://localhost:7880', payload.livekit_token);
      if (!isCurrent()) { cleanupStaleRoom(room); return; }
      for (const participant of room.remoteParticipants.values()) markHumanJoined(participant);
      await room.localParticipant.setMicrophoneEnabled(
        micEnabledRef.current,
        microphoneConstraints(selectedAudioInputIdRef.current).audio,
      );
      if (!isCurrent()) { cleanupStaleRoom(room); return; }
      setIsConnected(true);
    } catch (err) {
      console.error('Failed to connect to LiveKit handoff room:', err);
      if (isCurrent()) setErrorMessage(microphoneErrorMessage(err));
      cleanupStaleRoom(room);
      if (isCurrent()) resetHandoffState();
    } finally {
      if (isCurrent()) {
        isConnectingHandoffRef.current = false;
        setIsConnecting(false);
      }
    }
  }, [
    abandonPendingEscalationIfUnjoined, cleanupStaleRoom, handleOperationalVoiceEvent,
    refreshCreditCardData, resetHandoffState, roomRef, setAvailableCredit, setClearedBalance,
    setCreditLimit, setErrorMessage, setHighlightedTxId, setHumanAgentName, setIsConnected,
    setIsConnecting, setIsHumanAgentActive, setTranscripts, voiceLocaleRef,
  ]);

  const handleGecxEscalation = useCallback((payload) => {
    if (isConnectingHandoffRef.current || !payload?.livekit_token || !payload?.room_name) return;
    const attemptId = ++handoffAttemptRef.current;
    isConnectingHandoffRef.current = true;
    humanJoinedRef.current = false;
    activeEscalationIdRef.current = payload.escalation_id || null;
    setIsHandoffActive(true);
    setIsConnecting(true);
    setTranscripts((prev) => [...prev, { author: 'system', text: 'Transferring you to a human specialist... Waiting for representative to join.' }]);
    cleanupGecxSession({
      drainPlayout: true,
      onDrained: () => {
        if (!isAttemptCurrent(handoffAttemptRef.current, attemptId, isMountedRef.current)) {
          abandonPendingEscalationIfUnjoined();
          return;
        }
        void connectToHandoffRoom(payload, attemptId);
      },
    });
  }, [abandonPendingEscalationIfUnjoined, cleanupGecxSession, connectToHandoffRoom, setIsConnecting, setTranscripts]);

  return { isHandoffActive, speechStatus, handleGecxEscalation, resetHandoffState, handoffSignal };
}
