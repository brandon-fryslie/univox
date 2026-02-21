# Detailed Component Design - Bidirectional Communication

## Table of Contents

1. [Message Type System Deep Dive](#1-message-type-system-deep-dive)
2. [Connection State Machine](#2-connection-state-machine)
3. [Audio Streaming Protocol](#3-audio-streaming-protocol)
4. [Error Handling & Recovery](#4-error-handling--recovery)
5. [Integration Points with ContextAwareUI](#5-integration-points-with-contextawareui)
6. [Backend Message Handlers](#6-backend-message-handlers)
7. [State Synchronization Strategy](#7-state-synchronization-strategy)
8. [Performance Considerations](#8-performance-considerations)
9. [Mobile Responsive Design](#9-mobile-responsive-design)
10. [Dynamic Video Grid Layout](#10-dynamic-video-grid-layout)

---

## 1. Message Type System Deep Dive

### 1.1 Message Serialization

```typescript
// src/web/types/messages.ts

/**
 * Message serialization utilities for LiveKit data channel
 * 
 * Design decisions:
 * - JSON for text-based messages (reliable delivery)
 * - Binary for audio chunks (unreliable, loss-tolerant)
 * - Message ID for deduplication and correlation
 * - Timestamp for latency calculation and ordering
 */

export const MESSAGE_VERSION = '1.0';

/**
 * Serialize message for transmission
 * - Text messages: JSON string
 * - Audio messages: Binary with header
 */
export function serializeMessage(msg: Message): Uint8Array {
  const encoder = new TextEncoder();
  
  if (isAudioChunkMessage(msg)) {
    // Binary format for audio: [header][payload]
    // Header: 1 byte type + 4 bytes sequence number + 4 bytes timestamp + 2 bytes payload length
    const header = new ArrayBuffer(11);
    const view = new DataView(header);
    view.setUint8(0, MESSAGE_TYPE_IDS[msg.type]);
    view.setUint32(1, msg.sequenceNumber);
    view.setUint32(5, msg.timestamp);
    view.setUint16(9, msg.chunk.length);
    
    const combined = new Uint8Array(header.byteLength + msg.chunk.length);
    combined.set(new Uint8Array(header), 0);
    combined.set(msg.chunk, header.byteLength);
    return combined;
  }
  
  // JSON for all other messages
  return encoder.encode(JSON.stringify({
    ...msg,
    _v: MESSAGE_VERSION,
  }));
}

/**
 * Deserialize message from received data
 */
export function deserializeMessage(data: Uint8Array): Message | null {
  // Try binary first (audio chunks)
  if (data.length > 11) {
    const view = new DataView(data.buffer);
    const typeId = view.getUint8(0);
    
    if (typeId === MESSAGE_TYPE_IDS['agent_audio_chunk']) {
      const sequenceNumber = view.getUint32(1);
      const timestamp = view.getUint32(5);
      const payloadLength = view.getUint16(9);
      
      return {
        type: 'agent_audio_chunk',
        timestamp,
        messageId: `audio-${sequenceNumber}`,
        chunk: data.slice(11, 11 + payloadLength),
        sequenceNumber,
        sampleRate: 48000, // Default for agent output
        channels: 1,
      };
    }
  }
  
  // Try JSON
  try {
    const decoder = new TextDecoder();
    const json = JSON.parse(decoder.decode(data));
    
    // Version check
    if (json._v && json._v !== MESSAGE_VERSION) {
      console.warn(`[Message] Version mismatch: expected ${MESSAGE_VERSION}, got ${json._v}`);
    }
    
    return json as Message;
  } catch {
    return null;
  }
}

// Message type ID mapping for binary protocol
const MESSAGE_TYPE_IDS: Record<string, number> = {
  'user_audio_chunk': 0x01,
  'agent_audio_chunk': 0x02,
};

function isAudioChunkMessage(msg: Message): msg is AudioChunkMessage {
  return msg.type === 'user_audio_chunk' || msg.type === 'agent_audio_chunk';
}
```

### 1.2 Message Validation

```typescript
/**
 * Runtime message validation using type guards
 */

export function isValidMessage(obj: unknown): obj is Message {
  if (typeof obj !== 'object' || obj === null) return false;
  
  const msg = obj as Record<string, unknown>;
  
  // Required fields
  if (typeof msg.type !== 'string') return false;
  if (typeof msg.timestamp !== 'number') return false;
  if (typeof msg.messageId !== 'string') return false;
  
  // Type-specific validation
  switch (msg.type) {
    case 'user_text':
      return typeof (msg as UserTextMessage).text === 'string';
      
    case 'user_audio_chunk':
    case 'agent_audio_chunk':
      return (
        (msg as AudioChunkMessage).chunk instanceof Uint8Array &&
        typeof (msg as AudioChunkMessage).sequenceNumber === 'number'
      );
      
    case 'barge_in':
      return ['user_interrupt', 'wake_word', 'keyword_detected'].includes(
        (msg as BargeInMessage).reason
      );
      
    default:
      return true;
  }
}
```

---

## 2. Connection State Machine

### 2.1 State Transitions

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Connecting: connect() called
    Connecting --> Connected: Connection successful
    Connecting --> Error: Connection failed
    Connected --> Reconnecting: Connection lost
    Connected --> Disconnected: disconnect() called
    Reconnecting --> Connected: Reconnection successful
    Reconnecting --> Error: Max retries exceeded
    Error --> Reconnecting: Retry attempt
    Error --> Disconnected: Manual disconnect
    Disconnected --> Idle: Reset
```

### 2.2 Connection State Interface

```typescript
// src/web/types/connection.ts

export type ConnectionStatus = 
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'disconnected'
  | 'error';

export interface ConnectionMetrics {
  /** Current connection latency in ms */
  latency: number;
  /** Time of last successful ping */
  lastPingTime: number;
  /** Number of reconnection attempts */
  reconnectAttempt: number;
  /** Total bytes sent */
  bytesSent: number;
  /** Total bytes received */
  bytesReceived: number;
  /** Connection start time */
  connectedAt?: number;
  /** Time spent in current state */
  stateDuration: number;
}

export interface ConnectionState {
  status: ConnectionStatus;
  error: ConnectionError | null;
  metrics: ConnectionMetrics;
}

export interface ConnectionError {
  code: string;
  message: string;
  recoverable: boolean;
  timestamp: number;
}
```

### 2.3 Reconnection Strategy

```typescript
/**
 * Exponential backoff with full jitter
 * 
 * Formula: delay = min(maxDelay, baseDelay * 2^attempt) + random(0, jitter * delay)
 * 
 * This prevents thundering herd when service recovers
 */
export interface ReconnectionConfig {
  /** Maximum number of reconnection attempts (0 = infinite) */
  maxAttempts: number;
  /** Base delay in ms */
  baseDelay: number;
  /** Maximum delay in ms */
  maxDelay: number;
  /** Jitter factor (0-1) */
  jitterFactor: number;
  /** Reset attempt counter after successful connection (ms) */
  resetAfter: number;
}

export const DEFAULT_RECONNECTION_CONFIG: ReconnectionConfig = {
  maxAttempts: 10,
  baseDelay: 1000,
  maxDelay: 30000,
  jitterFactor: 0.3,
  resetAfter: 30000,
};

export function calculateReconnectDelay(
  attempt: number,
  config: ReconnectionConfig = DEFAULT_RECONNECTION_CONFIG
): number {
  // Exponential backoff
  const exponentialDelay = Math.min(
    config.maxDelay,
    config.baseDelay * Math.pow(2, attempt)
  );
  
  // Full jitter: random value between 0 and exponentialDelay
  const jitter = Math.random() * exponentialDelay * config.jitterFactor;
  
  return exponentialDelay + jitter;
}
```

---

## 3. Audio Streaming Protocol

### 3.1 Audio Buffer Management

```typescript
// src/web/utils/audioBuffer.ts

/**
 * Circular audio buffer for streaming
 * 
 * Design goals:
 * - Minimize memory allocations during streaming
 * - Handle variable network latency
 * - Provide smooth playback with jitter buffer
 */

export interface AudioBufferConfig {
  /** Buffer size in samples */
  bufferSize: number;
  /** Number of channels */
  channels: number;
  /** Sample rate */
  sampleRate: number;
  /** Jitter buffer size in ms */
  jitterBufferMs: number;
}

export class CircularAudioBuffer {
  private buffer: Float32Array;
  private writeIndex = 0;
  private readIndex = 0;
  private filledSamples = 0;
  private readonly config: AudioBufferConfig;
  
  constructor(config: AudioBufferConfig) {
    this.config = config;
    this.buffer = new Float32Array(config.bufferSize * config.channels);
  }
  
  /**
   * Write audio data to buffer
   * @returns Number of samples written
   */
  write(data: Float32Array): number {
    const samplesToWrite = Math.min(data.length, this.availableWrite());
    
    for (let i = 0; i < samplesToWrite; i++) {
      this.buffer[this.writeIndex] = data[i];
      this.writeIndex = (this.writeIndex + 1) % this.buffer.length;
    }
    
    this.filledSamples += samplesToWrite;
    return samplesToWrite;
  }
  
  /**
   * Read audio data from buffer
   * @returns Float32Array of requested size or available data
   */
  read(requestedSamples: number): Float32Array {
    const samplesToRead = Math.min(requestedSamples, this.availableRead());
    const result = new Float32Array(samplesToRead);
    
    for (let i = 0; i < samplesToRead; i++) {
      result[i] = this.buffer[this.readIndex];
      this.readIndex = (this.readIndex + 1) % this.buffer.length;
    }
    
    this.filledSamples -= samplesToRead;
    return result;
  }
  
  /**
   * Check if buffer has enough data for playback
   */
  canPlay(): boolean {
    const jitterSamples = (this.config.jitterBufferMs / 1000) * this.config.sampleRate;
    return this.filledSamples >= jitterSamples;
  }
  
  /**
   * Clear buffer
   */
  clear(): void {
    this.writeIndex = 0;
    this.readIndex = 0;
    this.filledSamples = 0;
    this.buffer.fill(0);
  }
  
  private availableWrite(): number {
    return this.buffer.length - this.filledSamples;
  }
  
  private availableRead(): number {
    return this.filledSamples;
  }
}
```

### 3.2 Audio Stream Controller

```typescript
// src/web/utils/audioStreamController.ts

/**
 * Audio stream controller manages the full lifecycle of audio streaming:
 * - Capture from microphone
 * - Encoding and transmission
 * - Reception and decoding
 * - Playback with barge-in support
 */

export interface AudioStreamControllerConfig {
  /** Input sample rate */
  inputSampleRate: number;
  /** Output sample rate */
  outputSampleRate: number;
  /** Buffer size for processing */
  bufferSize: number;
  /** Enable echo cancellation */
  echoCancellation: boolean;
  /** Enable noise suppression */
  noiseSuppression: boolean;
}

export class AudioStreamController {
  private audioContext: AudioContext | null = null;
  private mediaStream: MediaStream | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private processorNode: ScriptProcessorNode | null = null;
  private gainNode: GainNode | null = null;
  
  private onAudioData: ((data: Float32Array) => void) | null = null;
  private isRecording = false;
  
  constructor(private config: AudioStreamControllerConfig) {}
  
  /**
   * Initialize audio context and request permissions
   */
  async initialize(): Promise<boolean> {
    try {
      this.audioContext = new AudioContext({
        sampleRate: this.config.inputSampleRate,
      });
      
      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: this.config.inputSampleRate,
          channelCount: 1,
          echoCancellation: this.config.echoCancellation,
          noiseSuppression: this.config.noiseSuppression,
        },
      });
      
      return true;
    } catch (err) {
      console.error('[AudioStreamController] Initialization failed:', err);
      return false;
    }
  }
  
  /**
   * Start audio capture
   */
  startCapture(onData: (data: Float32Array) => void): void {
    if (!this.audioContext || !this.mediaStream) {
      throw new Error('AudioStreamController not initialized');
    }
    
    this.onAudioData = onData;
    
    this.sourceNode = this.audioContext.createMediaStreamSource(this.mediaStream);
    this.processorNode = this.audioContext.createScriptProcessor(
      this.config.bufferSize,
      1,
      1
    );
    
    this.processorNode.onaudioprocess = (event) => {
      if (!this.isRecording) return;
      
      const inputData = event.inputBuffer.getChannelData(0);
      // Copy data since buffer will be reused
      const dataCopy = new Float32Array(inputData);
      this.onAudioData?.(dataCopy);
    };
    
    this.sourceNode.connect(this.processorNode);
    this.processorNode.connect(this.audioContext.destination);
    
    this.isRecording = true;
  }
  
  /**
   * Stop audio capture
   */
  stopCapture(): void {
    this.isRecording = false;
    
    if (this.processorNode) {
      this.processorNode.disconnect();
      this.processorNode = null;
    }
    
    if (this.sourceNode) {
      this.sourceNode.disconnect();
      this.sourceNode = null;
    }
  }
  
  /**
   * Play audio data with barge-in support
   */
  playAudio(audioData: Float32Array, onBargeIn?: () => void): void {
    if (!this.audioContext) return;
    
    const buffer = this.audioContext.createBuffer(
      1,
      audioData.length,
      this.config.outputSampleRate
    );
    buffer.copyToChannel(audioData, 0);
    
    const source = this.audioContext.createBufferSource();
    source.buffer = buffer;
    
    // Create gain node for volume control and barge-in
    this.gainNode = this.audioContext.createGain();
    this.gainNode.gain.value = 1.0;
    
    source.connect(this.gainNode);
    this.gainNode.connect(this.audioContext.destination);
    
    // Barge-in: fade out and stop
    const bargeIn = () => {
      if (this.gainNode) {
        const now = this.audioContext!.currentTime;
        this.gainNode.gain.exponentialRampToValueAtTime(0.01, now + 0.1);
        source.stop(now + 0.1);
      }
      onBargeIn?.();
    };
    
    source.start();
    
    // Return barge-in function
    return bargeIn;
  }
  
  /**
   * Stop playback (barge-in)
   */
  stopPlayback(): void {
    if (this.gainNode && this.audioContext) {
      const now = this.audioContext.currentTime;
      this.gainNode.gain.exponentialRampToValueAtTime(0.01, now + 0.1);
    }
  }
  
  /**
   * Dispose resources
   */
  dispose(): void {
    this.stopCapture();
    
    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach(track => track.stop());
      this.mediaStream = null;
    }
    
    if (this.audioContext) {
      this.audioContext.close();
      this.audioContext = null;
    }
  }
}
```

---

## 4. Error Handling & Recovery

### 4.1 Error Classification

```typescript
// src/web/types/errors.ts

/**
 * Error classification for appropriate handling
 */

export enum ErrorCategory {
  /** Network connectivity issues */
  NETWORK = 'network',
  /** Authentication/authorization failures */
  AUTH = 'auth',
  /** Audio device issues */
  AUDIO = 'audio',
  /** Protocol/serialization errors */
  PROTOCOL = 'protocol',
  /** Timeout errors */
  TIMEOUT = 'timeout',
  /** Unknown/unexpected errors */
  UNKNOWN = 'unknown',
}

export enum ErrorSeverity {
  /** Can continue operation */
  WARNING = 'warning',
  /** Feature degraded but functional */
  DEGRADED = 'degraded',
  /** Operation failed but recoverable */
  ERROR = 'error',
  /** Critical failure, cannot continue */
  CRITICAL = 'critical',
}

export interface ClassifiedError {
  originalError: Error;
  category: ErrorCategory;
  severity: ErrorSeverity;
  recoverable: boolean;
  userMessage: string;
  retryable: boolean;
}

/**
 * Error classifier
 */
export function classifyError(error: Error): ClassifiedError {
  const message = error.message.toLowerCase();
  
  // Network errors
  if (
    message.includes('network') ||
    message.includes('fetch') ||
    message.includes('connection') ||
    message.includes('websocket') ||
    error.name === 'TypeError' // Often indicates network failure
  ) {
    return {
      originalError: error,
      category: ErrorCategory.NETWORK,
      severity: ErrorSeverity.ERROR,
      recoverable: true,
      userMessage: 'Connection lost. Attempting to reconnect...',
      retryable: true,
    };
  }
  
  // Audio errors
  if (
    message.includes('audio') ||
    message.includes('microphone') ||
    message.includes('permission') ||
    error.name === 'NotAllowedError'
  ) {
    return {
      originalError: error,
      category: ErrorCategory.AUDIO,
      severity: ErrorSeverity.DEGRADED,
      recoverable: true,
      userMessage: 'Microphone access denied. Please enable microphone permissions.',
      retryable: false,
    };
  }
  
  // Auth errors
  if (
    message.includes('auth') ||
    message.includes('token') ||
    message.includes('unauthorized') ||
    message.includes('forbidden')
  ) {
    return {
      originalError: error,
      category: ErrorCategory.AUTH,
      severity: ErrorSeverity.CRITICAL,
      recoverable: false,
      userMessage: 'Authentication failed. Please log in again.',
      retryable: false,
    };
  }
  
  // Default
  return {
    originalError: error,
    category: ErrorCategory.UNKNOWN,
    severity: ErrorSeverity.ERROR,
    recoverable: true,
    userMessage: 'An unexpected error occurred. Please try again.',
    retryable: true,
  };
}
```

### 4.2 Recovery Strategies

```typescript
// src/web/utils/recovery.ts

/**
 * Recovery strategy definitions
 */

export interface RecoveryStrategy {
  name: string;
  canRecover: (error: ClassifiedError, context: RecoveryContext) => boolean;
  recover: (error: ClassifiedError, context: RecoveryContext) => Promise<boolean>;
}

export interface RecoveryContext {
  connectionState: ConnectionStatus;
  retryCount: number;
  lastRetryTime: number;
}

/**
 * Network reconnection strategy
 */
export const networkReconnectionStrategy: RecoveryStrategy = {
  name: 'network-reconnect',
  canRecover: (error) => error.category === ErrorCategory.NETWORK && error.retryable,
  recover: async (error, context) => {
    if (context.retryCount >= 10) {
      return false;
    }
    
    const delay = calculateReconnectDelay(context.retryCount);
    await new Promise(resolve => setTimeout(resolve, delay));
    
    // Attempt reconnection
    return true;
  },
};

/**
 * Audio permission recovery strategy
 */
export const audioPermissionStrategy: RecoveryStrategy = {
  name: 'audio-permission',
  canRecover: (error) => error.category === ErrorCategory.AUDIO,
  recover: async () => {
    // Prompt user for permission
    try {
      await navigator.mediaDevices.getUserMedia({ audio: true });
      return true;
    } catch {
      return false;
    }
  },
};

/**
 * Recovery manager
 */
export class RecoveryManager {
  private strategies: RecoveryStrategy[] = [];
  private context: RecoveryContext = {
    connectionState: 'idle',
    retryCount: 0,
    lastRetryTime: 0,
  };
  
  constructor() {
    this.registerStrategy(networkReconnectionStrategy);
    this.registerStrategy(audioPermissionStrategy);
  }
  
  registerStrategy(strategy: RecoveryStrategy): void {
    this.strategies.push(strategy);
  }
  
  async attemptRecovery(error: Error): Promise<boolean> {
    const classified = classifyError(error);
    
    for (const strategy of this.strategies) {
      if (strategy.canRecover(classified, this.context)) {
        console.log(`[RecoveryManager] Attempting ${strategy.name}...`);
        
        const success = await strategy.recover(classified, this.context);
        
        if (success) {
          this.context.retryCount = 0;
          return true;
        }
        
        this.context.retryCount++;
        this.context.lastRetryTime = Date.now();
      }
    }
    
    return false;
  }
  
  updateContext(updates: Partial<RecoveryContext>): void {
    this.context = { ...this.context, ...updates };
  }
}
```

---

## 5. Integration Points with ContextAwareUI

### 5.1 Hook Composition Pattern

```typescript
// src/web/hooks/useGenieCommunication.ts

/**
 * Composed hook that integrates all communication functionality
 * for use in ContextAwareUI
 */

import { useCallback, useEffect, useRef } from 'react';
import { useLiveKitConnection } from './useLiveKitConnection';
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

export function useGenieCommunication(config: GenieCommunicationConfig) {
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
  const {
    state: speechState,
    setArmed,
  } = useSpeechRecognition(
    {
      wakeWords: config.wakeWords,
      interruptWords: config.interruptWords,
    },
    {
      onWakeWord: (word) => {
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
  const sendMessage = useCallback((text: string, metadata?: Record<string, unknown>) => {
    return enqueueMessage(text, metadata);
  }, [enqueueMessage]);
  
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
  }, [audioState.isRecording, requestAudioPermission, startRecording, stopRecording, setArmed]);
  
  // Manual barge-in
  const bargeIn = useCallback(() => {
    triggerBargeIn('user_interrupt');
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
```

### 5.2 ContextAwareUI Integration Points

```typescript
// Key integration points in ContextAwareUI.tsx

export const ContextAwareUI: React.FC<ContextAwareUIProps> = ({
  currentQuestionId,
  currentQuestionText,
  hint,
  onMessageSent,
  onModeChange,
}) => {
  // ... existing state ...
  
  // Initialize communication
  const { state: commState, actions: commActions } = useGenieCommunication({
    liveKitUrl: LIVEKIT_CONFIG.wsUrl,
    token: token || '',
    roomName: 'univox-room',
    wakeWords: WAKE_WORDS,
    interruptWords: INTERRUPT_WORDS,
    onAgentMessage: (text) => {
      // Add agent message to chat
      setMessages(prev => [...prev, {
        id: Date.now().toString(),
        text,
        sender: 'bot',
        timestamp: new Date(),
      }]);
    },
    onConnectionStateChange: (status) => {
      // Update voice status display
      const statusMap: Record<string, string> = {
        connected: 'Connected',
        reconnecting: 'Reconnecting...',
        disconnected: 'Disconnected',
        error: 'Connection Error',
      };
      setVoiceStatus(statusMap[status] || status);
    },
  });
  
  // Update existing handlers to use communication layer
  const handleSend = useCallback(() => {
    if (!inputText.trim()) return;
    
    // Add to local UI immediately
    const userMsg: Message = {
      id: Date.now().toString(),
      text: inputText,
      sender: 'user',
      timestamp: new Date(),
    };
    setMessages(prev => [...prev, userMsg]);
    
    // Send via communication layer
    commActions.sendMessage(inputText, {
      questionId: currentQuestionId,
    });
    
    setInputText('');
    onMessageSent?.(inputText);
  }, [inputText, currentQuestionId, commActions.sendMessage, onMessageSent]);
  
  const handleMicClick = useCallback(() => {
    commActions.toggleMicrophone();
  }, [commActions.toggleMicrophone]);
  
  // Update UI based on communication state
  const isMicOn = commState.isRecording;
  const isAgentSpeaking = commState.isPlaying;
  
  // ... rest of component ...
};
```

---

## 6. Backend Message Handlers

### 6.1 Enhanced agent.py Data Handler

```python
# Additions to src/agent/agent.py

@transport.event_handler("on_data_received")
async def on_data_received(transport, data, participant):
    """
    Handle all data channel messages from frontend.
    
    Message types:
    - user_text: Text message from user
    - user_audio_start/end: Audio stream control
    - user_audio_chunk: Audio data (handled separately)
    - barge_in: Interruption request
    - connection_ping: Health check
    - config_update: Configuration changes
    """
    p_id = get_participant_id(participant)
    
    try:
        payload = data.decode('utf-8') if isinstance(data, bytes) else str(data)
        json_data = json.loads(payload)
        msg_type = json_data.get("type")
        msg_id = json_data.get("messageId", "unknown")
        
        logger.debug(f"📨 [Data] Received {msg_type} from {p_id} (id: {msg_id})")
        
        # Handle barge-in immediately (highest priority)
        if msg_type == "barge_in":
            await handle_barge_in(transport, task, json_data, p_id)
            return
        
        # Handle user text message
        if msg_type == "user_text":
            await handle_user_text(transport, task, json_data, p_id)
            return
        
        # Handle audio stream control
        if msg_type in ["user_audio_start", "user_audio_end"]:
            await handle_audio_control(transport, task, json_data, p_id)
            return
        
        # Handle health check
        if msg_type == "connection_ping":
            await handle_ping(transport, json_data, p_id)
            return
        
        # Handle configuration updates
        if msg_type == "config_update":
            await handle_config_update(transport, json_data, p_id, keyword_interrupter)
            return
        
        # Unknown message type
        logger.warning(f"⚠️ [Data] Unknown message type: {msg_type}")
        
    except json.JSONDecodeError:
        # Might be binary audio data
        logger.debug(f"📦 [Data] Binary data from {p_id}: {len(data)} bytes")
    except Exception as e:
        logger.error(f"❌ [Data] Error processing message: {e}")
        await send_error(transport, p_id, "PROCESSING_ERROR", str(e))


async def handle_barge_in(transport, task, data, participant_id):
    """Handle barge-in/interruption request."""
    reason = data.get("reason", "unknown")
    detected_word = data.get("detectedWord")
    
    logger.info(f"🛑 [BargeIn] From {participant_id}: {reason} (word: {detected_word})")
    
    # Send interruption frame to stop TTS
    await task.queue_frame(InterruptionFrame())
    
    # Send acknowledgment
    await send_status(transport, participant_id, "interrupted", {
        "reason": reason,
        "detectedWord": detected_word,
    })


async def handle_user_text(transport, task, data, participant_id):
    """Handle text message from user."""
    text = data.get("text", "").strip()
    metadata = data.get("metadata", {})
    
    if not text:
        logger.warning(f"⚠️ [Text] Empty message from {participant_id}")
        return
    
    logger.info(f"💬 [Text] From {participant_id}: {text[:50]}...")
    
    # Queue frames for processing
    await task.queue_frames([
        InterruptionFrame(),  # Stop any ongoing TTS
        UserStartedSpeakingFrame(),
        TranscriptionFrame(
            user_id=participant_id,
            timestamp=data.get("timestamp", ""),
            text=text,
        ),
        UserStoppedSpeakingFrame(),
    ])


async def handle_audio_control(transport, task, data, participant_id):
    """Handle audio stream control messages."""
    msg_type = data.get("type")
    
    logger.debug(f"🎤 [Audio] {msg_type} from {participant_id}")
    
    if msg_type == "user_audio_start":
        await task.queue_frame(UserStartedSpeakingFrame())
    else:
        await task.queue_frame(UserStoppedSpeakingFrame())


async def handle_ping(transport, data, participant_id):
    """Handle connection health ping."""
    timestamp = data.get("timestamp")
    
    pong_payload = json.dumps({
        "type": "connection_pong",
        "timestamp": timestamp,
        "messageId": generate_message_id(),
        "serverTime": time.time() * 1000,
    })
    
    try:
        await transport.local_participant.publish_data(
            pong_payload.encode('utf-8'),
            reliable=True
        )
    except Exception as e:
        logger.error(f"❌ [Ping] Failed to send pong: {e}")


async def handle_config_update(transport, data, participant_id, keyword_interrupter):
    """Handle configuration updates."""
    feature = data.get("feature")
    enabled = data.get("enabled")
    
    logger.info(f"⚙️ [Config] Update from {participant_id}: {feature} = {enabled}")
    
    if feature == "wake_word" and keyword_interrupter:
        # Update keyword interrupter settings
        pass  # Implementation depends on keyword_interrupter API
    
    await send_status(transport, participant_id, "config_updated", {
        "feature": feature,
        "enabled": enabled,
    })


async def send_status(transport, participant_id, status, details=None):
    """Send status update to client."""
    payload = json.dumps({
        "type": "status_update",
        "status": status,
        "timestamp": time.time() * 1000,
        "messageId": generate_message_id(),
        "details": details,
    })
    
    try:
        await transport.local_participant.publish_data(
            payload.encode('utf-8'),
            reliable=True
        )
    except Exception as e:
        logger.error(f"❌ [Status] Failed to send: {e}")


async def send_error(transport, participant_id, code, message):
    """Send error message to client."""
    payload = json.dumps({
        "type": "error",
        "error": {
            "code": code,
            "message": message,
        },
        "timestamp": time.time() * 1000,
        "messageId": generate_message_id(),
    })
    
    try:
        await transport.local_participant.publish_data(
            payload.encode('utf-8'),
            reliable=True
        )
    except Exception as e:
        logger.error(f"❌ [Error] Failed to send error: {e}")


def generate_message_id():
    """Generate unique message ID."""
    return f"{int(time.time() * 1000)}-{os.urandom(4).hex()}"
```

---

## 7. State Synchronization Strategy

### 7.1 State Sync Protocol

```typescript
// src/web/types/sync.ts

/**
 * State synchronization between frontend and backend
 * 
 * Strategy:
 * - Backend is source of truth for agent state
 * - Frontend optimistically updates UI
 * - Periodic full state sync to reconcile
 * - Delta updates for efficiency
 */

export interface AgentState {
  /** Current agent status */
  status: 'idle' | 'listening' | 'thinking' | 'speaking';
  /** Current conversation context */
  context?: {
    questionId?: string;
    topic?: string;
  };
  /** Audio playback state */
  audio: {
    isPlaying: boolean;
    currentUtteranceId?: string;
    progress?: number;
  };
}

export interface StateSyncMessage {
  type: 'state_sync';
  /** Full state or delta */
  state: Partial<AgentState>;
  /** Sequence number for ordering */
  sequence: number;
  /** Timestamp */
  timestamp: number;
  /** Whether this is a full sync or delta */
  isFullSync: boolean;
}

export class StateSynchronizer {
  private lastSequence = 0;
  private localState: AgentState = {
    status: 'idle',
    audio: { isPlaying: false },
  };
  
  /**
   * Apply state update from server
   */
  applySync(message: StateSyncMessage): AgentState {
    // Ignore out-of-order messages
    if (message.sequence < this.lastSequence) {
      console.warn('[StateSync] Ignoring out-of-order message');
      return this.localState;
    }
    
    this.lastSequence = message.sequence;
    
    if (message.isFullSync) {
      this.localState = message.state as AgentState;
    } else {
      this.localState = { ...this.localState, ...message.state };
    }
    
    return this.localState;
  }
  
  /**
   * Get current local state
   */
  getState(): AgentState {
    return this.localState;
  }
  
  /**
   * Optimistically update local state
   */
  optimisticUpdate(update: Partial<AgentState>): void {
    this.localState = { ...this.localState, ...update };
  }
}
```

---

## 8. Performance Considerations

### 8.1 Memory Management

```typescript
// src/web/utils/memory.ts

/**
 * Memory management utilities for long-running sessions
 */

export class MemoryManager {
  private audioBufferPool: Float32Array[] = [];
  private maxPoolSize = 10;
  
  /**
   * Acquire buffer from pool or create new
   */
  acquireBuffer(size: number): Float32Array {
    // Find suitable buffer from pool
    const index = this.audioBufferPool.findIndex(b => b.length >= size);
    
    if (index >= 0) {
      return this.audioBufferPool.splice(index, 1)[0].subarray(0, size);
    }
    
    return new Float32Array(size);
  }
  
  /**
   * Return buffer to pool for reuse
   */
  releaseBuffer(buffer: Float32Array): void {
    if (this.audioBufferPool.length < this.maxPoolSize) {
      this.audioBufferPool.push(buffer);
    }
  }
  
  /**
   * Clear pool (call on disconnect)
   */
  clear(): void {
    this.audioBufferPool = [];
  }
}
```

### 8.2 Throttling & Debouncing

```typescript
// src/web/utils/throttle.ts

/**
 * Throttle utilities for high-frequency operations
 */

export function throttle<T extends (...args: unknown[]) => unknown>(
  fn: T,
  interval: number
): (...args: Parameters<T>) => void {
  let lastTime = 0;
  
  return (...args: Parameters<T>) => {
    const now = Date.now();
    
    if (now - lastTime >= interval) {
      lastTime = now;
      fn(...args);
    }
  };
}

export function debounce<T extends (...args: unknown[]) => unknown>(
  fn: T,
  delay: number
): (...args: Parameters<T>) => void {
  let timeoutId: NodeJS.Timeout;
  
  return (...args: Parameters<T>) => {
    clearTimeout(timeoutId);
    timeoutId = setTimeout(() => fn(...args), delay);
  };
}

// Usage in audio processing
const throttledVolumeUpdate = throttle((volume: number) => {
  updateUI(volume);
}, 100); // Update UI max 10 times per second
```

### 8.3 Performance Monitoring

```typescript
// src/web/utils/performance.ts

/**
 * Performance monitoring for communication layer
 */

export interface PerformanceMetrics {
  /** Average latency over last N samples */
  avgLatency: number;
  /** Message throughput (messages/second) */
  messageRate: number;
  /** Audio buffer underruns */
  audioUnderruns: number;
  /** Reconnection count */
  reconnections: number;
  /** Time spent in each connection state */
  stateDurations: Record<string, number>;
}

export class PerformanceMonitor {
  private latencySamples: number[] = [];
  private maxSamples = 100;
  private messageCount = 0;
  private lastCheckTime = Date.now();
  private stateEntryTime = Date.now();
  private currentState = 'idle';
  private stateDurations: Record<string, number> = {};
  
  recordLatency(latency: number): void {
    this.latencySamples.push(latency);
    
    if (this.latencySamples.length > this.maxSamples) {
      this.latencySamples.shift();
    }
  }
  
  recordMessage(): void {
    this.messageCount++;
  }
  
  recordStateChange(newState: string): void {
    const now = Date.now();
    const duration = now - this.stateEntryTime;
    
    this.stateDurations[this.currentState] = 
      (this.stateDurations[this.currentState] || 0) + duration;
    
    this.currentState = newState;
    this.stateEntryTime = now;
  }
  
  getMetrics(): PerformanceMetrics {
    const now = Date.now();
    const elapsed = (now - this.lastCheckTime) / 1000;
    
    const avgLatency = this.latencySamples.length > 0
      ? this.latencySamples.reduce((a, b) => a + b, 0) / this.latencySamples.length
      : 0;
    
    return {
      avgLatency,
      messageRate: this.messageCount / elapsed,
      audioUnderruns: 0, // Tracked separately
      reconnections: this.stateDurations['reconnecting'] || 0,
      stateDurations: { ...this.stateDurations },
    };
  }
}
```

---

## 9. Mobile Responsive Design

### 9.1 Mobile Detection Hook

```typescript
// src/web/hooks/useMobileResponsive.ts

/**
 * Mobile responsive hook for ContextAwareUI
 *
 * Features:
 * - Detect mobile devices (< 768px)
 * - Auto-resize floating window for mobile
 * - Adjust layout based on screen size
 * - Handle orientation changes
 */

import { useState, useEffect, useCallback } from 'react';

export interface MobileResponsiveState {
  /** Whether device is mobile */
  isMobile: boolean;
  /** Current screen width */
  width: number;
  /** Current screen height */
  height: number;
  /** Current orientation */
  orientation: 'portrait' | 'landscape';
  /** Safe area insets for notched devices */
  safeAreaInsets: {
    top: number;
    bottom: number;
    left: number;
    right: number;
  };
}

export interface WindowDimensions {
  width: number;
  height: number;
}

const MOBILE_BREAKPOINT = 768;

export function useMobileResponsive() {
  const [state, setState] = useState<MobileResponsiveState>({
    isMobile: false,
    width: typeof window !== 'undefined' ? window.innerWidth : 1024,
    height: typeof window !== 'undefined' ? window.innerHeight : 768,
    orientation: 'portrait',
    safeAreaInsets: { top: 0, bottom: 0, left: 0, right: 0 },
  });

  const updateDimensions = useCallback(() => {
    const width = window.innerWidth;
    const height = window.innerHeight;
    
    // Get safe area insets for notched devices
    const safeAreaTop = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--sat') || '0');
    const safeAreaBottom = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--sab') || '0');
    const safeAreaLeft = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--sal') || '0');
    const safeAreaRight = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--sar') || '0');

    setState({
      isMobile: width < MOBILE_BREAKPOINT,
      width,
      height,
      orientation: width > height ? 'landscape' : 'portrait',
      safeAreaInsets: {
        top: safeAreaTop,
        bottom: safeAreaBottom,
        left: safeAreaLeft,
        right: safeAreaRight,
      },
    });
  }, []);

  useEffect(() => {
    // Initial check
    updateDimensions();

    // Listen for resize events
    window.addEventListener('resize', updateDimensions);
    window.addEventListener('orientationchange', updateDimensions);

    return () => {
      window.removeEventListener('resize', updateDimensions);
      window.removeEventListener('orientationchange', updateDimensions);
    };
  }, [updateDimensions]);

  /**
   * Calculate optimal window dimensions for mobile
   */
  const getMobileWindowDimensions = useCallback((): WindowDimensions => {
    if (!state.isMobile) {
      return { width: 765, height: 510 }; // Default desktop size
    }

    // Mobile: full width minus padding, comfortable height
    const padding = 32; // 16px on each side
    const width = state.width - padding;
    const height = Math.min(state.height * 0.7, 600); // Max 70% of screen height

    return { width, height };
  }, [state.isMobile, state.width, state.height]);

  /**
   * Get responsive styles for the floating window
   */
  const getResponsiveWindowStyles = useCallback(() => {
    const dims = getMobileWindowDimensions();

    if (state.isMobile) {
      return {
        position: 'fixed' as const,
        top: '50%',
        left: '50%',
        transform: 'translate(-50%, -50%)',
        width: dims.width,
        height: dims.height,
        borderRadius: '1.5rem',
        margin: 0,
      };
    }

    // Desktop: floating window
    return {
      position: 'absolute' as const,
      bottom: '110%',
      right: 0,
      width: dims.width,
      height: dims.height,
      borderRadius: '2rem',
    };
  }, [state.isMobile, getMobileWindowDimensions]);

  return {
    ...state,
    getMobileWindowDimensions,
    getResponsiveWindowStyles,
  };
}
```

### 9.2 Mobile-Optimized Touch Interactions

```typescript
// src/web/hooks/useTouchGestures.ts

/**
 * Touch gesture handling for mobile devices
 *
 * Features:
 * - Swipe to close/minimize
 * - Pinch to resize
 * - Tap to expand
 * - Long press for context menu
 */

import { useRef, useCallback, useEffect } from 'react';

interface TouchPosition {
  x: number;
  y: number;
}

interface TouchGestureConfig {
  onSwipeLeft?: () => void;
  onSwipeRight?: () => void;
  onSwipeUp?: () => void;
  onSwipeDown?: () => void;
  onTap?: () => void;
  onLongPress?: () => void;
  onPinch?: (scale: number) => void;
}

export function useTouchGestures(
  elementRef: React.RefObject<HTMLElement>,
  config: TouchGestureConfig
) {
  const touchStart = useRef<TouchPosition | null>(null);
  const touchStartTime = useRef<number>(0);
  const longPressTimer = useRef<NodeJS.Timeout | null>(null);
  const initialDistance = useRef<number | null>(null);

  const SWIPE_THRESHOLD = 50; // Minimum distance for swipe
  const LONG_PRESS_DURATION = 500; // ms

  const handleTouchStart = useCallback((e: TouchEvent) => {
    const touch = e.touches[0];
    touchStart.current = { x: touch.clientX, y: touch.clientY };
    touchStartTime.current = Date.now();

    // Start long press timer
    if (config.onLongPress) {
      longPressTimer.current = setTimeout(() => {
        config.onLongPress?.();
        touchStart.current = null; // Prevent swipe after long press
      }, LONG_PRESS_DURATION);
    }

    // Track pinch start
    if (e.touches.length === 2 && config.onPinch) {
      const dx = e.touches[0].clientX - e.touches[1].clientX;
      const dy = e.touches[0].clientY - e.touches[1].clientY;
      initialDistance.current = Math.sqrt(dx * dx + dy * dy);
    }
  }, [config]);

  const handleTouchMove = useCallback((e: TouchEvent) => {
    // Cancel long press on move
    if (longPressTimer.current) {
      clearTimeout(longPressTimer.current);
      longPressTimer.current = null;
    }

    // Handle pinch
    if (e.touches.length === 2 && config.onPinch && initialDistance.current) {
      const dx = e.touches[0].clientX - e.touches[1].clientX;
      const dy = e.touches[0].clientY - e.touches[1].clientY;
      const distance = Math.sqrt(dx * dx + dy * dy);
      const scale = distance / initialDistance.current;
      config.onPinch(scale);
    }
  }, [config]);

  const handleTouchEnd = useCallback((e: TouchEvent) => {
    // Cancel long press timer
    if (longPressTimer.current) {
      clearTimeout(longPressTimer.current);
      longPressTimer.current = null;
    }

    if (!touchStart.current) return;

    const touch = e.changedTouches[0];
    const endX = touch.clientX;
    const endY = touch.clientY;
    const startX = touchStart.current.x;
    const startY = touchStart.current.y;

    const deltaX = endX - startX;
    const deltaY = endY - startY;
    const deltaTime = Date.now() - touchStartTime.current;

    // Determine gesture type
    const absX = Math.abs(deltaX);
    const absY = Math.abs(deltaY);

    if (absX < SWIPE_THRESHOLD && absY < SWIPE_THRESHOLD) {
      // Tap
      if (deltaTime < 200) {
        config.onTap?.();
      }
    } else if (absX > absY) {
      // Horizontal swipe
      if (deltaX > 0) {
        config.onSwipeRight?.();
      } else {
        config.onSwipeLeft?.();
      }
    } else {
      // Vertical swipe
      if (deltaY > 0) {
        config.onSwipeDown?.();
      } else {
        config.onSwipeUp?.();
      }
    }

    touchStart.current = null;
    initialDistance.current = null;
  }, [config]);

  useEffect(() => {
    const element = elementRef.current;
    if (!element) return;

    element.addEventListener('touchstart', handleTouchStart, { passive: true });
    element.addEventListener('touchmove', handleTouchMove, { passive: true });
    element.addEventListener('touchend', handleTouchEnd);

    return () => {
      element.removeEventListener('touchstart', handleTouchStart);
      element.removeEventListener('touchmove', handleTouchMove);
      element.removeEventListener('touchend', handleTouchEnd);
    };
  }, [elementRef, handleTouchStart, handleTouchMove, handleTouchEnd]);
}
```

---

## 10. Dynamic Video Grid Layout

### 10.1 Grid Layout Hook

```typescript
// src/web/hooks/useVideoGridLayout.ts

/**
 * Dynamic video grid layout hook
 *
 * Features:
 * - Automatic layout based on participant count
 * - 2 users: Vertical stack (up/down)
 * - 3-4 users: 2x2 grid
 * - 5+ users: 3x2 or masonry layout
 * - Responsive to container size
 */

import { useMemo } from 'react';
import { useParticipants } from '@livekit/components-react';

export type GridLayoutType = 'vertical' | 'split' | 'grid-2x2' | 'grid-3x2' | 'masonry';

export interface GridLayoutConfig {
  type: GridLayoutType;
  columns: number;
  rows: number;
  aspectRatio: string;
  gap: number;
}

export interface ParticipantTileData {
  id: string;
  identity: string;
  isSpeaking: boolean;
  isLocal: boolean;
  isAgent: boolean;
}

export function useVideoGridLayout() {
  const participants = useParticipants();

  const layout = useMemo<GridLayoutConfig>(() => {
    const count = participants.length + 1; // +1 for local participant

    switch (count) {
      case 1:
        return {
          type: 'vertical',
          columns: 1,
          rows: 1,
          aspectRatio: '16/9',
          gap: 16,
        };
      case 2:
        // You + Genie: Vertical stack
        return {
          type: 'vertical',
          columns: 1,
          rows: 2,
          aspectRatio: '16/9',
          gap: 16,
        };
      case 3:
      case 4:
        // 2x2 grid
        return {
          type: 'grid-2x2',
          columns: 2,
          rows: 2,
          aspectRatio: '4/3',
          gap: 16,
        };
      case 5:
      case 6:
        // 3x2 grid
        return {
          type: 'grid-3x2',
          columns: 3,
          rows: 2,
          aspectRatio: '4/3',
          gap: 12,
        };
      default:
        // Masonry for many participants
        return {
          type: 'masonry',
          columns: 3,
          rows: Math.ceil(count / 3),
          aspectRatio: '4/3',
          gap: 12,
        };
    }
  }, [participants.length]);

  const participantTiles = useMemo<ParticipantTileData[]>(() => {
    const tiles: ParticipantTileData[] = [];

    // Add remote participants
    participants.forEach((p) => {
      tiles.push({
        id: p.sid,
        identity: p.identity,
        isSpeaking: p.isSpeaking,
        isLocal: false,
        isAgent: p.identity.includes('agent') || p.identity.includes('bot'),
      });
    });

    return tiles;
  }, [participants]);

  const gridStyles = useMemo(() => {
    return {
      display: 'grid',
      gridTemplateColumns: `repeat(${layout.columns}, 1fr)`,
      gridTemplateRows: `repeat(${layout.rows}, 1fr)`,
      gap: `${layout.gap}px`,
      height: '100%',
      width: '100%',
      padding: `${layout.gap}px`,
    };
  }, [layout]);

  return {
    layout,
    participantTiles,
    gridStyles,
    participantCount: participants.length + 1,
  };
}
```

### 10.2 Enhanced ConferenceGrid Component

```typescript
// ConferenceGrid component with dynamic layout

interface ConferenceGridProps {
  isMicOn: boolean;
  isCameraOn: boolean;
  isAgentSpeaking: boolean;
  voiceStatus: string;
}

const ConferenceGrid: React.FC<ConferenceGridProps> = ({
  isMicOn,
  isCameraOn,
  isAgentSpeaking,
  voiceStatus,
}) => {
  const { layout, participantTiles, gridStyles, participantCount } = useVideoGridLayout();
  const participants = useParticipants();

  const tileVariants = {
    hidden: { opacity: 0, scale: 0.9 },
    visible: { opacity: 1, scale: 1 },
  };

  // Render participant tile
  const renderParticipantTile = (participant: Participant, index: number) => {
    const isLocal = participant instanceof LocalParticipant;
    const isAgent = participant.identity.includes('agent') || participant.identity.includes('bot');
    const isSpeaking = participant.isSpeaking;

    return (
      <motion.div
        key={participant.sid}
        variants={tileVariants}
        initial="hidden"
        animate="visible"
        transition={{ delay: index * 0.1 }}
        className={`relative rounded-[24px] overflow-hidden border-2 transition-all duration-300 ${
          isSpeaking
            ? 'border-lime-400 shadow-[0_0_20px_rgba(132,204,22,0.5)]'
            : 'border-softgray-700'
        } ${
          isAgent
            ? 'bg-gradient-to-br from-blueberry-600 to-blueberry-800'
            : 'bg-softgray-800'
        }`}
      >
        {isLocal ? (
          // Local participant (You)
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            {isCameraOn ? (
              <div className="absolute inset-0 bg-softgray-700 flex items-center justify-center">
                <span className="text-4xl">📷</span>
                <p className="absolute bottom-4 text-white/50 text-xs">Camera Feed</p>
              </div>
            ) : (
              <>
                <div className="w-20 h-20 rounded-full bg-softgray-600 flex items-center justify-center text-4xl border-4 border-softgray-500">
                  👤
                </div>
                <p className="mt-3 text-softgray-400 text-sm font-medium">You</p>
              </>
            )}
            <div className="absolute bottom-3 left-3 bg-black/40 backdrop-blur-md px-2 py-1 rounded-full border border-white/10 flex items-center gap-1.5">
              <div className={`w-2 h-2 rounded-full ${isMicOn ? 'bg-lime-500 animate-pulse' : 'bg-red-500'}`} />
              <span className="text-white/90 text-[10px] font-medium">
                {isMicOn ? 'Mic On' : 'Mic Off'}
              </span>
            </div>
          </div>
        ) : isAgent ? (
          // Agent (Genie)
          <div className="absolute inset-0 flex flex-col items-center justify-center p-4">
            <div className="w-28 h-28 relative">
              <GenieAvatar isSpeaking={isAgentSpeaking} isListening={isMicOn} />
            </div>
            <div className="mt-2 flex items-center gap-2 bg-black/20 backdrop-blur-md px-3 py-1 rounded-full">
              <span className="text-white text-xs font-bold tracking-wide">GENIE AI</span>
              {isAgentSpeaking && <AudioVisualizer active={true} />}
            </div>
          </div>
        ) : (
          // Other remote participant
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            <div className="w-20 h-20 rounded-full bg-softgray-600 flex items-center justify-center text-4xl border-4 border-softgray-500">
              👤
            </div>
            <p className="mt-3 text-softgray-400 text-sm font-medium">
              {participant.name || participant.identity}
            </p>
            {isSpeaking && (
              <div className="absolute bottom-3 left-3 bg-lime-500/20 backdrop-blur-md px-2 py-1 rounded-full border border-lime-500/30">
                <span className="text-lime-400 text-[10px] font-bold">SPEAKING</span>
              </div>
            )}
          </div>
        )}
      </motion.div>
    );
  };

  return (
    <div className="w-full h-full p-2 overflow-hidden">
      {participants.length === 0 ? (
        // Waiting for agent
        <div className="w-full h-full flex flex-col items-center justify-center">
          <div className="w-12 h-12 border-2 border-blueberry-500 border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-softgray-500 animate-pulse">Waiting for Agent to join...</p>
        </div>
      ) : (
        <div style={gridStyles}>
          {/* Local participant (You) - always first */}
          {renderParticipantTile(
            { sid: 'local', identity: 'You', isSpeaking: false } as LocalParticipant,
            0
          )}
          
          {/* Remote participants */}
          {participants.map((p, index) => renderParticipantTile(p, index + 1))}
        </div>
      )}
    </div>
  );
};
```

### 10.3 Integration with ContextAwareUI

```typescript
// Mobile responsive and dynamic grid integration in ContextAwareUI

export const ContextAwareUI: React.FC<ContextAwareUIProps> = (props) => {
  // ... existing state ...
  
  // Mobile responsive hook
  const { isMobile, getResponsiveWindowStyles } = useMobileResponsive();
  
  // Touch gestures for mobile
  const containerRef = useRef<HTMLDivElement>(null);
  useTouchGestures(containerRef, {
    onSwipeDown: () => {
      if (isMobile && isOpen) {
        setIsOpen(false);
      }
    },
    onTap: () => {
      if (isMobile && !isOpen) {
        setIsOpen(true);
      }
    },
  });
  
  // Get responsive window styles
  const windowStyles = getResponsiveWindowStyles();
  
  // Render UI with mobile adaptations
  const renderUIContent = () => (
    <motion.div
      ref={containerRef}
      initial={{ opacity: 0, scale: 0.8, y: 20 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.8, y: 20 }}
      transition={{ type: 'spring', stiffness: 250, damping: 25 }}
      style={{
        ...windowStyles,
        zIndex: 100,
      }}
      className={`bg-cloud-50 shadow-2xl overflow-hidden flex flex-col md:flex-row p-2 gap-2 pointer-events-auto ${
        !isFullScreen && !isMobile && 'border-2 border-softgray-100'
      }`}
    >
      {/* Mobile close button */}
      {isMobile && (
        <button
          onClick={() => setIsOpen(false)}
          className="absolute top-4 right-4 z-50 p-2 bg-white/80 rounded-full shadow-lg"
        >
          <Minimize2 className="w-5 h-5 text-softgray-600" />
        </button>
      )}
      
      {/* Main conference area with dynamic grid */}
      <div className="relative flex-1 bg-softgray-50 rounded-[1.5rem] overflow-hidden flex flex-col h-[55%] md:h-full w-full border border-softgray-100 shadow-inner">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-3 bg-white/50 backdrop-blur-sm border-b border-softgray-100">
          <div className="flex items-center gap-2">
            <div className="w-6 h-6">
              <GenieLamp />
            </div>
            <span className="font-fredoka font-bold text-blueberry-600">Univox</span>
          </div>
          {!isMobile && (
            <div className="flex items-center gap-2">
              {/* Desktop controls */}
            </div>
          )}
        </div>
        
        {/* Dynamic video grid */}
        <ConferenceGrid
          isMicOn={isMicOn}
          isCameraOn={isCameraOn}
          isAgentSpeaking={isAgentSpeaking}
          voiceStatus={voiceStatus}
        />
      </div>
      
      {/* Chat sidebar - hidden on mobile in theater mode */}
      {!isTheaterMode && (
        <div className="flex flex-col h-[45%] md:h-full w-full bg-white rounded-[1.5rem] border border-softgray-200 relative z-40 overflow-hidden shadow-sm">
          {/* Chat content */}
          <MessageList messages={messages} messagesEndRef={messagesEndRef} />
        </div>
      )}
    </motion.div>
  );
  
  // ... rest of component
};
```

---

## Summary

This detailed design document provides:

1. **Complete message serialization** with binary optimization for audio
2. **Robust connection state machine** with exponential backoff
3. **Audio streaming protocol** with jitter buffering
4. **Comprehensive error handling** with recovery strategies
5. **Clean integration** with existing ContextAwareUI
6. **Backend message handlers** for all message types
7. **State synchronization** between frontend and backend
8. **Performance optimizations** for long-running sessions
9. **Mobile responsive design** with auto-resizing and touch gestures
10. **Dynamic video grid** that adapts to participant count (vertical for 2 users, 2x2 for 3-4, masonry for 5+)

All components are designed to work together while maintaining backward compatibility with the existing UI.
