"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Bot, X, Send, Sparkles, Mic, MessageSquare, Volume2, Activity } from "lucide-react";

interface Message {
  id: string;
  text: string;
  sender: "user" | "bot";
  timestamp: Date;
}

interface LabPartnerProps {
  currentQuestionId?: string;
  currentQuestionText?: string;
  hint?: string;
  onVoiceModeChange?: (isVoiceMode: boolean) => void;
}

const initialMessages: Message[] = [
  {
    id: "1",
    text: "👋 Hi there! I'm your Lab Partner Bot! Ready to explore science together? 🔬",
    sender: "bot",
    timestamp: new Date(),
  },
];

// Simulated hints based on question keywords
const getHintForQuestion = (questionText?: string): string => {
  if (!questionText) return "💡 Need a hint? Think about what you've learned in class!";
  
  const lowerText = questionText.toLowerCase();
  if (lowerText.includes("water") || lowerText.includes("h2o")) {
    return "💡 Remember: Water is made of two hydrogen atoms and one oxygen atom - H2O!";
  } else if (lowerText.includes("planet") || lowerText.includes("solar")) {
    return "💡 Think about how many planets orbit our Sun. Pluto used to be one! 🪐";
  } else if (lowerText.includes("atom") || lowerText.includes("molecule")) {
    return "💡 Atoms are the building blocks of everything! Two or more atoms make a molecule.";
  } else if (lowerText.includes("gravity") || lowerText.includes("force")) {
    return "💡 Gravity pulls things toward the Earth - it's what keeps your feet on the ground!";
  }
  return "💡 Take your time! Read the question carefully and think about the key words.";
};

export default function LabPartner({ 
  currentQuestionId, 
  currentQuestionText,
  hint,
  onVoiceModeChange 
}: LabPartnerProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>(initialMessages);
  const [inputText, setInputText] = useState("");
  const [shouldWiggle, setShouldWiggle] = useState(false);
  const [showStuckToast, setShowStuckToast] = useState(false);
  const [isVoiceMode, setIsVoiceMode] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const stuckTimerRef = useRef<NodeJS.Timeout | null>(null);
  const lastQuestionIdRef = useRef<string | undefined>(undefined);

  // Wiggle animation every 10 seconds when closed
  useEffect(() => {
    if (isOpen) return;

    const interval = setInterval(() => {
      setShouldWiggle(true);
      setTimeout(() => setShouldWiggle(false), 1000);
    }, 10000);

    return () => clearInterval(interval);
  }, [isOpen]);

  // Stuck timer: detect when user stays on same question > 15 seconds
  useEffect(() => {
    // Clear existing timer
    if (stuckTimerRef.current) {
      clearTimeout(stuckTimerRef.current);
      stuckTimerRef.current = null;
    }

    // Hide toast when question changes
    setShowStuckToast(false);

    // Start new timer if question is provided and chat is not open
    if (currentQuestionId && !isOpen) {
      stuckTimerRef.current = setTimeout(() => {
        // Only show if still on same question
        if (lastQuestionIdRef.current === currentQuestionId) {
          setShowStuckToast(true);
          setShouldWiggle(true);
          setTimeout(() => setShouldWiggle(false), 1500);
        }
      }, 15000);
      lastQuestionIdRef.current = currentQuestionId;
    }

    return () => {
      if (stuckTimerRef.current) {
        clearTimeout(stuckTimerRef.current);
      }
    };
  }, [currentQuestionId, isOpen]);

  // Notify parent of voice mode changes
  useEffect(() => {
    onVoiceModeChange?.(isVoiceMode);
  }, [isVoiceMode, onVoiceModeChange]);

  // Scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Handle stuck toast click
  const handleStuckToastClick = useCallback(() => {
    setShowStuckToast(false);
    setIsOpen(true);
    
    // Add hint message
    const hintMessage = hint || getHintForQuestion(currentQuestionText);
    const botMessage: Message = {
      id: Date.now().toString(),
      text: hintMessage,
      sender: "bot",
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, botMessage]);
  }, [currentQuestionText, hint]);

  // Toggle voice mode
  const toggleVoiceMode = useCallback(() => {
    setIsVoiceMode((prev) => !prev);
    if (!isVoiceMode) {
      // Starting voice mode
      setIsRecording(true);
    } else {
      // Stopping voice mode
      setIsRecording(false);
    }
  }, [isVoiceMode]);

  const handleSend = () => {
    if (!inputText.trim()) return;

    const userMessage: Message = {
      id: Date.now().toString(),
      text: inputText,
      sender: "user",
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setInputText("");

    // Simulate bot response
    setTimeout(() => {
      const botResponses = [
        "🧪 That's a great question! Let me think about that...",
        "🔬 Science is all about curiosity! What else would you like to know?",
        "🌟 Excellent! You're thinking like a true scientist!",
        "⚡ Wow! That's an interesting observation!",
        "🎯 Let me help you discover the answer together!",
      ];
      const randomResponse =
        botResponses[Math.floor(Math.random() * botResponses.length)];

      const botMessage: Message = {
        id: (Date.now() + 1).toString(),
        text: randomResponse,
        sender: "bot",
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, botMessage]);
    }, 1000);
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  // Simulated audio visualizer bars - 3 bars for procedural animation
  const AudioVisualizer = () => (
    <div className="flex items-center justify-center gap-1 h-16">
      {[...Array(3)].map((_, i) => (
        <motion.div
          key={i}
          className="w-3 bg-[#FF8C42] rounded-full"
          animate={{
            height: isRecording ? [16, 48, 24, 56, 32, 40] : 16,
          }}
          transition={{
            duration: 0.5,
            repeat: Infinity,
            delay: i * 0.15,
          }}
        />
      ))}
    </div>
  );

  // VoiceSession sub-component - conditionally renders when voice mode is activated
  // Features procedural audio visualizer and LiveKit integration point
  const VoiceSession = () => {
    return (
      <div className="h-full flex flex-col items-center justify-center gap-4">
        {/* LiveKit Audio Output Integration Point */}
        {/*
          TODO: LIVEKIT INTEGRATION - RoomAudioRenderer
          
          Integration Point: Connect LiveKit RoomAudioRenderer here
          
          Implementation Notes:
          - This is where the LiveKit RoomAudioRenderer component should be mounted
          - RoomAudioRenderer handles audio output from the LiveKit room
          - It should be rendered as a hidden/background audio element
          
          Example Future Implementation:
          
          import { RoomAudioRenderer } from '@livekit/components-react';
          import { useSurveyStore } from '@/hooks/useSurveyStore';
          
          // Inside VoiceSession component, add:
          <div className="hidden">
            <RoomAudioRenderer />
          </div>
          
          Prerequisites:
          1. LiveKit Room connection must be established via LiveKitRoom provider
          2. Room should be configured with audio: true in connectOptions
          3. The agent's audio track will be automatically subscribed
          
          Related:
          - RoomAudioRenderer docs: https://docs.livekit.io/reference/components/react/components/RoomAudioRenderer/
          - Connects to useSurveyStore for session tracking
        */}

        {/* Recording Indicator with Pulse */}
        <motion.div
          animate={isRecording ? { scale: [1, 1.1, 1] } : {}}
          transition={{ duration: 1, repeat: Infinity }}
          className="relative"
        >
          <div className={`w-20 h-20 rounded-full flex items-center justify-center ${
            isRecording ? "bg-[#FF6B6B]" : "bg-[#4ADE80]"
          } border-4 border-black shadow-[4px_4px_0px_0px_rgba(0,0,0,1)]`}>
            <Mic className="w-8 h-8 text-white" />
          </div>
          {isRecording && (
            <motion.div
              className="absolute inset-0 rounded-full border-4 border-[#FF6B6B]"
              animate={{ scale: [1, 1.5], opacity: [1, 0] }}
              transition={{ duration: 1, repeat: Infinity }}
            />
          )}
        </motion.div>
        
        {/* Procedural Audio Visualizer - 3 bars */}
        <AudioVisualizer />
        
        {/* Status Text */}
        <p className="font-['Nunito'] text-[#2D3748] text-center">
          {isRecording ? "Listening..." : "Tap to speak"}
        </p>
        
        {/* Recording Toggle Button */}
        <button
          onClick={() => setIsRecording(!isRecording)}
          className={`px-6 py-2 rounded-full font-['Fredoka'] font-bold text-white border-4 border-black shadow-[4px_4px_0px_0px_rgba(0,0,0,1)] active:shadow-none active:translate-x-[4px] active:translate-y-[4px] transition-all ${
            isRecording ? "bg-[#FF6B6B]" : "bg-[#4ADE80]"
          }`}
        >
          {isRecording ? "Stop Recording" : "Start Recording"}
        </button>
      </div>
    );
  };

  return (
    <div className="fixed bottom-20 right-4 z-50 md:bottom-8 md:right-8">
      {/* Stuck Toast - Shows after 15 seconds */}
      <AnimatePresence>
        {showStuckToast && (
          <motion.div
            initial={{ opacity: 0, y: 20, scale: 0.8 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10, scale: 0.9 }}
            className="absolute bottom-24 right-0 w-64 bg-[#FFD93D] border-4 border-black rounded-2xl p-4 shadow-[6px_6px_0px_0px_rgba(0,0,0,1)] cursor-pointer"
            onClick={handleStuckToastClick}
            whileHover={{ scale: 1.05 }}
            whileTap={{ scale: 0.95 }}
          >
            <div className="flex items-center gap-2">
              <span className="text-2xl">🤖</span>
              <div className="flex-1">
                <p className="font-['Fredoka'] font-bold text-black text-sm">
                  Need a hint? Click me!
                </p>
                <p className="font-['Nunito'] text-black/70 text-xs">
                  I know a cool fact about this!
                </p>
              </div>
            </div>
            {/* Triangle pointing to mascot */}
            <div className="absolute -bottom-3 right-6 w-6 h-6 bg-[#FFD93D] border-r-4 border-b-4 border-black transform rotate-45" />
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0, scale: 0.8, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.8, y: 20 }}
            transition={{ type: "spring", stiffness: 300, damping: 25 }}
            className="absolute bottom-20 right-0 md:bottom-24 md:right-0 w-[90vw] md:w-80"
          >
            {/* Comic Book Speech Bubble */}
            <div className="relative bg-white rounded-2xl border-4 border-[#5B8DEF] shadow-[8px_8px_0px_0px_rgba(91,141,239,0.3)] overflow-hidden">
              {/* Header */}
              <div className="bg-gradient-to-r from-[#5B8DEF] to-[#FF8C42] p-4 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <motion.div
                    animate={{ rotate: [0, -10, 10, 0] }}
                    transition={{ duration: 0.5, repeat: Infinity, repeatDelay: 2 }}
                  >
                    <Sparkles className="w-5 h-5 text-white" />
                  </motion.div>
                  <h3 className="font-['Fredoka'] font-bold text-lg text-white">
                    Lab Partner Bot
                  </h3>
                </div>
                <button
                  onClick={() => setIsOpen(false)}
                  className="p-1.5 rounded-full bg-white/20 hover:bg-white/30 transition-all active:scale-95"
                >
                  <X className="w-5 h-5 text-white" />
                </button>
              </div>

              {/* Mode Toggle Tabs */}
              <div className="flex border-b-2 border-[#E3EBE3]">
                <button
                  onClick={() => setIsVoiceMode(false)}
                  className={`flex-1 flex items-center justify-center gap-2 py-3 font-['Nunito'] font-bold text-sm transition-all ${
                    !isVoiceMode
                      ? "bg-[#5B8DEF] text-white"
                      : "bg-[#F5F5F0] text-[#718096] hover:bg-[#E3EBE3]"
                  }`}
                >
                  <MessageSquare className="w-4 h-4" />
                  Text Chat
                </button>
                <button
                  onClick={toggleVoiceMode}
                  className={`flex-1 flex items-center justify-center gap-2 py-3 font-['Nunito'] font-bold text-sm transition-all ${
                    isVoiceMode
                      ? "bg-[#FF8C42] text-white"
                      : "bg-[#F5F5F0] text-[#718096] hover:bg-[#E3EBE3]"
                  }`}
                >
                  <Mic className="w-4 h-4" />
                  Talk to Me
                </button>
              </div>

              {/* Content Area */}
              <div className="h-64 overflow-y-auto p-4 bg-[#FFFDF8]">
                {isVoiceMode ? (
                    /* Voice Mode UI - VoiceSession Component */
                    <VoiceSession />
                  ) : (
                  /* Text Chat Messages */
                  <div className="space-y-3">
                    {messages.map((message) => (
                      <motion.div
                        key={message.id}
                        initial={{ opacity: 0, x: message.sender === "user" ? 20 : -20 }}
                        animate={{ opacity: 1, x: 0 }}
                        className={`flex ${
                          message.sender === "user" ? "justify-end" : "justify-start"
                        }`}
                      >
                        <div
                          className={`max-w-[80%] p-3 rounded-2xl text-sm font-['Nunito'] leading-relaxed ${
                            message.sender === "user"
                              ? "bg-[#5B8DEF] text-white rounded-br-none shadow-[3px_3px_0px_0px_rgba(91,141,239,0.3)]"
                              : "bg-[#F5F5F0] text-[#2D3748] rounded-bl-none border-2 border-[#E3EBE3] shadow-[3px_3px_0px_0px_rgba(227,235,227,0.5)]"
                          }`}
                        >
                          {message.text}
                        </div>
                      </motion.div>
                    ))}
                    <div ref={messagesEndRef} />
                  </div>
                )}
              </div>

              {/* Input Area - Only show in text mode */}
              {!isVoiceMode && (
                <div className="p-3 bg-white border-t-2 border-[#E3EBE3]">
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={inputText}
                      onChange={(e) => setInputText(e.target.value)}
                      onKeyPress={handleKeyPress}
                      placeholder="Ask a question..."
                      className="flex-1 px-4 py-2.5 bg-[#F5F5F0] border-2 border-[#E3EBE3] rounded-full text-sm font-['Nunito'] text-[#2D3748] placeholder:text-[#718096] focus:outline-none focus:border-[#5B8DEF] transition-all"
                    />
                    <motion.button
                      whileHover={{ scale: 1.05 }}
                      whileTap={{ scale: 0.95 }}
                      onClick={handleSend}
                      disabled={!inputText.trim()}
                      className="p-2.5 bg-[#FF8C42] text-white rounded-full shadow-[3px_3px_0px_0px_rgba(255,140,66,0.3)] disabled:opacity-50 disabled:cursor-not-allowed active:shadow-none active:translate-x-[3px] active:translate-y-[3px] transition-all"
                    >
                      <Send className="w-5 h-5" />
                    </motion.button>
                  </div>
                </div>
              )}

              {/* Speech Bubble Tail */}
              <div className="absolute -bottom-3 right-6 w-6 h-6 bg-white border-r-4 border-b-4 border-[#5B8DEF] transform rotate-45" />
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Mascot Button */}
      <motion.button
        onClick={() => setIsOpen(!isOpen)}
        animate={
          shouldWiggle
            ? {
                rotate: [0, -15, 15, -10, 10, -5, 5, 0],
                scale: [1, 1.1, 1, 1.05, 1],
              }
            : isOpen
            ? { rotate: 0, scale: 1 }
            : {
                rotate: [0, 0, 5, 0],
                scale: 1,
              }
        }
        transition={
          shouldWiggle
            ? { duration: 0.8 }
            : {
                rotate: {
                  repeat: Infinity,
                  repeatDelay: 3,
                  duration: 0.3,
                  times: [0, 0.8, 0.9, 1],
                },
              }
        }
        whileHover={{ scale: 1.1 }}
        whileTap={{ scale: 0.9 }}
        className={`relative w-16 h-16 rounded-full shadow-[0_8px_0px_0px_rgba(0,0,0,0.2)] active:shadow-[0_4px_0px_0px_rgba(0,0,0,0.2)] active:translate-y-[4px] transition-all flex items-center justify-center ${
          isOpen
            ? "bg-[#FF8C42] shadow-[0_8px_0px_0px_rgba(255,140,66,0.4)] active:shadow-[0_4px_0px_0px_rgba(255,140,66,0.4)]"
            : "bg-gradient-to-br from-[#5B8DEF] to-[#7BA3F5]"
        }`}
      >
        {/* Inner circle with icon */}
        <div className="w-12 h-12 rounded-full bg-white/20 flex items-center justify-center backdrop-blur-sm">
          {isOpen ? (
            <X className="w-7 h-7 text-white" />
          ) : (
            <Bot className="w-7 h-7 text-white" />
          )}
        </div>

        {/* Notification dot */}
        {!isOpen && (
          <motion.div
            initial={{ scale: 0 }}
            animate={{ scale: 1 }}
            transition={{ delay: 1, type: "spring" }}
            className="absolute -top-1 -right-1 w-5 h-5 bg-[#FF6B6B] rounded-full border-2 border-white flex items-center justify-center"
          >
            <span className="text-xs text-white font-bold">!</span>
          </motion.div>
        )}

        {/* Ripple effect ring */}
        {!isOpen && (
          <motion.div
            animate={{
              scale: [1, 1.5, 1.5],
              opacity: [0.5, 0, 0],
            }}
            transition={{
              duration: 2,
              repeat: Infinity,
              repeatDelay: 1,
            }}
            className="absolute inset-0 rounded-full border-4 border-[#5B8DEF]/30"
          />
        )}
      </motion.button>
    </div>
  );
}
