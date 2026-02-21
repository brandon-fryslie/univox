/**
 * Message type definitions for bidirectional communication
 * between ContextAwareUI and the backend agent
 */

// =============================================================================
// Message Types
// =============================================================================

export type MessageType =
  | 'user_text'
  | 'user_audio_start'
  | 'user_audio_chunk'
  | 'user_audio_end'
  | 'agent_text'
  | 'agent_audio_start'
  | 'agent_audio_chunk'
  | 'agent_audio_end'
  | 'chat_message'
  | 'message_ack'
  | 'barge_in'
  | 'wake_word_detected'
  | 'interruption_word_detected'
  | 'connection_ping'
  | 'connection_pong'
  | 'error'
  | 'status_update'
  | 'state_sync';

// =============================================================================
// Base Message Interface
// =============================================================================

export interface BaseMessage {
  type: MessageType;
  timestamp: number;
  messageId: string;
}

// =============================================================================
// User Messages
// =============================================================================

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
 * Audio stream control messages
 */
export interface AudioStreamControlMessage extends BaseMessage {
  type: 'user_audio_start' | 'user_audio_end' | 'agent_audio_start' | 'agent_audio_end';
  sampleRate?: number;
  channels?: number;
  codec?: 'opus' | 'pcm';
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

// =============================================================================
// Control Messages
// =============================================================================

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

// =============================================================================
// Connection Health Messages
// =============================================================================

/**
 * Connection health messages
 */
export interface ConnectionHealthMessage extends BaseMessage {
  type: 'connection_ping' | 'connection_pong';
  latency?: number;
}

// =============================================================================
// Status & Error Messages
// =============================================================================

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
 * Chat message from agent (for chat history display)
 */
export interface ChatMessage extends BaseMessage {
  type: 'chat_message';
  sender: 'user' | 'assistant';
  text: string;
  inReplyTo?: string;
  metadata?: {
    source?: string;
    model?: string;
    processedBy?: string;
  };
}

/**
 * Message acknowledgment
 */
export interface MessageAck extends BaseMessage {
  type: 'message_ack';
  inReplyTo: string;
  status: 'received' | 'processing' | 'sent' | 'error';
}

// =============================================================================
// State Sync Messages
// =============================================================================

/**
 * Agent state interface
 */
export interface AgentState {
  status: 'idle' | 'listening' | 'thinking' | 'speaking';
  context?: {
    questionId?: string;
    topic?: string;
  };
  audio: {
    isPlaying: boolean;
    currentUtteranceId?: string;
    progress?: number;
  };
}

/**
 * State sync message
 */
export interface StateSyncMessage extends BaseMessage {
  type: 'state_sync';
  state: Partial<AgentState>;
  sequence: number;
  isFullSync: boolean;
}

// =============================================================================
// Union Type
// =============================================================================

export type Message =
  | UserTextMessage
  | AudioChunkMessage
  | AudioStreamControlMessage
  | BargeInMessage
  | WakeWordMessage
  | ConnectionHealthMessage
  | ErrorMessage
  | StatusUpdateMessage
  | StateSyncMessage
  | ChatMessage
  | MessageAck;

// =============================================================================
// Type Guards
// =============================================================================

export function isUserTextMessage(msg: Message): msg is UserTextMessage {
  return msg.type === 'user_text';
}

export function isAudioChunkMessage(msg: Message): msg is AudioChunkMessage {
  return msg.type === 'user_audio_chunk' || msg.type === 'agent_audio_chunk';
}

export function isBargeInMessage(msg: Message): msg is BargeInMessage {
  return msg.type === 'barge_in';
}

export function isWakeWordMessage(msg: Message): msg is WakeWordMessage {
  return msg.type === 'wake_word_detected' || msg.type === 'interruption_word_detected';
}

export function isConnectionHealthMessage(msg: Message): msg is ConnectionHealthMessage {
  return msg.type === 'connection_ping' || msg.type === 'connection_pong';
}

export function isErrorMessage(msg: Message): msg is ErrorMessage {
  return msg.type === 'error';
}

export function isStatusUpdateMessage(msg: Message): msg is StatusUpdateMessage {
  return msg.type === 'status_update';
}

export function isChatMessage(msg: Message): msg is ChatMessage {
  return msg.type === 'chat_message';
}

export function isMessageAck(msg: Message): msg is MessageAck {
  return msg.type === 'message_ack';
}

// =============================================================================
// Serialization Utilities
// =============================================================================

export const MESSAGE_VERSION = '1.0';

/**
 * Serialize message for transmission
 */
export function serializeMessage(msg: Message): Uint8Array {
  const encoder = new TextEncoder();

  if (isAudioChunkMessage(msg)) {
    // Binary format for audio: [header][payload]
    // Header: 1 byte type + 4 bytes sequence number + 4 bytes timestamp + 2 bytes payload length
    const header = new ArrayBuffer(11);
    const view = new DataView(header);
    view.setUint8(0, msg.type === 'user_audio_chunk' ? 0x01 : 0x02);
    view.setUint32(1, msg.sequenceNumber);
    view.setUint32(5, msg.timestamp);
    view.setUint16(9, msg.chunk.length);

    const combined = new Uint8Array(header.byteLength + msg.chunk.length);
    combined.set(new Uint8Array(header), 0);
    combined.set(msg.chunk, header.byteLength);
    return combined;
  }

  // JSON for all other messages
  return encoder.encode(
    JSON.stringify({
      ...msg,
      _v: MESSAGE_VERSION,
    })
  );
}

/**
 * Deserialize message from received data
 */
export function deserializeMessage(data: Uint8Array): Message | null {
  // Try binary first (audio chunks)
  if (data.length > 11) {
    const view = new DataView(data.buffer);
    const typeId = view.getUint8(0);

    if (typeId === 0x02) {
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

/**
 * Runtime message validation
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
      return typeof (msg as unknown as UserTextMessage).text === 'string';

    case 'user_audio_chunk':
    case 'agent_audio_chunk': {
      const audioMsg = msg as unknown as AudioChunkMessage;
      return (
        audioMsg.chunk instanceof Uint8Array &&
        typeof audioMsg.sequenceNumber === 'number'
      );
    }

    case 'barge_in': {
      const bargeMsg = msg as unknown as BargeInMessage;
      return ['user_interrupt', 'wake_word', 'keyword_detected'].includes(
        bargeMsg.reason
      );
    }

    default:
      return true;
  }
}

// =============================================================================
// Helper Functions
// =============================================================================

export function generateMessageId(): string {
  return `${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
}
