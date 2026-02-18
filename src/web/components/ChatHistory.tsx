import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: Date;
}

interface ChatHistoryProps {
  messages: ChatMessage[];
  className?: string;
}

export const ChatHistory: React.FC<ChatHistoryProps> = ({
  messages,
  className = '',
}) => {
  const scrollRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  return (
    <div
      ref={scrollRef}
      className={`flex flex-col gap-4 overflow-y-auto p-4 ${className}`}
    >
      <AnimatePresence initial={false}>
        {messages.map((message) => (
          <motion.div
            key={message.id}
            initial={{ opacity: 0, y: 20, scale: 0.9 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, scale: 0.9 }}
            transition={{ type: 'spring', stiffness: 300, damping: 20 }}
            className={`max-w-[80%] ${
              message.role === 'user' ? 'self-end' : 'self-start'
            }`}
          >
            <div
              className={`rounded-3xl px-5 py-3 shadow-pop ${
                message.role === 'user'
                  ? 'bg-blueberry-500 text-white rounded-br-lg'
                  : 'bg-white text-softgray-800 rounded-bl-lg'
              }`}
            >
              <p className="text-lg leading-relaxed">{message.content}</p>
            </div>
            <span
              className={`text-xs text-softgray-400 mt-1 block ${
                message.role === 'user' ? 'text-right' : 'text-left'
              }`}
            >
              {message.timestamp.toLocaleTimeString([], {
                hour: '2-digit',
                minute: '2-digit',
              })}
            </span>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
};
