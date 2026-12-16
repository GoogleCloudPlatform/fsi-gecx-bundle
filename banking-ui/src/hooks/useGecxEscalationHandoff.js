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
import { appendLiveTranscriptEntry } from '../utils/agentAssistHelpers.js';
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
  refreshCreditCardData, handleOperationalVoiceEvent, startDisconnectCountdown, onHandoffEnd,
}) {
  const [isHandoffActive, setIsHandoffActive] = useState(false);
  const [isHumanJoined, setIsHumanJoined] = useState(false);
  const humanJoinedRef = useRef(false);
  const activeEscalationIdRef = useRef(null);
  const leaveTimerRef = useRef(null);
  const isConnectingHandoffRef = useRef(false);
  const micEnabledRef = useRef(micEnabled);
  const selectedAudioInputIdRef = useRef(selectedAudioInputId);

  useEffect(() => {
    micEnabledRef.current = micEnabled;
    selectedAudioInputIdRef.current = selectedAudioInputId;
  }, [micEnabled, selectedAudioInputId]);

  const resetHandoffState = useCallback(() => {
    if (leaveTimerRef.current) {
      window.clearTimeout(leaveTimerRef.current);
      leaveTimerRef.current = null;
    }
    humanJoinedRef.current = false;
    activeEscalationIdRef.current = null;
    isConnectingHandoffRef.current = false;
    setIsHumanJoined(false);
    setIsHandoffActive(false);
  }, []);

  useEffect(() => () => { if (leaveTimerRef.current) window.clearTimeout(leaveTimerRef.current); }, []);

  const handleFinalCustomerSpeech = useCallback((text) => {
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

  const connectToHandoffRoom = useCallback(async (payload) => {
    let room = null;
    try {
      room = new Room({ adaptiveStream: true, dynacast: true });
      roomRef.current = room;
      const markHumanJoined = (participant) => {
        if (!participant?.identity?.startsWith('agent-human') || humanJoinedRef.current) return;
        humanJoinedRef.current = true;
        setIsHumanJoined(true);
        setIsHumanAgentActive(true);
        const friendlyName = formatFriendlyAgentName(participant.identity);
        setHumanAgentName(friendlyName);
        setTranscripts((prev) => [...prev, { author: 'system', text: `Representative ${friendlyName} joined the session.` }]);
      };

      room.on(RoomEvent.TrackSubscribed, (track) => { if (track.kind === 'audio') document.body.appendChild(track.attach()); });
      room.on(RoomEvent.TrackUnsubscribed, (track) => { track.detach().forEach((el) => el.remove()); });
      room.on(RoomEvent.ParticipantConnected, markHumanJoined);
      room.on(RoomEvent.ParticipantDisconnected, (participant) => {
        if (!participant?.identity?.startsWith('agent-human')) return;
        setIsHumanJoined(false);
        setIsHumanAgentActive(false);
        setTranscripts((prev) => [...prev, { author: 'system', text: 'Representative left. Session closing...' }]);
        leaveTimerRef.current = window.setTimeout(() => onHandoffEnd?.(), 3000);
      });
      room.on(RoomEvent.DataReceived, (data) => {
        if (roomRef.current !== room) return;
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
            setHighlightedTxId(event.id);
            setTranscripts((prev) => [...prev, { author: 'system', text: 'Representative highlighted a transaction.' }]);
            window.setTimeout(() => setHighlightedTxId(null), 4000);
          } else if (event.type === DataChannelEvent.SESSION_END) {
            startDisconnectCountdown();
          } else if (event.type === DataChannelEvent.TRANSCRIPT) {
            setTranscripts((prev) => mergeGecxTranscript(prev, event));
          }
        } catch (err) {
          console.error('Error parsing handoff data channel packet:', err);
        }
      });
      room.on(RoomEvent.Disconnected, () => {
        const escalationId = activeEscalationIdRef.current;
        const joined = humanJoinedRef.current;
        resetHandoffState();
        if (!joined && escalationId) {
          abandonEscalation(escalationId).catch((err) => console.warn('Failed to abandon escalation:', err));
        }
        setIsConnected(false);
        setIsHumanAgentActive(false);
        setHumanAgentName('');
        setTranscripts((prev) => [...prev, { author: 'system', text: 'Disconnected from voice room.' }]);
      });

      await room.connect(window.env?.LIVEKIT_URL || 'ws://localhost:7880', payload.livekit_token);
      for (const participant of room.remoteParticipants.values()) markHumanJoined(participant);
      await room.localParticipant.setMicrophoneEnabled(
        micEnabledRef.current,
        microphoneConstraints(selectedAudioInputIdRef.current).audio,
      );
      setIsConnected(true);
    } catch (err) {
      console.error('Failed to connect to LiveKit handoff room:', err);
      setErrorMessage(microphoneErrorMessage(err));
      if (room) {
        try { room.disconnect(); } catch { /* Ignore disconnect errors during cleanup. */ }
        if (roomRef.current === room) roomRef.current = null;
      }
      if (activeEscalationIdRef.current && !humanJoinedRef.current) {
        abandonEscalation(activeEscalationIdRef.current).catch((abandonErr) => {
          console.warn('Failed to abandon escalation:', abandonErr);
        });
      }
      resetHandoffState();
    } finally {
      isConnectingHandoffRef.current = false;
      setIsConnecting(false);
    }
  }, [
    handleOperationalVoiceEvent, onHandoffEnd, refreshCreditCardData, resetHandoffState,
    roomRef, setAvailableCredit, setClearedBalance, setCreditLimit, setErrorMessage,
    setHighlightedTxId, setHumanAgentName, setIsConnected, setIsConnecting,
    setIsHumanAgentActive, setTranscripts, startDisconnectCountdown, voiceLocaleRef,
  ]);

  const handleGecxEscalation = useCallback((payload) => {
    if (isConnectingHandoffRef.current || !payload?.livekit_token || !payload?.room_name) return;
    isConnectingHandoffRef.current = true;
    humanJoinedRef.current = false;
    activeEscalationIdRef.current = payload.escalation_id || null;
    setIsHandoffActive(true);
    setIsConnecting(true);
    setTranscripts((prev) => [...prev, { author: 'system', text: 'Transferring you to a human specialist... Waiting for representative to join.' }]);
    cleanupGecxSession({ drainPlayout: true, onDrained: () => { void connectToHandoffRoom(payload); } });
  }, [cleanupGecxSession, connectToHandoffRoom, setIsConnecting, setTranscripts]);

  return { isHandoffActive, speechStatus, handleGecxEscalation, resetHandoffState };
}
