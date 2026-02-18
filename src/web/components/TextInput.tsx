import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { Mic, Camera, Send } from 'lucide-react';

interface TextInputProps {
  onSendMessage: (message: string) => void;
  onToggleMic: () => void;
  onToggleCamera: () => void;
  isMicActive?: boolean;
  isCameraActive?: boolean;
  className?: string;
}

export const TextInput: React.FC<TextInputProps> = ({
  onSendMessage,
  onToggleMic,
  onToggleCamera,
  isMicActive = false,
  isCameraActive = false,
  className = '',
}) => {
  const [inputValue, setInputValue] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (inputValue.trim()) {
      onSendMessage(inputValue.trim());
      setInputValue('');
    }
  };

  return (
    <motion.form
      onSubmit={handleSubmit}
      className={`flex items-center gap-3 bg-white rounded-full px-4 py-3 shadow-pop ${className}`}
      initial={{ y: 20, opacity: 0 }}
      animate={{ y: 0, opacity: 1 }}
      transition={{ type: 'spring', stiffness: 300, damping: 20 }}
    >
      <input
        type="text"
        value={inputValue}
        onChange={(e) => setInputValue(e.target.value)}
        placeholder="Ask me anything..."
        className="flex-1 bg-transparent text-lg text-softgray-800 placeholder:text-softgray-400 focus:outline-none"
      />

      <div className="flex items-center gap-2">
        <motion.button
          type="button"
          onClick={onToggleMic}
          whileHover={{ scale: 1.1 }}
          whileTap={{ scale: 0.9 }}
          className={`w-12 h-12 rounded-full flex items-center justify-center transition-colors ${
            isMicActive
              ? 'bg-lime-500 text-white'
              : 'bg-blueberry-100 text-blueberry-600 hover:bg-blueberry-200'
          }`}
        >
          <Mic size={24} />
        </motion.button>

        <motion.button
          type="button"
          onClick={onToggleCamera}
          whileHover={{ scale: 1.1 }}
          whileTap={{ scale: 0.9 }}
          className={`w-12 h-12 rounded-full flex items-center justify-center transition-colors ${
            isCameraActive
              ? 'bg-tangerine-500 text-white'
              : 'bg-blueberry-100 text-blueberry-600 hover:bg-blueberry-200'
          }`}
        >
          <Camera size={24} />
        </motion.button>

        <motion.button
          type="submit"
          whileHover={{ scale: 1.1 }}
          whileTap={{ scale: 0.9 }}
          className="w-12 h-12 rounded-full bg-blueberry-500 text-white flex items-center justify-center hover:bg-blueberry-600 transition-colors"
        >
          <Send size={24} />
        </motion.button>
      </div>
    </motion.form>
  );
};
