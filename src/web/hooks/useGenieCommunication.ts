/**
 * Genie Communication Hook
 *
 * Composed hook that integrates all communication functionality
 * for use in ContextAwareUI
 * 
 * UPDATED: Now accepts an optional existing Room instance to prevent
 * duplicate connections when used inside LiveKitRoom context.
 */

import { useCallback, useEffect } from 'react';
import { Room, DataPacket_Kind, RoomEvent } from 'livekit-client';
import { useLiveKitConnection, ConnectionStatus } from './useLiveKitConnection';
import { useAudioManager } from './useAudioManager';
import { useSpeechRecognition } from './useSpeechRecognition';
import { useMessageQueue } from './useMessageQueue';
import { ChatMessage, isChatMessage } from '@/types/messages';

export interface GenieCommunicationConfig {
  liveKitUrl: string;
  token: string;
  roomName: string;
  wakeWords?: string[];
  interruptWords?: string[];
  onAgentMessage?: (text: string, metadata?: Record<string, unknown>) => void;
  onUserMessage?: (text: string, metadata?: Record<string, unknown>) => void;
  onConnectionStateChange?: (state: ConnectionStatus) => void;
  /** Optional existing Room instance to reuse instead of creating a new one */
  existingRoom?: Room | null;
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
  // Connection management - skip if existing room is provided
  const shouldCreateConnection = !config.existingRoom;
  const { room: connectionRoom, state: connState, connect, disconnect } = useLiveKitConnection({
    url: config.liveKitUrl,
    token: config.token,
    roomName: config.roomName,
  });
  
  // Use existing room if provided, otherwise use the one from connection hook
  const room = config.existingRoom || connectionRoom;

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

  // Listen for incoming data messages from backend
  useEffect(() => {
    if (!room) return;

    const handleDataReceived = (payload: Uint8Array, participant?: any, kind?: DataPacket_Kind) => {
      try {
        const decoder = new TextDecoder();
        const jsonString = decoder.decode(payload);
        const data = JSON.parse(jsonString);

        console.log('[GenieCommunication] Received data:', data.type, data);

        // Handle chat messages from agent
        if (data.type === 'chat_message' && data.sender === 'assistant') {
          console.log('[GenieCommunication] Agent message:', data.text);
          config.onAgentMessage?.(data.text, data.metadata);
        }

        // Handle user messages from STT transcription (voice input)
        if (data.type === 'chat_message' && data.sender === 'user') {
          console.log('[GenieCommunication] User voice transcription:', data.text);
          config.onUserMessage?.(data.text, data.metadata);
        }

        // Handle message acknowledgments
        if (data.type === 'message_ack') {
          console.log('[GenieCommunication] Message ack:', data.inReplyTo, data.status);
        }

        // Handle status updates
        if (data.type === 'status_update') {
          console.log('[GenieCommunication] Status update:', data.status, data.details);
        }

        // Handle errors
        if (data.type === 'error') {
          console.error('[GenieCommunication] Error from backend:', data.error);
        }
      } catch (err) {
        console.warn('[GenieCommunication] Failed to parse incoming data:', err);
      }
    };

    // Register the data received handler using RoomEvent
    room.on(RoomEvent.DataReceived, handleDataReceived);

    return () => {
      room.off(RoomEvent.DataReceived, handleDataReceived);
    };
  }, [room, config]);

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

  // Connect on mount - REMOVED: Connection is now deferred until explicit button click
  // The connect() action must be called manually when the user opens the chat UI
  // useEffect(() => {
  //   if (shouldCreateConnection) {
  //     connect();
  //     return () => {
  //       disconnect();
  //     };
  //   }
  // }, [connect, disconnect, shouldCreateConnection]);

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
