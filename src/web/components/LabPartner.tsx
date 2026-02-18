"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Bot, X, Send, Sparkles, Mic, MessageSquare } from "lucide-react";

// LiveKit imports for audio chat and barge-in functionality
import {
  RoomAudioRenderer,
  useLocalParticipant,
  useRoomContext,
  useParticipants,
} from "@livekit/components-react";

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

// =============================================================================
// Configuration
// =============================================================================

// Words that TRIGGER the microphone to open
const WAKE_WORDS = [
  "start", "hi dude", "hey dude", "hello dude", "wake up",
  "hi genie", "genie", "hey genie", "hello genie"
] as const;

// Words that trigger barge-in (interruption)
const INTERRUPT_WORDS = ["stop", "wait", "hold on", "quiet", "shut up"];

// How long (in ms) to keep the mic open after speech detected
const MIC_OPEN_DURATION = 10000;

// =============================================================================
// Audio Visualizer Component (Module Scope)
// =============================================================================

const AudioVisualizer = () => (
  <div className="flex items-center justify-center gap-1 h-16">
    {[...Array(3)].map((_, i) => (
      <motion.div
        key={i}
        className="w-3 bg-[#FF8C42] rounded-full"
        animate={{
          height: [16, 48, 24, 56, 32, 40],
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

// =============================================================================
// LiveKit Voice Controls Component (Module Scope)
// =============================================================================

interface LiveKitVoiceControlsProps {
  onStatusChange?: (status: string) => void;
}

const LiveKitVoiceControls = ({ onStatusChange }: LiveKitVoiceControlsProps) => {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const room = useRoomContext();
  const participants = useParticipants();

  // State
  const [isSystemArmed, setIsSystemArmed] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Initializing...");
  const [isChrome, setIsChrome] = useState(false);
  const [progress, setProgress] = useState(0);

  // Refs
  const recognitionRef = useRef<any>(null);
  const micTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const progressIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Browser Detection
  useEffect(() => {
    const isChromium = typeof window !== "undefined" && !!(window as any).chrome;
    setIsChrome(isChromium);
    if (isChromium) {
      setIsSystemArmed(true);
      setStatusMessage("System Ready");
    } else {
      setIsSystemArmed(false);
      setStatusMessage("Push Mic to Talk");
    }
  }, []);

  // Notify parent of status changes
  useEffect(() => {
    onStatusChange?.(statusMessage);
  }, [statusMessage, onStatusChange]);

  // Barge-In Trigger - sends interruption signal via LiveKit data channel
  const triggerBargeIn = useCallback(async () => {
    if (!localParticipant || !room) return;
    console.log("[BargeIn] 🛑 Sending Interruption Signal");

    try {
      const payload = JSON.stringify({
        type: "barge_in",
        message: "Browser detected STOP",
        timestamp: Date.now()
      });
      const encoder = new TextEncoder();
      await room.localParticipant.publishData(encoder.encode(payload), { reliable: true });

      setStatusMessage("🛑 INTERRUPTED");

      // Flash status for 1.5s then return to normal
      setTimeout(() => {
        setStatusMessage(isChrome ? "💤 Standby..." : "Mic Closed");
      }, 1500);
    } catch (e) {
      console.error("Failed to send barge-in:", e);
    }
  }, [localParticipant, room, isChrome]);

  // Audio Gate Control - enable/disable microphone
  const setGateState = useCallback(async (isOpen: boolean) => {
    if (!localParticipant) return;
    if (localParticipant.isMicrophoneEnabled === isOpen && !isOpen) return;

    try {
      await localParticipant.setMicrophoneEnabled(isOpen);
      if (isOpen) {
        setProgress(100);
        if (progressIntervalRef.current) clearInterval(progressIntervalRef.current);
        const step = 100 / (MIC_OPEN_DURATION / 100);
        progressIntervalRef.current = setInterval(() => {
          setProgress((prev) => Math.max(0, prev - step));
        }, 100);
      } else {
        setProgress(0);
        if (progressIntervalRef.current) clearInterval(progressIntervalRef.current);
      }
    } catch (e) {
      console.error(e);
    }
  }, [localParticipant]);

  // Reset auto-close timer when speech detected
  const resetAutoCloseTimer = useCallback(() => {
    if (micTimeoutRef.current) clearTimeout(micTimeoutRef.current);
    setProgress(100);
    micTimeoutRef.current = setTimeout(() => {
      setGateState(false);
      setStatusMessage(isChrome ? "💤 Standby..." : "Mic Closed");
    }, MIC_OPEN_DURATION);
  }, [setGateState, isChrome]);

  // Toggle microphone manually
  const toggleMic = () => {
    if (isMicrophoneEnabled) {
      setGateState(false);
      setStatusMessage("Mic Closed");
    } else {
      setGateState(true);
      resetAutoCloseTimer();
      setStatusMessage("listening...");
    }
  };

  // Speech Recognition with Wake Words and Barge-In
  useEffect(() => {
    if (!isChrome || !isSystemArmed) {
      if (recognitionRef.current) recognitionRef.current.abort();
      return;
    }

    const SpeechRecognitionAPI =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognitionAPI) return;

    const recognition = new SpeechRecognitionAPI();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    recognition.onresult = (event: any) => {
      const results = event.results;
      const transcript = results[results.length - 1][0].transcript.toLowerCase().trim();

      // LOGIC 1: ALWAYS Check for INTERRUPTION ("stop", "wait", etc.)
      // This runs whether the mic is OPEN or CLOSED.
      const interruptWord = INTERRUPT_WORDS.find((w) => transcript.includes(w));
      if (interruptWord) {
        console.log(`[Browser] Detected interrupt: ${interruptWord}`);
        triggerBargeIn();
        return;
      }

      // LOGIC 2: Check for WAKE UP or KEEP ALIVE
      if (localParticipant?.isMicrophoneEnabled) {
        // Mic is open - reset auto-close timer (keep alive)
        resetAutoCloseTimer();
      } else {
        // Mic is closed - check for wake words
        const wakeWord = WAKE_WORDS.find((w) => transcript.includes(w));
        if (wakeWord) {
          console.log(`[Browser] Detected wake word: ${wakeWord}`);
          setStatusMessage(`🎯 Detected "${wakeWord}"`);
          setGateState(true);
          resetAutoCloseTimer();
        }
      }
    };

    recognition.onend = () => {
      if (isChrome && isSystemArmed) {
        try {
          recognition.start();
        } catch (e) {}
      }
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch (e) {}

    return () => {
      recognition.abort();
      if (micTimeoutRef.current) clearTimeout(micTimeoutRef.current);
      if (progressIntervalRef.current) clearInterval(progressIntervalRef.current);
    };
  }, [
    isChrome,
    isSystemArmed,
    setGateState,
    localParticipant,
    resetAutoCloseTimer,
    triggerBargeIn,
  ]);

  // Get agent participant for speaking indicator
  const agentParticipant = participants.find((p) =>
    p.identity.includes("agent") || p.identity.includes("bot")
  );

  return (
    <div className="flex flex-col items-center gap-4 w-full pb-4">
      {/* Connection Status */}
      <div className="flex flex-col items-center h-6">
        <span
          className={`text-xs font-mono transition-colors duration-300 ${
            isMicrophoneEnabled ? "text-green-400 font-bold" : "text-zinc-500"
          }`}
        >
          {statusMessage}
        </span>
      </div>

      {/* Speaking Indicator */}
      {agentParticipant?.isSpeaking && (
        <div className="text-xs text-blue-500 font-bold animate-pulse">
          🤖 Agent is speaking...
        </div>
      )}

      {/* Controls */}
      <div className="flex items-center gap-4">
        {/* Auto-Arm Toggle (Chrome only) */}
        {isChrome ? (
          <button
            onClick={() => {
              setIsSystemArmed((prev) => !prev);
              if (isSystemArmed) {
                setStatusMessage("System Off");
                if (recognitionRef.current) recognitionRef.current.abort();
              } else {
                setStatusMessage("System Ready");
              }
            }}
            className={`w-14 h-14 rounded-full flex flex-col items-center justify-center transition-all border-2 ${
              isSystemArmed
                ? "bg-zinc-800 border-green-500 text-green-400 shadow-[0_0_10px_rgba(34,197,94,0.3)]"
                : "bg-zinc-200 border-zinc-400 text-zinc-600"
            }`}
          >
            <span className="text-lg">{isSystemArmed ? "👂" : "💤"}</span>
            <span className="text-[8px] font-bold mt-0.5">{isSystemArmed ? "AUTO" : "OFF"}</span>
          </button>
        ) : (
          <div
            className="w-14 h-14 rounded-full flex items-center justify-center bg-zinc-200 border-2 border-zinc-300 text-zinc-400 cursor-not-allowed"
            title="Chrome required"
          >
            <span className="text-lg">🚫</span>
          </div>
        )}

        {/* Main Mic Toggle Button */}
        <motion.button
          onClick={toggleMic}
          whileTap={{ scale: 0.95 }}
          className={`w-20 h-20 rounded-full flex items-center justify-center transition-all shadow-lg border-4 ${
            isMicrophoneEnabled
              ? "bg-green-500 border-green-400 text-white scale-95 animate-pulse"
              : "bg-blue-600 border-blue-500 hover:bg-blue-500 text-white"
          }`}
        >
          <span className="text-3xl">{isMicrophoneEnabled ? "⏹️" : "🎤"}</span>
        </motion.button>

        {/* Force Interrupt Button */}
        <button
          onClick={triggerBargeIn}
          className="w-14 h-14 rounded-full flex flex-col items-center justify-center bg-red-600 hover:bg-red-500 text-white transition-all border-2 border-red-400 shadow-lg"
          title="Force Interrupt"
        >
          <span className="text-lg">🛑</span>
          <span className="text-[8px] font-bold mt-0.5">STOP</span>
        </button>
      </div>

      {/* Manual Interrupt Text Button */}
      <button
        onClick={triggerBargeIn}
        className="text-[10px] text-zinc-500 hover:text-red-500 transition-colors border-b border-transparent hover:border-red-500"
      >
        ( Force Interrupt )
      </button>

      {/* Timer Progress Bar */}
      <div className="w-full max-w-[200px] flex flex-col gap-1 mt-2">
        <div className="h-1.5 w-full bg-zinc-800 rounded-full overflow-hidden relative border border-zinc-700/50">
          <div
            className={`h-full transition-all duration-100 ease-linear ${
              progress > 30 ? "bg-green-500" : "bg-red-500"
            }`}
            style={{ width: `${progress}%` }}
          />
        </div>
        <div className="text-[9px] text-zinc-600 text-right h-3">
          {isMicrophoneEnabled
            ? `${Math.ceil((progress / 100) * (MIC_OPEN_DURATION / 1000))}s remaining`
            : ""}
        </div>
      </div>

      {/* Wake Words Hint */}
      <div className="text-[9px] text-zinc-500 text-center max-w-[200px]">
        Say "<span className="text-green-500 font-bold">hey genie</span>" or "<span className="text-green-500 font-bold">start</span>" to wake •
        Say "<span className="text-red-500 font-bold">stop</span>" to interrupt
      </div>
    </div>
  );
};

// =============================================================================
// Voice Session Component (Module Scope)
// =============================================================================

interface VoiceSessionProps {
  onStatusChange?: (status: string) => void;
}

const VoiceSession = ({ onStatusChange }: VoiceSessionProps) => {
  return (
    <div className="h-full flex flex-col">
      {/* LiveKit Audio Renderer - handles audio output */}
      <RoomAudioRenderer />

      {/* LiveKit-Integrated Voice Controls */}
      <LiveKitVoiceControls onStatusChange={onStatusChange} />

      {/* Legacy Audio Visualizer (visual only) */}
      <div className="flex-1 flex items-center justify-center">
        <AudioVisualizer />
      </div>

      {/* Recording indicator */}
      <div className="text-center pb-4">
        <span className="text-xs text-[#6A8D73] font-medium animate-pulse">
          🎤 Voice chat active - Speak to talk with the AI!
        </span>
      </div>
    </div>
  );
};

// =============================================================================
// Main LabPartner Component
// =============================================================================

export default function LabPartner({
  currentQuestionId,
  currentQuestionText,
  hint,
  onVoiceModeChange,
}: LabPartnerProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>(initialMessages);
  const [inputText, setInputText] = useState("");
  const [shouldWiggle, setShouldWiggle] = useState(false);
  const [showStuckToast, setShowStuckToast] = useState(false);
  const [isVoiceMode, setIsVoiceMode] = useState(false);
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
    if (stuckTimerRef.current) {
      clearTimeout(stuckTimerRef.current);
      stuckTimerRef.current = null;
    }

    setShowStuckToast(false);

    if (currentQuestionId && !isOpen) {
      stuckTimerRef.current = setTimeout(() => {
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

    const hintMessage = hint || getHintForQuestion(currentQuestionText);
    const botMessage: Message = {
      id: Date.now().toString(),
      text: hintMessage,
      sender: "bot",
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, botMessage]);
  }, [currentQuestionText, hint]);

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
    <>
      {/* Stuck Toast Notification */}
      <AnimatePresence>
        {showStuckToast && (
          <motion.div
            initial={{ opacity: 0, y: 50, scale: 0.9 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 20, scale: 0.9 }}
            onClick={handleStuckToastClick}
            className="fixed bottom-32 right-6 z-50 cursor-pointer"
          >
            <div className="bg-gradient-to-r from-[#FF6B6B] to-[#FF8C42] text-white px-5 py-4 rounded-2xl shadow-[4px_4px_0px_0px_rgba(0,0,0,0.2)] border-2 border-white/30 max-w-[280px]">
              <div className="flex items-start gap-3">
                <span className="text-2xl animate-bounce">💡</span>
                <div>
                  <p className="font-bold text-sm mb-1">Need some help?</p>
                  <p className="text-xs opacity-90 leading-relaxed">
                    Tap here for a hint! I'm here to help you explore science together! 🔬
                  </p>
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Main Chat Bubble */}
      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0, scale: 0.8, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.8, y: 20 }}
            transition={{ type: "spring", stiffness: 300, damping: 25 }}
            className="fixed bottom-24 right-4 z-40 w-[360px] sm:w-[420px]"
          >
            {/* Comic Book Speech Bubble */}
            <div className="bg-white rounded-3xl shadow-[6px_6px_0px_0px_#6A8D73] border-4 border-[#6A8D73] overflow-hidden">
              {/* Header */}
              <div className="bg-gradient-to-r from-[#6A8D73] to-[#8FB996] p-4 flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-full bg-white/20 flex items-center justify-center">
                    <Bot className="w-6 h-6 text-white" />
                  </div>
                  <div>
                    <h3 className="font-bold text-white text-lg">Lab Partner</h3>
                    <p className="text-white/80 text-xs">Your Science Buddy! 🔬</p>
                  </div>
                </div>
                <button
                  onClick={() => setIsOpen(false)}
                  className="w-8 h-8 rounded-full bg-white/20 hover:bg-white/30 flex items-center justify-center transition-colors"
                >
                  <X className="w-5 h-5 text-white" />
                </button>
              </div>

              {/* Voice/Chat Mode Toggle */}
              <div className="flex border-b-2 border-[#E3EBE3]">
                <button
                  onClick={() => setIsVoiceMode(false)}
                  className={`flex-1 py-3 flex items-center justify-center gap-2 font-bold text-sm transition-colors ${
                    !isVoiceMode
                      ? "bg-[#F5F5F0] text-[#6A8D73]"
                      : "bg-white text-[#8A8A8A] hover:bg-[#F9F9F5]"
                  }`}
                >
                  <MessageSquare className="w-4 h-4" />
                  Text Chat
                </button>
                <button
                  onClick={() => setIsVoiceMode(true)}
                  className={`flex-1 py-3 flex items-center justify-center gap-2 font-bold text-sm transition-colors ${
                    isVoiceMode
                      ? "bg-[#F5F5F0] text-[#6A8D73]"
                      : "bg-white text-[#8A8A8A] hover:bg-[#F9F9F5]"
                  }`}
                >
                  <Mic className="w-4 h-4" />
                  Voice Chat
                </button>
              </div>

              {/* Content Area */}
              <div className="h-[320px] bg-[#F5F5F0]">
                {isVoiceMode ? (
                  <VoiceSession />
                ) : (
                  <>
                    {/* Messages */}
                    <div className="h-[240px] overflow-y-auto p-4 space-y-3">
                      {messages.map((message) => (
                        <motion.div
                          key={message.id}
                          initial={{ opacity: 0, y: 10 }}
                          animate={{ opacity: 1, y: 0 }}
                          className={`flex ${
                            message.sender === "user" ? "justify-end" : "justify-start"
                          }`}
                        >
                          <div
                            className={`max-w-[80%] px-4 py-3 rounded-2xl ${
                              message.sender === "user"
                                ? "bg-[#6A8D73] text-white rounded-br-md"
                                : "bg-white text-[#5A5A5A] border-2 border-[#E3EBE3] rounded-bl-md"
                            }`}
                          >
                            <p className="text-sm leading-relaxed">{message.text}</p>
                          </div>
                        </motion.div>
                      ))}
                      <div ref={messagesEndRef} />
                    </div>

                    {/* Input Area */}
                    <div className="p-4 bg-white border-t-2 border-[#E3EBE3]">
                      <div className="flex gap-2">
                        <input
                          type="text"
                          value={inputText}
                          onChange={(e) => setInputText(e.target.value)}
                          onKeyPress={handleKeyPress}
                          placeholder="Ask me anything about science!"
                          className="flex-1 px-4 py-3 rounded-2xl border-2 border-[#E3EBE3] focus:border-[#6A8D73] focus:outline-none text-[#5A5A5A] placeholder:text-[#8A8A8A] text-sm"
                        />
                        <motion.button
                          whileTap={{ scale: 0.95 }}
                          onClick={handleSend}
                          disabled={!inputText.trim()}
                          className="w-12 h-12 rounded-2xl bg-[#FF8C42] hover:bg-[#FF7B32] disabled:bg-[#E3EBE3] disabled:cursor-not-allowed flex items-center justify-center transition-colors shadow-[3px_3px_0px_0px_#CC7035] active:shadow-[1px_1px_0px_0px_#CC7035] active:translate-x-[2px] active:translate-y-[2px]"
                        >
                          <Send className="w-5 h-5 text-white" />
                        </motion.button>
                      </div>
                    </div>
                  </>
                )}
              </div>
            </div>

            {/* Speech Bubble Tail */}
            <div className="absolute -bottom-3 right-8 w-6 h-6 bg-white border-r-4 border-b-4 border-[#6A8D73] transform rotate-45" />
          </motion.div>
        )}
      </AnimatePresence>

      {/* Floating Mascot Button */}
      <motion.button
        onClick={() => setIsOpen(!isOpen)}
        whileHover={{ scale: 1.05 }}
        whileTap={{ scale: 0.95 }}
        animate={shouldWiggle ? {
          rotate: [0, -10, 10, -10, 10, 0],
          scale: [1, 1.1, 1, 1.1, 1],
        } : {}}
        transition={shouldWiggle ? {
          duration: 0.5,
          ease: "easeInOut",
        } : {}}
        className={`fixed bottom-6 right-6 z-50 w-16 h-16 rounded-full bg-gradient-to-br from-[#6A8D73] to-[#8FB996] shadow-[4px_4px_0px_0px_rgba(106,141,115,0.3)] border-3 border-white flex items-center justify-center transition-all hover:shadow-[6px_6px_0px_0px_rgba(106,141,115,0.4)] ${
          isOpen ? "rotate-0" : ""
        }`}
      >
        <div className="relative">
          {/* Robot Icon */}
          <Bot className="w-8 h-8 text-white" />

          {/* Sparkle Animation when not open */}
          {!isOpen && (
            <motion.div
              initial={{ opacity: 0, scale: 0 }}
              animate={{ opacity: [0, 1, 0], scale: [0.5, 1.2, 0.5] }}
              transition={{ duration: 2, repeat: Infinity, delay: 1 }}
              className="absolute -top-1 -right-1"
            >
              <Sparkles className="w-4 h-4 text-[#FFD93D]" />
            </motion.div>
          )}

          {/* Notification Dot */}
          {!isOpen && messages.length > 1 && (
            <motion.div
              initial={{ scale: 0 }}
              animate={{ scale: 1 }}
              className="absolute -top-1 -right-1 w-4 h-4 bg-[#FF6B6B] rounded-full border-2 border-white"
            />
          )}
        </div>
      </motion.button>
    </>
  );
}
