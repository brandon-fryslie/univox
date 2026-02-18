"use client";

import { useState, useEffect, useRef } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Bot, X, Send, Sparkles } from "lucide-react";

interface Message {
  id: string;
  text: string;
  sender: "user" | "bot";
  timestamp: Date;
}

const initialMessages: Message[] = [
  {
    id: "1",
    text: "👋 Hi there! I'm your Lab Partner Bot! Ready to explore science together? 🔬",
    sender: "bot",
    timestamp: new Date(),
  },
];

export default function LabPartner() {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>(initialMessages);
  const [inputText, setInputText] = useState("");
  const [shouldWiggle, setShouldWiggle] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Wiggle animation every 10 seconds when closed
  useEffect(() => {
    if (isOpen) return;

    const interval = setInterval(() => {
      setShouldWiggle(true);
      setTimeout(() => setShouldWiggle(false), 1000);
    }, 10000);

    return () => clearInterval(interval);
  }, [isOpen]);

  // Scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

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

  return (
    <div className="fixed bottom-20 right-4 z-50 md:bottom-8 md:right-8">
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

              {/* Messages Area */}
              <div className="h-64 overflow-y-auto p-4 space-y-3 bg-[#FFFDF8]">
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

              {/* Input Area */}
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
