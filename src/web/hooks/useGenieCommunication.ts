/**
 * Genie Communication Hook
 *
 * Composed hook that integrates all communication functionality
 * for use in ContextAwareUI
 */

import { useCallback, useEffect } from 'react';
import { useLiveKitConnection, ConnectionStatus } from './useLiveKitConnection';
import { useAudioManager } from './useAudioManager';
import { useSpeechRecognition } from './useSpeechRecognition';
import { useMessageQueue } from './useMessageQueue';

export interface GenieCommunicationConfig {
  liveKitUrl: string;
  token: string;
  roomName: string;
  wakeWords?: string[];
  interruptWords?: string[];
  onAgentMessage?: (text: string) => void;
  onConnectionStateChange?: (state: ConnectionStatus) => void;
}

export interface GenieCommunicationState {
  // Connection
  isConnected: boolean;
  isReconnecting: boolean;
  connectionError: string | null;
  latency: number;

  // Audio
  isRecording: boolean;
  isPlaying: boolean;
  audioVolume: number;
  hasAudioPermission: boolean | null;

  // Speech
  isListeningForWakeWord: boolean;
  lastDetectedWakeWord: string | null;
  transcript: string;

  // Messages
  pendingMessageCount: number;
}

export interface GenieCommunicationActions {
  connect: () => Promise<void>;
  disconnect: () => Promise<void>;
  sendMessage: (text: string, metadata?: Record<string, unknown>) => string;
  toggleMicrophone: () => Promise<void>;
  bargeIn: () => Promise<void>;
  setArmed: (armed: boolean) => void;
}

export function useGenieCommunication(
  config: GenieCommunicationConfig
): {
  state: GenieCommunicationState;
  actions: GenieCommunicationActions;
} {
  // Connection management
  const { room, state: connState, connect, disconnect } = useLiveKitConnection({
    url: config.liveKitUrl,
    token: config.token,
    roomName: config.roomName,
  });

  // Audio management
  const {
    state: audioState,
    requestPermission: requestAudioPermission,
    startRecording,
    stopRecording,
    triggerBargeIn,
  } = useAudioManager(room, { sampleRate: 16000 });

  // Speech recognition
  const { state: speechState, setArmed } = useSpeechRecognition(
    {
      wakeWords: config.wakeWords,
      interruptWords: config.interruptWords,
    },
    {
      onWakeWord: () => {
        // Open mic gate when wake word detected
        startRecording();
      },
      onInterruptWord: (word) => {
        // Trigger barge-in
        triggerBargeIn('keyword_detected', word);
      },
    }
  );

  // Message queue
  const { state: queueState, enqueueMessage } = useMessageQueue(room);

  // Send text message
  const sendMessage = useCallback(
    (text: string, metadata?: Record<string, unknown>) => {
      return enqueueMessage(text, metadata);
    },
    [enqueueMessage]
  );

  // Toggle microphone
  const toggleMicrophone = useCallback(async () => {
    if (audioState.isRecording) {
      stopRecording();
      setArmed(true); // Re-arm wake word detection
    } else {
      await requestAudioPermission();
      startRecording();
      setArmed(false); // Disable wake word while actively listening
    }
  }, [
    audioState.isRecording,
    requestAudioPermission,
    startRecording,
    stopRecording,
    setArmed,
  ]);

  // Manual barge-in
  const bargeIn = useCallback(async () => {
    await triggerBargeIn('user_interrupt');
  }, [triggerBargeIn]);

  // Connect on mount
  useEffect(() => {
    connect();
    return () => {
      disconnect();
    };
  }, [connect, disconnect]);

  // Notify state changes
  useEffect(() => {
    config.onConnectionStateChange?.(connState.status);
  }, [connState.status, config.onConnectionStateChange]);

  return {
    state: {
      isConnected: connState.status === 'connected',
      isReconnecting: connState.status === 'reconnecting',
      connectionError: connState.error?.message || null,
      latency: connState.metrics.latency,
      isRecording: audioState.isRecording,
      isPlaying: audioState.isPlaying,
      audioVolume: audioState.volume,
      hasAudioPermission: audioState.hasPermission,
      isListeningForWakeWord: speechState.isArmed,
      lastDetectedWakeWord: speechState.lastDetectedWord,
      transcript: speechState.transcript,
      pendingMessageCount: queueState.pendingCount,
    },
    actions: {
      connect,
      disconnect,
      sendMessage,
      toggleMicrophone,
      bargeIn,
      setArmed,
    },
  };
}
