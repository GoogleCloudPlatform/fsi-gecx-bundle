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

const RESTART_BACKOFF_MS = 300;

export default function useBrowserSpeechRecognition({ enabled, language = 'en-US', onFinalTranscript }) {
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState('');
  const onFinalRef = useRef(onFinalTranscript);
  const enabledRef = useRef(enabled);

  useEffect(() => {
    onFinalRef.current = onFinalTranscript;
    enabledRef.current = enabled;
  }, [enabled, onFinalTranscript]);

  useEffect(() => {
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
    let fatalError = false;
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
      for (let i = event.resultIndex || 0; i < event.results.length; i += 1) {
        const result = event.results[i];
        if (!result?.isFinal) continue;
        const transcript = result[0]?.transcript?.trim();
        if (transcript) onFinalRef.current?.(transcript);
      }
    };

    recognition.onerror = (event) => {
      if (cancelled) return;
      const code = event?.error || 'speech_error';
      if (code === 'not-allowed' || code === 'service-not-allowed') {
        fatalError = true;
        setStatus('error');
        setError('Microphone speech recognition permission denied.');
      } else if (code !== 'no-speech' && code !== 'aborted') {
        setStatus('error');
        setError(code);
      }
    };

    recognition.onend = () => {
      if (cancelled || !enabledRef.current || fatalError) return;
      restartTimer = window.setTimeout(() => {
        if (cancelled || !enabledRef.current || fatalError) return;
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
