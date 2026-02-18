"use client";

import React, { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import ConferenceArea from './ConferenceArea';
import { ChatHistory } from './ChatHistory';
import { TextInput } from './TextInput';
import RobotMascot from './RobotMascot';
import { useConferenceStore } from '../hooks/useConferenceStore';
import { useLiveKit } from '../hooks/useLiveKit';

export const LivingCompanion: React.FC = () => {
  const {
    isConnected,
    isConnecting,
    error,
    conferenceState,
    participants,
    messages,
    isMicActive,
    isCameraActive,
    localStream,
    setConferenceState,
    addMessage,
    toggleMic,
    toggleCamera,
  } = useConferenceStore();

  const { connect, disconnect, toggleCamera: toggleLiveKitCamera, toggleMicrophone } = useLiveKit();
  const [token, setToken] = useState<string>('');

  // Auto-connect when component mounts
  useEffect(() => {
    // Generate or fetch token here
    // For now, we'll use a placeholder that should be replaced with actual token generation
    const generatedToken = process.env.NEXT_PUBLIC_LIVEKIT_TOKEN || '';
    setToken(generatedToken);
    
    if (generatedToken && !isConnected && !isConnecting) {
      connect(generatedToken);
    }

    return () => {
      disconnect();
    };
  }, [connect, disconnect, isConnected, isConnecting]);

  const handleSendMessage = (content: string) => {
    const newMessage = {
      id: Date.now().toString(),
      role: 'user' as const,
      content,
      timestamp: new Date(),
    };
    addMessage(newMessage);

    // Simulate assistant response (replace with actual API call)
    setTimeout(() => {
      const response = {
        id: (Date.now() + 1).toString(),
        role: 'assistant' as const,
        content: `You said: ${content}`,
        timestamp: new Date(),
      };
      addMessage(response);
    }, 1000);
  };

  const handleToggleMic = () => {
    toggleMic();
    toggleMicrophone();
  };

  const handleToggleCamera = () => {
    toggleCamera();
    toggleLiveKitCamera();
  };

  return (
    <div className="flex flex-col h-screen bg-sunshine-50 relative">
      {/* Error Display */}
      <AnimatePresence>
        {error && (
          <motion.div
            initial={{ opacity: 0, y: -20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -20 }}
            className="bg-tangerine-500 text-white px-4 py-2 text-center z-50"
          >
            {error}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Main Content Area - Side by Side Layout */}
      <div className="flex flex-1 overflow-hidden gap-4 p-4">
        {/* Conference Area - Left Side */}
        <ConferenceArea
          state={conferenceState}
          participants={participants}
          localStream={localStream}
          onStateChange={setConferenceState}
        />

        {/* Chat Area - Right Side */}
        <div className="flex flex-col flex-1 bg-white rounded-4xl shadow-lg overflow-hidden min-w-[300px]">
          <ChatHistory messages={messages} className="flex-1" />
        </div>
      </div>

      {/* Input Area - Fixed at Bottom */}
      <div className="px-4 pb-4">
        <TextInput
          onSendMessage={handleSendMessage}
          onToggleMic={handleToggleMic}
          onToggleCamera={handleToggleCamera}
          isMicActive={isMicActive}
          isCameraActive={isCameraActive}
        />
      </div>

      {/* Robot Mascot - Fixed Bottom Right */}
      <RobotMascot />

      {/* Connection Status */}
      <motion.div
        className={`fixed top-20 right-4 w-3 h-3 rounded-full z-50 ${
          isConnected ? 'bg-lime-500' : isConnecting ? 'bg-tangerine-500' : 'bg-red-500'
        }`}
        animate={{ scale: isConnecting ? [1, 1.2, 1] : 1 }}
        transition={{ repeat: isConnecting ? Infinity : 0, duration: 1 }}
      />
    </div>
  );
};
