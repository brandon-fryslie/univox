# Bidirectional Communication Implementation Plan

## Executive Summary

This document outlines the implementation plan for establishing robust bidirectional communication between the frontend [`ContextAwareUI.tsx`](src/web/components/ContextAwareUI.tsx) component and the Python backend [`agent.py`](src/agent/agent.py). The implementation leverages LiveKit WebRTC transport for real-time audio/text streaming while preserving all existing UI styling, animations, and architectural patterns.

## Architecture Overview

### Current State Analysis

**Frontend ([`ContextAwareUI.tsx`](src/web/components/ContextAwareUI.tsx)):**
- Uses LiveKit React components for WebRTC communication
- Implements wake word detection via Web Speech API
- Has basic barge-in functionality through data channel messages
- Manages local state for microphone, camera, and UI modes
- Uses Framer Motion for animations (must be preserved)

**Backend ([`agent.py`](src/agent/agent.py)):**
- Pipecat-based pipeline with LiveKit transport
- SenseVoice STT, OpenAI LLM, CosyVoice TTS services
- KeywordInterrupter for barge-in detection
- Event handlers for participant management

**Reference Implementation ([`page.tsx`](src/web_backup_20260217_230155/app/page.tsx)):**
- Demonstrates proper LiveKit connection management
- Shows wake word detection with SpeechRecognition API
- Implements barge-in via `publishData` on LiveKit room
- Has progress timer for mic auto-close

### Target Architecture

```mermaid
graph TB
    subgraph Frontend["Frontend (Next.js/React)"]
        CAUI["ContextAwareUI Component"]
        WM["useWebSocketManager Hook"]
        AM["useAudioManager Hook"]
        SM["useSpeechRecognition Hook"]
        
        CAUI --> WM
        CAUI --> AM
        CAUI --> SM
    end
    
    subgraph LiveKit["LiveKit WebRTC"]
        ROOM["LiveKit Room"]
        AUDIO["Audio Tracks"]
        DATA["Data Channel"]
    end
    
    subgraph Backend["Backend (Python/Pipecat)"]
        TRANSPORT["LiveKitTransport"]
        PIPELINE["Pipecat Pipeline"]
        STT["SenseVoice STT"]
        LLM["OpenAI LLM"]
        TTS["CosyVoice TTS"]
        KW["KeywordInterrupter"]
    end
    
    WM --> ROOM
    AM --> AUDIO
    SM --> DATA
    
    ROOM --> TRANSPORT
    AUDIO --> TRANSPORT
    DATA --> TRANSPORT
    
    TRANSPORT --> PIPELINE
    PIPELINE --> STT
    STT --> LLM
    LLM --> TTS
    PIPELINE --> KW
```

## Implementation Components

### 1. TypeScript Message Interfaces

Create [`src/web/types/messages.ts`](src/web/types/messages.ts):

```typescript
/**
 * Base message interface for all WebSocket/LiveKit data channel messages
 */
export interface BaseMessage {
  type: MessageType;
  timestamp: number;
  messageId: string;
}

export type MessageType = 
  | 'user_text'
  | 'user_audio_start'
  | 'user_audio_chunk'
  | 'user_audio_end'
  | 'agent_text'
  | 'agent_audio_start'
  | 'agent_audio_chunk'
  | 'agent_audio_end'
  | 'barge_in'
  | 'wake_word_detected'
  | 'interruption_word_detected'
  | 'connection_ping'
  | 'connection_pong'
  | 'error'
  | 'status_update';

/**
 * User text message
 */
export interface UserTextMessage extends BaseMessage {
  type: 'user_text';
  text: string;
  metadata?: {
    questionId?: string;
    context?: string;
  };
}

/**
 * Audio chunk message for streaming
 */
export interface AudioChunkMessage extends BaseMessage {
  type: 'user_audio_chunk' | 'agent_audio_chunk';
  chunk: Uint8Array;
  sequenceNumber: number;
  sampleRate: number;
  channels: number;
}

/**
 * Audio stream control messages
 */
export interface AudioStreamControlMessage extends BaseMessage {
  type: 'user_audio_start' | 'user_audio_end' | 'agent_audio_start' | 'agent_audio_end';
  sampleRate?: number;
  channels?: number;
  codec?: 'opus' | 'pcm';
}

/**
 * Barge-in/interruption message
 */
export interface BargeInMessage extends BaseMessage {
  type: 'barge_in';
  reason: 'user_interrupt' | 'wake_word' | 'keyword_detected';
  detectedWord?: string;
}

/**
 * Wake word detection message
 */
export interface WakeWordMessage extends BaseMessage {
  type: 'wake_word_detected' | 'interruption_word_detected';
  word: string;
  confidence: number;
}

/**
 * Connection health messages
 */
export interface ConnectionHealthMessage extends BaseMessage {
  type: 'connection_ping' | 'connection_pong';
  latency?: number;
}

/**
 * Error message
 */
export interface ErrorMessage extends BaseMessage {
  type: 'error';
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
  };
}

/**
 * Status update message
 */
export interface StatusUpdateMessage extends BaseMessage {
  type: 'status_update';
  status: 'connecting' | 'connected' | 'disconnected' | 'reconnecting' | 'error';
  details?: string;
}

/**
 * Union type for all messages
 */
export type Message =
  | UserTextMessage
  | AudioChunkMessage
  | AudioStreamControlMessage
  | BargeInMessage
  | WakeWordMessage
  | ConnectionHealthMessage
  | ErrorMessage
  | StatusUpdateMessage;
```

### 2. WebSocket/LiveKit Connection Manager Hook

Create [`src/web/hooks/useLiveKitConnection.ts`](src/web/hooks/useLiveKitConnection.ts):

```typescript
/**
 * LiveKit Connection Manager
 * 
 * Manages WebRTC connection lifecycle with:
 * - Exponential backoff reconnection with jitter
 * - Connection health monitoring
 * - Graceful degradation
 * - State synchronization
 */

import { useEffect, useRef, useCallback, useState } from 'react';
import { Room, RoomEvent, ConnectionState } from 'livekit-client';
import { ConnectionHealthMessage, StatusUpdateMessage } from '@/types/messages';

interface ConnectionConfig {
  url: string;
  token: string;
  roomName: string;
  maxReconnectAttempts?: number;
  baseReconnectDelay?: number;
  maxReconnectDelay?: number;
  healthCheckInterval?: number;
  healthCheckTimeout?: number;
}

interface ConnectionState {
  status: 'idle' | 'connecting' | 'connected' | 'reconnecting' | 'disconnected' | 'error';
  error: string | null;
  reconnectAttempt: number;
  latency: number;
  lastPingTime: number;
}

export function useLiveKitConnection(config: ConnectionConfig) {
  const roomRef = useRef<Room | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const healthCheckIntervalRef = useRef<NodeJS.Timeout | null>(null);
  
  const [state, setState] = useState<ConnectionState>({
    status: 'idle',
    error: null,
    reconnectAttempt: 0,
    latency: 0,
    lastPingTime: 0,
  });

  // Exponential backoff with jitter
  const calculateReconnectDelay = useCallback((attempt: number): number => {
    const base = config.baseReconnectDelay || 1000;
    const max = config.maxReconnectDelay || 30000;
    const exponential = Math.min(base * Math.pow(2, attempt), max);
    const jitter = Math.random() * 0.3 * exponential; // 30% jitter
    return exponential + jitter;
  }, [config.baseReconnectDelay, config.maxReconnectDelay]);

  // Health check ping/pong
  const sendPing = useCallback(() => {
    const room = roomRef.current;
    if (!room || room.state !== ConnectionState.Connected) return;

    const pingMessage: ConnectionHealthMessage = {
      type: 'connection_ping',
      timestamp: Date.now(),
      messageId: generateMessageId(),
    };

    setState(prev => ({ ...prev, lastPingTime: Date.now() }));
    
    try {
      const encoder = new TextEncoder();
      room.localParticipant.publishData(encoder.encode(JSON.stringify(pingMessage)), {
        reliable: true,
      });
    } catch (err) {
      console.error('[LiveKitConnection] Failed to send ping:', err);
    }
  }, []);

  // Connect to LiveKit room
  const connect = useCallback(async () => {
    if (roomRef.current?.state === ConnectionState.Connected) {
      console.log('[LiveKitConnection] Already connected');
      return;
    }

    setState(prev => ({
      ...prev,
      status: prev.reconnectAttempt > 0 ? 'reconnecting' : 'connecting',
      error: null,
    }));

    try {
      const room = new Room({
        adaptiveStream: true,
        dynacast: true,
        reconnectPolicy: {
          maxRetries: 0, // We handle reconnection manually
        },
      });

      // Set up event listeners
      room.on(RoomEvent.Connected, () => {
        console.log('[LiveKitConnection] Connected to room');
        setState(prev => ({
          ...prev,
          status: 'connected',
          reconnectAttempt: 0,
          error: null,
        }));
        
        // Start health checks
        if (healthCheckIntervalRef.current) {
          clearInterval(healthCheckIntervalRef.current);
        }
        healthCheckIntervalRef.current = setInterval(
          sendPing,
          config.healthCheckInterval || 5000
        );
      });

      room.on(RoomEvent.Disconnected, (reason) => {
        console.log('[LiveKitConnection] Disconnected:', reason);
        setState(prev => ({ ...prev, status: 'disconnected' }));
        
        // Stop health checks
        if (healthCheckIntervalRef.current) {
          clearInterval(healthCheckIntervalRef.current);
          healthCheckIntervalRef.current = null;
        }
        
        // Attempt reconnection
        attemptReconnect();
      });

      room.on(RoomEvent.ConnectionStateChanged, (state) => {
        console.log('[LiveKitConnection] State changed:', state);
      });

      room.on(RoomEvent.DataReceived, (payload, participant) => {
        try {
          const decoder = new TextDecoder();
          const data = JSON.parse(decoder.decode(payload));
          
          if (data.type === 'connection_pong') {
            const latency = Date.now() - data.timestamp;
            setState(prev => ({ ...prev, latency }));
          }
        } catch (err) {
          // Not a JSON message, ignore
        }
      });

      await room.connect(config.url, config.token);
      roomRef.current = room;
      
    } catch (err) {
      console.error('[LiveKitConnection] Connection failed:', err);
      setState(prev => ({
        ...prev,
        status: 'error',
        error: err instanceof Error ? err.message : 'Connection failed',
      }));
      attemptReconnect();
    }
  }, [config.url, config.token, sendPing, config.healthCheckInterval]);

  // Reconnection logic
  const attemptReconnect = useCallback(() => {
    const maxAttempts = config.maxReconnectAttempts || 5;
    
    setState(prev => {
      if (prev.reconnectAttempt >= maxAttempts) {
        console.error('[LiveKitConnection] Max reconnection attempts reached');
        return { ...prev, status: 'error', error: 'Max reconnection attempts reached' };
      }
      
      const delay = calculateReconnectDelay(prev.reconnectAttempt);
      console.log(`[LiveKitConnection] Reconnecting in ${delay}ms (attempt ${prev.reconnectAttempt + 1})`);
      
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }
      
      reconnectTimeoutRef.current = setTimeout(() => {
        connect();
      }, delay);
      
      return { ...prev, reconnectAttempt: prev.reconnectAttempt + 1 };
    });
  }, [config.maxReconnectAttempts, calculateReconnectDelay, connect]);

  // Disconnect
  const disconnect = useCallback(async () => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    
    if (healthCheckIntervalRef.current) {
      clearInterval(healthCheckIntervalRef.current);
      healthCheckIntervalRef.current = null;
    }
    
    if (roomRef.current) {
      await roomRef.current.disconnect();
      roomRef.current = null;
    }
    
    setState({
      status: 'disconnected',
      error: null,
      reconnectAttempt: 0,
      latency: 0,
      lastPingTime: 0,
    });
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      disconnect();
    };
  }, [disconnect]);

  return {
    room: roomRef.current,
    state,
    connect,
    disconnect,
  };
}

function generateMessageId(): string {
  return `${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
}
```

### 3. Audio Manager Hook

Create [`src/web/hooks/useAudioManager.ts`](src/web/hooks/useAudioManager.ts):

```typescript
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
import { AudioChunkMessage, AudioStreamControlMessage, BargeInMessage } from '@/types/messages';

interface AudioConfig {
  sampleRate?: number;
  bufferSize?: number;
  codec?: 'opus' | 'pcm';
}

interface AudioState {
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
      stream.getTracks().forEach(track => track.stop());
      setState(prev => ({ ...prev, hasPermission: true }));
      return true;
    } catch (err) {
      console.error('[AudioManager] Permission denied:', err);
      setState(prev => ({ ...prev, hasPermission: false }));
      return false;
    }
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
      const mimeType = config.codec === 'opus' && MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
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
      setState(prev => ({ ...prev, isRecording: true }));

      // Start volume monitoring
      monitorVolume();

    } catch (err) {
      console.error('[AudioManager] Failed to start recording:', err);
    }
  }, [room, config.sampleRate, config.codec]);

  // Stop audio recording
  const stopRecording = useCallback(async () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
      mediaRecorderRef.current.stream.getTracks().forEach(track => track.stop());
    }

    if (audioContextRef.current) {
      await audioContextRef.current.close();
      audioContextRef.current = null;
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
    setState(prev => ({ ...prev, isRecording: false, volume: 0 }));
  }, [room]);

  // Monitor audio volume
  const monitorVolume = useCallback(() => {
    if (!analyserRef.current || !state.isRecording) return;

    const dataArray = new Uint8Array(analyserRef.current.frequencyBinCount);
    analyserRef.current.getByteFrequencyData(dataArray);
    
    const average = dataArray.reduce((a, b) => a + b) / dataArray.length;
    const normalizedVolume = average / 255;
    
    setState(prev => ({ ...prev, volume: normalizedVolume }));

    requestAnimationFrame(monitorVolume);
  }, [state.isRecording]);

  // Trigger barge-in (interrupt audio playback)
  const triggerBargeIn = useCallback(async (reason: BargeInMessage['reason'], detectedWord?: string) => {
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
  }, [room]);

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

function generateMessageId(): string {
  return `${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
}
```

### 4. Speech Recognition Hook (Wake Word & Interruption)

Create [`src/web/hooks/useSpeechRecognition.ts`](src/web/hooks/useSpeechRecognition.ts):

```typescript
/**
 * Speech Recognition Hook
 * 
 * Handles browser-based speech recognition for:
 * - Wake word detection
 * - Keyword spotting for interruptions
 * - Continuous listening when armed
 */

import { useRef, useCallback, useState, useEffect } from 'react';

interface SpeechRecognitionConfig {
  wakeWords?: string[];
  interruptWords?: string[];
  language?: string;
  continuous?: boolean;
  interimResults?: boolean;
}

interface SpeechRecognitionState {
  isListening: boolean;
  isArmed: boolean;
  transcript: string;
  confidence: number;
  lastDetectedWord: string | null;
  error: string | null;
}

interface SpeechRecognitionCallbacks {
  onWakeWord?: (word: string) => void;
  onInterruptWord?: (word: string) => void;
  onTranscript?: (text: string, isFinal: boolean) => void;
  onError?: (error: string) => void;
}

export function useSpeechRecognition(
  config: SpeechRecognitionConfig = {},
  callbacks: SpeechRecognitionCallbacks = {}
) {
  const recognitionRef = useRef<SpeechRecognition | null>(null);
  const isArmedRef = useRef(false);
  
  const [state, setState] = useState<SpeechRecognitionState>({
    isListening: false,
    isArmed: false,
    transcript: '',
    confidence: 0,
    lastDetectedWord: null,
    error: null,
  });

  const wakeWords = config.wakeWords || [
    'start', 'hi genie', 'genie', 'hey genie', 'hello genie', 'abracadabra'
  ];
  
  const interruptWords = config.interruptWords || [
    'stop', 'wait', 'hold on', 'quiet', 'shut up'
  ];

  // Check if browser supports SpeechRecognition
  const isSupported = useCallback((): boolean => {
    return !!(window.SpeechRecognition || window.webkitSpeechRecognition);
  }, []);

  // Start recognition
  const startListening = useCallback(() => {
    if (!isSupported()) {
      setState(prev => ({ ...prev, error: 'Speech recognition not supported' }));
      return;
    }

    if (recognitionRef.current) {
      recognitionRef.current.stop();
    }

    const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition;
    const recognition = new SpeechRecognitionAPI();
    
    recognition.continuous = config.continuous ?? true;
    recognition.interimResults = config.interimResults ?? true;
    recognition.lang = config.language || 'en-US';

    recognition.onstart = () => {
      console.log('[SpeechRecognition] Started');
      setState(prev => ({ ...prev, isListening: true, error: null }));
    };

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      const results = event.results;
      const lastResult = results[results.length - 1];
      const transcript = lastResult[0].transcript.toLowerCase().trim();
      const isFinal = lastResult.isFinal;
      const confidence = lastResult[0].confidence;

      setState(prev => ({
        ...prev,
        transcript,
        confidence,
      }));

      callbacks.onTranscript?.(transcript, isFinal);

      // Check for interrupt words (always active)
      const interruptWord = interruptWords.find(w => transcript.includes(w));
      if (interruptWord && isFinal) {
        console.log('[SpeechRecognition] Interrupt word detected:', interruptWord);
        setState(prev => ({ ...prev, lastDetectedWord: interruptWord }));
        callbacks.onInterruptWord?.(interruptWord);
        return;
      }

      // Check for wake words (only when armed)
      if (isArmedRef.current && isFinal) {
        const wakeWord = wakeWords.find(w => transcript.includes(w));
        if (wakeWord) {
          console.log('[SpeechRecognition] Wake word detected:', wakeWord);
          setState(prev => ({ ...prev, lastDetectedWord: wakeWord }));
          callbacks.onWakeWord?.(wakeWord);
        }
      }
    };

    recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
      console.error('[SpeechRecognition] Error:', event.error);
      setState(prev => ({ ...prev, error: event.error, isListening: false }));
      callbacks.onError?.(event.error);
    };

    recognition.onend = () => {
      console.log('[SpeechRecognition] Ended');
      setState(prev => ({ ...prev, isListening: false }));
      
      // Auto-restart if still armed
      if (isArmedRef.current) {
        try {
          recognition.start();
        } catch (e) {
          console.error('[SpeechRecognition] Failed to restart:', e);
        }
      }
    };

    recognitionRef.current = recognition;
    
    try {
      recognition.start();
    } catch (e) {
      console.error('[SpeechRecognition] Failed to start:', e);
    }
  }, [config.continuous, config.interimResults, config.language, wakeWords, interruptWords, callbacks]);

  // Stop recognition
  const stopListening = useCallback(() => {
    if (recognitionRef.current) {
      recognitionRef.current.stop();
      recognitionRef.current = null;
    }
    setState(prev => ({ ...prev, isListening: false }));
  }, []);

  // Arm/disarm wake word detection
  const setArmed = useCallback((armed: boolean) => {
    isArmedRef.current = armed;
    setState(prev => ({ ...prev, isArmed: armed }));
    
    if (armed && !state.isListening) {
      startListening();
    } else if (!armed && state.isListening) {
      stopListening();
    }
  }, [state.isListening, startListening, stopListening]);

  // Cleanup
  useEffect(() => {
    return () => {
      stopListening();
    };
  }, [stopListening]);

  return {
    state,
    isSupported: isSupported(),
    startListening,
    stopListening,
    setArmed,
  };
}
```

### 5. Text Message Queue Hook

Create [`src/web/hooks/useMessageQueue.ts`](src/web/hooks/useMessageQueue.ts):

```typescript
/**
 * Message Queue Hook
 * 
 * Manages text message queuing with:
 * - Ordered message delivery
 * - Retry logic for failed messages
 * - Message status tracking
 */

import { useRef, useCallback, useState } from 'react';
import { Room } from 'livekit-client';
import { UserTextMessage, MessageStatus } from '@/types/messages';

interface QueuedMessage extends UserTextMessage {
  status: MessageStatus;
  retryCount: number;
}

export type MessageStatus = 'pending' | 'sending' | 'sent' | 'failed';

interface MessageQueueState {
  messages: QueuedMessage[];
  pendingCount: number;
}

interface MessageQueueConfig {
  maxRetries?: number;
  retryDelay?: number;
}

export function useMessageQueue(room: Room | null, config: MessageQueueConfig = {}) {
  const queueRef = useRef<QueuedMessage[]>([]);
  const processingRef = useRef(false);
  
  const [state, setState] = useState<MessageQueueState>({
    messages: [],
    pendingCount: 0,
  });

  const maxRetries = config.maxRetries || 3;
  const retryDelay = config.retryDelay || 1000;

  // Process the queue
  const processQueue = useCallback(async () => {
    if (processingRef.current || !room) return;
    
    processingRef.current = true;
    
    while (queueRef.current.length > 0) {
      const message = queueRef.current[0];
      
      if (message.status === 'sent') {
        queueRef.current.shift();
        continue;
      }

      try {
        // Update status to sending
        message.status = 'sending';
        updateState();

        // Send message
        const encoder = new TextEncoder();
        await room.localParticipant.publishData(encoder.encode(JSON.stringify(message)), {
          reliable: true,
        });

        // Mark as sent
        message.status = 'sent';
        console.log('[MessageQueue] Message sent:', message.messageId);
        
      } catch (err) {
        console.error('[MessageQueue] Failed to send message:', err);
        
        if (message.retryCount < maxRetries) {
          message.retryCount++;
          message.status = 'pending';
          console.log(`[MessageQueue] Retrying (${message.retryCount}/${maxRetries})...`);
          await new Promise(resolve => setTimeout(resolve, retryDelay * message.retryCount));
        } else {
          message.status = 'failed';
          console.error('[MessageQueue] Max retries reached for message:', message.messageId);
        }
      }
      
      updateState();
      
      // Remove sent/failed messages from queue
      if (message.status === 'sent' || message.status === 'failed') {
        queueRef.current.shift();
      }
    }
    
    processingRef.current = false;
    updateState();
  }, [room, maxRetries, retryDelay]);

  // Update state from queue
  const updateState = useCallback(() => {
    setState({
      messages: [...queueRef.current],
      pendingCount: queueRef.current.filter(m => m.status === 'pending' || m.status === 'sending').length,
    });
  }, []);

  // Add message to queue
  const enqueueMessage = useCallback((text: string, metadata?: Record<string, unknown>) => {
    const message: QueuedMessage = {
      type: 'user_text',
      timestamp: Date.now(),
      messageId: generateMessageId(),
      text,
      metadata,
      status: 'pending',
      retryCount: 0,
    };

    queueRef.current.push(message);
    updateState();
    
    // Start processing
    processQueue();
    
    return message.messageId;
  }, [processQueue, updateState]);

  // Retry failed message
  const retryMessage = useCallback((messageId: string) => {
    const message = queueRef.current.find(m => m.messageId === messageId);
    if (message && message.status === 'failed') {
      message.status = 'pending';
      message.retryCount = 0;
      updateState();
      processQueue();
    }
  }, [processQueue, updateState]);

  return {
    state,
    enqueueMessage,
    retryMessage,
  };
}

function generateMessageId(): string {
  return `${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
}
```

### 6. Integration with ContextAwareUI

The existing [`ContextAwareUI.tsx`](src/web/components/ContextAwareUI.tsx) will be enhanced to use these hooks while preserving all UI styling:

```typescript
// Key integration points in ContextAwareUI:

// 1. Replace VoiceSession with useLiveKitConnection
const { room, state: connectionState, connect, disconnect } = useLiveKitConnection({
  url: LIVEKIT_CONFIG.wsUrl,
  token,
  roomName: 'univox-room',
});

// 2. Add audio manager
const { 
  state: audioState, 
  startRecording, 
  stopRecording, 
  triggerBargeIn 
} = useAudioManager(room, { sampleRate: 16000 });

// 3. Add speech recognition
const {
  state: speechState,
  setArmed,
} = useSpeechRecognition(
  {
    wakeWords: WAKE_WORDS,
    interruptWords: INTERRUPT_WORDS,
  },
  {
    onWakeWord: (word) => {
      setStatusMessage(`Detected "${word}"`);
      handleMicClick(); // Open mic gate
    },
    onInterruptWord: (word) => {
      triggerBargeIn('keyword_detected', word);
    },
  }
);

// 4. Add message queue for text
const { enqueueMessage } = useMessageQueue(room);

// 5. Update handleSend to use queue
const handleSend = () => {
  if (!inputText.trim()) return;
  
  // Add to local messages immediately for UI feedback
  const userMsg: Message = {
    id: Date.now().toString(),
    text: inputText,
    sender: 'user',
    timestamp: new Date(),
  };
  setMessages((prev) => [...prev, userMsg]);
  
  // Queue for sending
  enqueueMessage(inputText, {
    questionId: currentQuestionId,
  });
  
  setInputText('');
  onMessageSent?.(inputText);
};
```

## Backend Integration

### Update agent.py Event Handlers

The existing [`agent.py`](src/agent/agent.py) already has the `on_data_received` handler. Enhance it to handle the new message types:

```python
@transport.event_handler("on_data_received")
async def on_data_received(transport, data, participant):
    """Handle data messages from frontend."""
    p_id = get_participant_id(participant)
    
    try:
        payload = data.decode('utf-8') if isinstance(data, bytes) else str(data)
        json_data = json.loads(payload)
        msg_type = json_data.get("type")
        
        # Handle barge-in
        if msg_type == "barge_in":
            logger.info(f"🛑 [BargeIn] Received from {p_id}: {json_data.get('reason')}")
            await task.queue_frame(InterruptionFrame())
            return
        
        # Handle user text
        if msg_type == "user_text":
            text = json_data.get("text", "")
            logger.info(f"💬 [Text] From {p_id}: {text}")
            await task.queue_frames([
                InterruptionFrame(),
                UserStartedSpeakingFrame(),
                TranscriptionFrame(
                    user_id=p_id,
                    timestamp=json_data.get("timestamp", ""),
                    text=text,
                ),
                UserStoppedSpeakingFrame(),
            ])
            return
        
        # Handle audio stream control
        if msg_type in ["user_audio_start", "user_audio_end"]:
            logger.debug(f"🎤 [Audio] {msg_type} from {p_id}")
            if msg_type == "user_audio_start":
                await task.queue_frame(UserStartedSpeakingFrame())
            else:
                await task.queue_frame(UserStoppedSpeakingFrame())
            return
        
        # Handle health check
        if msg_type == "connection_ping":
            pong_payload = json.dumps({
                "type": "connection_pong",
                "timestamp": json_data.get("timestamp"),
                "messageId": generate_message_id(),
            })
            encoder = TextEncoder()
            await transport.local_participant.publish_data(
                encoder.encode(pong_payload), 
                reliable=True
            )
            return
            
    except json.JSONDecodeError:
        logger.warning(f"⚠️ [Data] Invalid JSON from {p_id}: {data}")
    except Exception as e:
        logger.error(f"❌ [Data] Error processing message: {e}")
```

## File Structure

```
src/web/
├── hooks/
│   ├── useLiveKitConnection.ts      # Connection management with reconnection
│   ├── useAudioManager.ts           # Audio capture/playback
│   ├── useSpeechRecognition.ts      # Wake word & keyword detection
│   ├── useMessageQueue.ts           # Text message queuing
│   └── index.ts                     # Hook exports
├── types/
│   ├── messages.ts                  # Message type definitions
│   └── index.ts                     # Type exports
└── components/
    └── ContextAwareUI.tsx           # Enhanced with new hooks
```

## Implementation Order

1. **Phase 1: Types & Interfaces**
   - Create [`src/web/types/messages.ts`](src/web/types/messages.ts)
   - Define all message payloads

2. **Phase 2: Connection Management**
   - Implement [`useLiveKitConnection.ts`](src/web/hooks/useLiveKitConnection.ts)
   - Add reconnection logic with exponential backoff

3. **Phase 3: Audio Management**
   - Implement [`useAudioManager.ts`](src/web/hooks/useAudioManager.ts)
   - Test audio capture and streaming

4. **Phase 4: Speech Recognition**
   - Implement [`useSpeechRecognition.ts`](src/web/hooks/useSpeechRecognition.ts)
   - Integrate wake word detection

5. **Phase 5: Message Queue**
   - Implement [`useMessageQueue.ts`](src/web/hooks/useMessageQueue.ts)
   - Add retry logic

6. **Phase 6: Integration**
   - Update [`ContextAwareUI.tsx`](src/web/components/ContextAwareUI.tsx)
   - Preserve all existing UI styling
   - Test end-to-end communication

## Backward Compatibility

All existing features will be preserved:
- Genie icon styling (SVG animations)
- Chat window container dimensions
- Message bubble appearance
- Scroll behavior
- UI animations (Framer Motion)
- Theme variables (Tailwind classes)
- Component hierarchies
- Message history display
- Session persistence (via Zustand)

## Testing Checklist

- [ ] LiveKit connection establishes successfully
- [ ] Reconnection with exponential backoff works
- [ ] Audio streams from browser to backend
- [ ] Wake words trigger mic activation
- [ ] Interrupt words trigger barge-in
- [ ] Text messages queue and send reliably
- [ ] Connection health monitoring reports latency
- [ ] Graceful degradation when backend unavailable
- [ ] All UI animations preserved
- [ ] No regression in existing functionality
