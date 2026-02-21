/**
 * Audio Manager Hook
 *
 * Handles browser audio capture using Web Audio API and MediaRecorder:
 * - Microphone input with permission handling
 * - Audio buffering for streaming
 * - Audio playback with barge-in support
 * - Sample rate conversion
 */

import { useRef, useCallback, useState, useEffect } from 'react';
import { Room } from 'livekit-client';
import {
  AudioChunkMessage,
  AudioStreamControlMessage,
  BargeInMessage,
  generateMessageId,
} from '@/types/messages';

export interface AudioConfig {
  sampleRate?: number;
  bufferSize?: number;
  codec?: 'opus' | 'pcm';
}

export interface AudioState {
  isRecording: boolean;
  isPlaying: boolean;
  hasPermission: boolean | null;
  volume: number;
}

export function useAudioManager(room: Room | null, config: AudioConfig = {}) {
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const audioBufferRef = useRef<Uint8Array[]>([]);
  const sequenceNumberRef = useRef(0);
  const animationFrameRef = useRef<number | null>(null);

  const [state, setState] = useState<AudioState>({
    isRecording: false,
    isPlaying: false,
    hasPermission: null,
    volume: 0,
  });

  // Request microphone permission
  const requestPermission = useCallback(async (): Promise<boolean> => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((track) => track.stop());
      setState((prev) => ({ ...prev, hasPermission: true }));
      return true;
    } catch (err) {
      console.error('[AudioManager] Permission denied:', err);
      setState((prev) => ({ ...prev, hasPermission: false }));
      return false;
    }
  }, []);

  // Monitor audio volume
  const monitorVolume = useCallback(() => {
    if (!analyserRef.current) return;

    const dataArray = new Uint8Array(analyserRef.current.frequencyBinCount);
    analyserRef.current.getByteFrequencyData(dataArray);

    const average = dataArray.reduce((a, b) => a + b, 0) / dataArray.length;
    const normalizedVolume = average / 255;

    setState((prev) => ({ ...prev, volume: normalizedVolume }));

    animationFrameRef.current = requestAnimationFrame(monitorVolume);
  }, []);

  // Start audio recording
  const startRecording = useCallback(async () => {
    if (!room) {
      console.error('[AudioManager] No room connection');
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: config.sampleRate || 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });

      // Set up Web Audio API for volume monitoring
      audioContextRef.current = new AudioContext({
        sampleRate: config.sampleRate || 16000,
      });

      const source = audioContextRef.current.createMediaStreamSource(stream);
      analyserRef.current = audioContextRef.current.createAnalyser();
      analyserRef.current.fftSize = 256;
      source.connect(analyserRef.current);

      // Set up MediaRecorder for streaming
      const mimeType =
        config.codec === 'opus' && MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
          ? 'audio/webm;codecs=opus'
          : 'audio/webm';

      mediaRecorderRef.current = new MediaRecorder(stream, {
        mimeType,
        audioBitsPerSecond: 32000,
      });

      // Send start message
      const startMessage: AudioStreamControlMessage = {
        type: 'user_audio_start',
        timestamp: Date.now(),
        messageId: generateMessageId(),
        sampleRate: config.sampleRate || 16000,
        channels: 1,
        codec: config.codec || 'opus',
      };

      const encoder = new TextEncoder();
      await room.localParticipant.publishData(encoder.encode(JSON.stringify(startMessage)), {
        reliable: true,
      });

      // Handle audio data
      mediaRecorderRef.current.ondataavailable = async (event) => {
        if (event.data.size === 0) return;

        const arrayBuffer = await event.data.arrayBuffer();
        const uint8Array = new Uint8Array(arrayBuffer);

        // Buffer audio chunks
        audioBufferRef.current.push(uint8Array);

        // Send chunk
        const chunkMessage: AudioChunkMessage = {
          type: 'user_audio_chunk',
          timestamp: Date.now(),
          messageId: generateMessageId(),
          chunk: uint8Array,
          sequenceNumber: sequenceNumberRef.current++,
          sampleRate: config.sampleRate || 16000,
          channels: 1,
        };

        try {
          await room.localParticipant.publishData(encoder.encode(JSON.stringify(chunkMessage)), {
            reliable: false, // Audio can be lossy
          });
        } catch (err) {
          console.error('[AudioManager] Failed to send audio chunk:', err);
        }
      };

      mediaRecorderRef.current.start(100); // Collect data every 100ms
      setState((prev) => ({ ...prev, isRecording: true }));

      // Start volume monitoring
      monitorVolume();
    } catch (err) {
      console.error('[AudioManager] Failed to start recording:', err);
    }
  }, [room, config.sampleRate, config.codec, monitorVolume]);

  // Stop audio recording
  const stopRecording = useCallback(async () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
      mediaRecorderRef.current.stream.getTracks().forEach((track) => track.stop());
    }

    if (audioContextRef.current) {
      await audioContextRef.current.close();
      audioContextRef.current = null;
    }

    if (animationFrameRef.current) {
      cancelAnimationFrame(animationFrameRef.current);
      animationFrameRef.current = null;
    }

    // Send end message
    if (room) {
      const endMessage: AudioStreamControlMessage = {
        type: 'user_audio_end',
        timestamp: Date.now(),
        messageId: generateMessageId(),
      };

      const encoder = new TextEncoder();
      await room.localParticipant.publishData(encoder.encode(JSON.stringify(endMessage)), {
        reliable: true,
      });
    }

    audioBufferRef.current = [];
    sequenceNumberRef.current = 0;
    setState((prev) => ({ ...prev, isRecording: false, volume: 0 }));
  }, [room]);

  // Trigger barge-in (interrupt audio playback)
  const triggerBargeIn = useCallback(
    async (reason: BargeInMessage['reason'], detectedWord?: string) => {
      if (!room) {
        console.error('[AudioManager] No room connection for barge-in');
        return;
      }

      const bargeInMessage: BargeInMessage = {
        type: 'barge_in',
        timestamp: Date.now(),
        messageId: generateMessageId(),
        reason,
        detectedWord,
      };

      try {
        const encoder = new TextEncoder();
        await room.localParticipant.publishData(encoder.encode(JSON.stringify(bargeInMessage)), {
          reliable: true,
        });

        console.log('[AudioManager] Barge-in triggered:', reason, detectedWord);
      } catch (err) {
        console.error('[AudioManager] Failed to send barge-in:', err);
      }
    },
    [room]
  );

  // Cleanup
  useEffect(() => {
    return () => {
      stopRecording();
    };
  }, [stopRecording]);

  return {
    state,
    requestPermission,
    startRecording,
    stopRecording,
    triggerBargeIn,
  };
}
