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
import {
  ConnectionHealthMessage,
  StatusUpdateMessage,
  generateMessageId,
} from '@/types/messages';

export type ConnectionStatus =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'disconnected'
  | 'error';

export interface ConnectionError {
  code: string;
  message: string;
  recoverable: boolean;
  timestamp: number;
}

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

export interface ConnectionStateType {
  status: ConnectionStatus;
  error: ConnectionError | null;
  metrics: ConnectionMetrics;
}

export interface ConnectionConfig {
  url: string;
  token: string;
  roomName: string;
  maxReconnectAttempts?: number;
  baseReconnectDelay?: number;
  maxReconnectDelay?: number;
  healthCheckInterval?: number;
  healthCheckTimeout?: number;
}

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

/**
 * Calculate reconnect delay with exponential backoff and jitter
 */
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

export function useLiveKitConnection(config: ConnectionConfig) {
  const roomRef = useRef<Room | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const healthCheckIntervalRef = useRef<NodeJS.Timeout | null>(null);
  const stateEntryTimeRef = useRef<number>(Date.now());

  const [state, setState] = useState<ConnectionStateType>({
    status: 'idle',
    error: null,
    metrics: {
      latency: 0,
      lastPingTime: 0,
      reconnectAttempt: 0,
      bytesSent: 0,
      bytesReceived: 0,
      stateDuration: 0,
    },
  });

  // Update state duration
  const updateStateDuration = useCallback(() => {
    const duration = Date.now() - stateEntryTimeRef.current;
    setState((prev) => ({
      ...prev,
      metrics: { ...prev.metrics, stateDuration: duration },
    }));
  }, []);

  // Send health check ping
  const sendPing = useCallback(() => {
    const room = roomRef.current;
    if (!room || room.state !== ConnectionState.Connected) return;

    const pingMessage: ConnectionHealthMessage = {
      type: 'connection_ping',
      timestamp: Date.now(),
      messageId: generateMessageId(),
    };

    setState((prev) => ({
      ...prev,
      metrics: { ...prev.metrics, lastPingTime: Date.now() },
    }));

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
    // CRITICAL: Clean up any existing room first to prevent stale peer connections
    // This fixes the "could not createOffer with closed peer connection" error
    if (roomRef.current) {
      console.log('[LiveKitConnection] Cleaning up existing room before connecting');
      try {
        // Disconnect the old room and clear the reference
        await roomRef.current.disconnect();
      } catch (err) {
        console.warn('[LiveKitConnection] Error disconnecting old room:', err);
      }
      roomRef.current = null;
    }

    setState((prev) => ({
      ...prev,
      status: prev.metrics.reconnectAttempt > 0 ? 'reconnecting' : 'connecting',
      error: null,
    }));

    try {
      // Create a fresh Room instance
      const room = new Room({
        adaptiveStream: true,
        dynacast: true,
      });

      // Set up event listeners
      room.on(RoomEvent.Connected, () => {
        console.log('[LiveKitConnection] Connected to room');
        stateEntryTimeRef.current = Date.now();

        setState((prev) => ({
          ...prev,
          status: 'connected',
          metrics: {
            ...prev.metrics,
            reconnectAttempt: 0,
            connectedAt: Date.now(),
          },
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
        stateEntryTimeRef.current = Date.now();

        setState((prev) => ({ ...prev, status: 'disconnected' }));

        // Stop health checks
        if (healthCheckIntervalRef.current) {
          clearInterval(healthCheckIntervalRef.current);
          healthCheckIntervalRef.current = null;
        }

        // Attempt reconnection
        attemptReconnect();
      });

      room.on(RoomEvent.ConnectionStateChanged, (connectionState) => {
        console.log('[LiveKitConnection] State changed:', connectionState);
      });

      room.on(RoomEvent.DataReceived, (payload) => {
        try {
          const decoder = new TextDecoder();
          const data = JSON.parse(decoder.decode(payload));

          if (data.type === 'connection_pong') {
            const latency = Date.now() - data.timestamp;
            setState((prev) => ({
              ...prev,
              metrics: { ...prev.metrics, latency },
            }));
          }
        } catch {
          // Not a JSON message, ignore
        }
      });

      await room.connect(config.url, config.token);
      roomRef.current = room;
    } catch (err) {
      console.error('[LiveKitConnection] Connection failed:', err);
      setState((prev) => ({
        ...prev,
        status: 'error',
        error: {
          code: 'CONNECTION_FAILED',
          message: err instanceof Error ? err.message : 'Connection failed',
          recoverable: true,
          timestamp: Date.now(),
        },
      }));
      attemptReconnect();
    }
  }, [config.url, config.token, config.healthCheckInterval, sendPing]);

  // Reconnection logic
  const attemptReconnect = useCallback(() => {
    const maxAttempts = config.maxReconnectAttempts ?? 10;

    setState((prev) => {
      if (prev.metrics.reconnectAttempt >= maxAttempts) {
        console.error('[LiveKitConnection] Max reconnection attempts reached');
        return {
          ...prev,
          status: 'error',
          error: {
            code: 'MAX_RECONNECT',
            message: 'Max reconnection attempts reached',
            recoverable: false,
            timestamp: Date.now(),
          },
        };
      }

      const delay = calculateReconnectDelay(prev.metrics.reconnectAttempt);
      console.log(
        `[LiveKitConnection] Reconnecting in ${delay}ms (attempt ${prev.metrics.reconnectAttempt + 1})`
      );

      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }

      reconnectTimeoutRef.current = setTimeout(() => {
        connect();
      }, delay);

      return {
        ...prev,
        metrics: {
          ...prev.metrics,
          reconnectAttempt: prev.metrics.reconnectAttempt + 1,
        },
      };
    });
  }, [config.maxReconnectAttempts, connect]);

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

    stateEntryTimeRef.current = Date.now();

    setState({
      status: 'disconnected',
      error: null,
      metrics: {
        latency: 0,
        lastPingTime: 0,
        reconnectAttempt: 0,
        bytesSent: 0,
        bytesReceived: 0,
        stateDuration: 0,
      },
    });
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      disconnect();
    };
  }, [disconnect]);

  // Update state duration periodically
  useEffect(() => {
    const interval = setInterval(updateStateDuration, 1000);
    return () => clearInterval(interval);
  }, [updateStateDuration]);

  return {
    room: roomRef.current,
    state,
    connect,
    disconnect,
  };
}
