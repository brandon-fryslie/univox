/**
 * Hooks index file
 * Exports all custom hooks for the application
 */

// Communication hooks
export { useLiveKitConnection, calculateReconnectDelay } from './useLiveKitConnection';
export type {
  ConnectionStatus,
  ConnectionError,
  ConnectionMetrics,
  ConnectionStateType as ConnectionState,
  ConnectionConfig,
  ReconnectionConfig,
} from './useLiveKitConnection';

export { useAudioManager } from './useAudioManager';
export type { AudioConfig, AudioState } from './useAudioManager';

export { useSpeechRecognition } from './useSpeechRecognition';
export type {
  SpeechRecognitionConfig,
  SpeechRecognitionState,
  SpeechRecognitionCallbacks,
} from './useSpeechRecognition';

export { useMessageQueue } from './useMessageQueue';
export type { MessageStatus, QueuedMessage, MessageQueueState, MessageQueueConfig } from './useMessageQueue';

export { useGenieCommunication } from './useGenieCommunication';
export type {
  GenieCommunicationConfig,
  GenieCommunicationState,
  GenieCommunicationActions,
} from './useGenieCommunication';

// UI hooks
export { useMobileResponsive } from './useMobileResponsive';
export type { MobileResponsiveState, WindowDimensions } from './useMobileResponsive';

export { useVideoGridLayout } from './useVideoGridLayout';
export type { GridLayoutType, GridLayoutConfig, ParticipantTileData } from './useVideoGridLayout';

// Existing hooks
export { useConferenceStore } from './useConferenceStore';
export type { Participant, ChatMessage } from './useConferenceStore';

export { useLiveKit } from './useLiveKit';
export { useSurveyStore } from './useSurveyStore';
