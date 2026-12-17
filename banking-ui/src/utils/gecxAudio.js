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

export function connectSilentPcmSink(audioContext, workletNode) {
  const sinkNode = audioContext.createGain();
  sinkNode.gain.value = 0;
  workletNode.connect(sinkNode);
  sinkNode.connect(audioContext.destination);
  return sinkNode;
}

export function pcmFrameForMicrophoneState(rawBuffer, microphoneEnabled) {
  if (microphoneEnabled) return rawBuffer;
  return new ArrayBuffer(rawBuffer.byteLength);
}

export function remainingPlayoutSeconds(currentTime, nextPlayoutTime, activeSourceCount) {
  if (!Number.isFinite(currentTime) || !Number.isFinite(nextPlayoutTime)) return 0;
  if (activeSourceCount <= 0) return 0;
  return Math.max(0, nextPlayoutTime - currentTime);
}

export function persistAudioDeviceSelection(storageKey, deviceId) {
  if (deviceId) {
    localStorage.setItem(storageKey, deviceId);
  } else {
    localStorage.removeItem(storageKey);
  }
}

export function microphoneConstraints(deviceId) {
  return {
    audio: {
      ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
      channelCount: 1,
      echoCancellation: true,
      // Preserve speech energy through browser resampling. CES performs the
      // negotiated stream's noise suppression; a second browser gate was
      // clipping peaks and discarding short customer utterances.
      noiseSuppression: false,
      autoGainControl: false,
    },
  };
}

export function microphoneErrorMessage(error) {
  if (error?.name === 'NotAllowedError') {
    return 'Microphone permission denied. Enable microphone access in browser settings.';
  }
  if (error?.name === 'NotFoundError' || error?.name === 'OverconstrainedError') {
    return 'The selected microphone is no longer available. Choose another audio input and try again.';
  }
  return 'Failed to access the selected microphone or establish the call connection.';
}
