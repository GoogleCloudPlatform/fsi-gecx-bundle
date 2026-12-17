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

import { useEffect, useRef, useState } from 'react';
import { shouldStopSpeechRestart } from '../utils/agentAssistHelpers.js';

const RESTART_BACKOFF_MS = 300;
const MAX_CONSECUTIVE_ERRORS = 3;

export default function useBrowserSpeechRecognition({ enabled, language = 'en-US', onFinalTranscript }) {
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState('');
  const onFinalRef = useRef(onFinalTranscript);
  const enabledRef = useRef(enabled);
  const consecutiveErrorsRef = useRef(0);

  useEffect(() => {
    onFinalRef.current = onFinalTranscript;
    enabledRef.current = enabled;
  }, [enabled, onFinalTranscript]);

  useEffect(() => {
    consecutiveErrorsRef.current = 0;
    if (!enabled) {
      setStatus('idle');
      setError('');
      return undefined;
    }

    const RecognitionCtor =
      typeof window !== 'undefined' ? window.SpeechRecognition || window.webkitSpeechRecognition : null;
    if (!RecognitionCtor) {
      setStatus('unsupported');
      setError('Browser speech recognition is unavailable.');
      return undefined;
    }

    let cancelled = false;
    let stopped = false;
    let restartTimer = null;
    const recognition = new RecognitionCtor();
    recognition.continuous = true;
    recognition.interimResults = false;
    recognition.lang = language || 'en-US';

    recognition.onstart = () => {
      if (!cancelled) {
        setStatus('listening');
        setError('');
      }
    };

    recognition.onresult = (event) => {
      if (cancelled || !event?.results) return;
      if (event.results.length > 0) {
        consecutiveErrorsRef.current = 0;
      }
      for (let i = event.resultIndex || 0; i < event.results.length; i += 1) {
        const result = event.results[i];
        if (!result?.isFinal) continue;
        const transcript = result[0]?.transcript?.trim();
        if (transcript) onFinalRef.current?.(transcript);
      }
    };

    recognition.onerror = (event) => {
      if (cancelled) return;
      const errCode = event?.error || 'speech_error';
      if (errCode === 'audio-capture' || errCode === 'network') {
        consecutiveErrorsRef.current += 1;
      }
      if (shouldStopSpeechRestart(errCode, consecutiveErrorsRef.current, MAX_CONSECUTIVE_ERRORS)) {
        stopped = true;
        setStatus('error');
        setError(
          errCode === 'not-allowed' || errCode === 'service-not-allowed'
            ? 'Microphone speech recognition permission denied.'
            : 'Speech recognition stopped after repeated audio/network errors.',
        );
      } else if (errCode !== 'no-speech' && errCode !== 'aborted') {
        setStatus('error');
        setError(errCode);
      }
    };

    recognition.onend = () => {
      if (cancelled || !enabledRef.current || stopped) return;
      restartTimer = window.setTimeout(() => {
        if (cancelled || !enabledRef.current || stopped) return;
        try { recognition.start(); } catch { /* Ignore InvalidStateError if already started. */ }
      }, RESTART_BACKOFF_MS);
    };

    try {
      recognition.start();
    } catch (err) {
      setStatus('error');
      setError(err?.message || 'Failed to start speech recognition.');
    }

    return () => {
      cancelled = true;
      if (restartTimer) window.clearTimeout(restartTimer);
      recognition.onstart = null;
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
      try { recognition.stop(); } catch { /* Ignore stop errors during teardown. */ }
    };
  }, [enabled, language]);

  return { status, error };
}
