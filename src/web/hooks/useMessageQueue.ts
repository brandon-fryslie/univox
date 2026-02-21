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
import { UserTextMessage, generateMessageId } from '@/types/messages';

export type MessageStatus = 'pending' | 'sending' | 'sent' | 'failed';

export interface QueuedMessage extends UserTextMessage {
  status: MessageStatus;
  retryCount: number;
}

export interface MessageQueueState {
  messages: QueuedMessage[];
  pendingCount: number;
}

export interface MessageQueueConfig {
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

  // Update state from queue
  const updateState = useCallback(() => {
    setState({
      messages: [...queueRef.current],
      pendingCount: queueRef.current.filter((m) => m.status === 'pending' || m.status === 'sending')
        .length,
    });
  }, []);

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
          await new Promise((resolve) => setTimeout(resolve, retryDelay * message.retryCount));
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
  }, [room, maxRetries, retryDelay, updateState]);

  // Add message to queue
  const enqueueMessage = useCallback(
    (text: string, metadata?: Record<string, unknown>) => {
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
    },
    [processQueue, updateState]
  );

  // Retry failed message
  const retryMessage = useCallback(
    (messageId: string) => {
      const message = queueRef.current.find((m) => m.messageId === messageId);
      if (message && message.status === 'failed') {
        message.status = 'pending';
        message.retryCount = 0;
        updateState();
        processQueue();
      }
    },
    [processQueue, updateState]
  );

  return {
    state,
    enqueueMessage,
    retryMessage,
  };
}
