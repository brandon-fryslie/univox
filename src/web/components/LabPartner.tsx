"use client";

import React, {
  useState,
  useEffect,
  useRef,
  useCallback,
} from "react";
import { motion, AnimatePresence, useAnimation } from "framer-motion";
import { Mic, MicOff, Camera, CameraOff, Send, X } from "lucide-react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useLocalParticipant,
  useRoomContext,
  useParticipants,
} from "@livekit/components-react";
import { Room } from "livekit-client";
import {
  LIVEKIT_CONFIG,
  generateUserIdentity,
  fetchLiveKitToken,
} from "@/lib/livekit";

// =============================================================================
// Types & Constants
// =============================================================================

type InteractionState = "text" | "audio" | "video";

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
}

const MIC_OPEN_DURATION = 10000; // 10 seconds

const WAKE_WORDS = [
  "start",
  "hi dude",
  "hey dude",
  "hello dude",
  "wake up",
  "hi genie",
  "genie",
  "hey genie",
  "hello genie",
];

const INTERRUPT_WORDS = ["stop", "wait", "hold on", "quiet", "shut up"];

const initialMessages: Message[] = [
  {
    id: "1",
    text: "Hey there! 👋 I'm your AI companion. Ask me anything or click the mic to talk!",
    sender: "bot",
    timestamp: new Date(),
  },
];

// =============================================================================
// Robot Mascot SVG
// =============================================================================

const RobotFace = ({ isListening, isSpeaking }: { isListening?: boolean; isSpeaking?: boolean }) => (
  <svg viewBox="0 0 80 80" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-full h-full">
    {/* Head */}
    <rect x="10" y="18" width="60" height="44" rx="12" fill="#4F46E5" />
    {/* Antenna */}
    <rect x="37" y="6" width="6" height="14" rx="3" fill="#818CF8" />
    <circle cx="40" cy="5" r="5" fill={isListening ? "#84CC16" : "#F97316"} />
    {/* Eyes */}
    <rect x="20" y="28" width="14" height="10" rx="4" fill={isSpeaking ? "#FCD34D" : "#E0E7FF"} />
    <rect x="46" y="28" width="14" height="10" rx="4" fill={isSpeaking ? "#FCD34D" : "#E0E7FF"} />
    {/* Eye pupils */}
    <circle cx="27" cy="33" r="3" fill="#312E81" />
    <circle cx="53" cy="33" r="3" fill="#312E81" />
    {/* Mouth */}
    {isSpeaking ? (
      <rect x="24" y="46" width="32" height="8" rx="4" fill="#FCD34D" />
    ) : (
      <path d="M24 50 Q40 58 56 50" stroke="#E0E7FF" strokeWidth="3" strokeLinecap="round" fill="none" />
    )}
    {/* Ears */}
    <rect x="4" y="28" width="8" height="16" rx="4" fill="#4338CA" />
    <rect x="68" y="28" width="8" height="16" rx="4" fill="#4338CA" />
    {/* Body hint */}
    <rect x="22" y="60" width="36" height="6" rx="3" fill="#4338CA" />
  </svg>
);

// =============================================================================
// Audio Visualizer (5 dancing bars)
// =============================================================================

const AudioVisualizer = ({ active }: { active: boolean }) => {
  const colors = ["#4F46E5", "#F97316", "#84CC16", "#4F46E5", "#F97316"];
  return (
    <div className="flex items-center justify-center gap-1.5 h-16">
      {colors.map((color, i) => (
        <motion.div
          key={i}
          className="w-2.5 rounded-full"
          style={{ backgroundColor: color }}
          animate={
            active
              ? { height: [12, 40, 20, 52, 28, 36, 16] }
              : { height: 8 }
          }
          transition={
            active
              ? {
                  duration: 0.6,
                  repeat: Infinity,
                  delay: i * 0.12,
                  ease: "easeInOut",
                }
              : { duration: 0.3 }
          }
        />
      ))}
    </div>
  );
};

// =============================================================================
// LiveKit Voice Controls (inside LiveKitRoom context)
// =============================================================================

interface LiveKitVoiceControlsProps {
  onStatusChange?: (status: string) => void;
  onSpeakingChange?: (isSpeaking: boolean) => void;
  onAgentSpeakingChange?: (isSpeaking: boolean) => void;
}

const LiveKitVoiceControls = ({
  onStatusChange,
  onSpeakingChange,
  onAgentSpeakingChange,
}: LiveKitVoiceControlsProps) => {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const room = useRoomContext();
  const participants = useParticipants();

  const [isSystemArmed, setIsSystemArmed] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Initializing...");
  const [isChrome, setIsChrome] = useState(false);
  const [progress, setProgress] = useState(0);

  const recognitionRef = useRef<any>(null);
  const micTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const progressIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Browser detection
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

  useEffect(() => {
    onStatusChange?.(statusMessage);
  }, [statusMessage, onStatusChange]);

  // Track local speaking state
  useEffect(() => {
    onSpeakingChange?.(isMicrophoneEnabled);
  }, [isMicrophoneEnabled, onSpeakingChange]);

  // Track agent speaking
  const agentParticipant = participants.find(
    (p) => p.identity.includes("agent") || p.identity.includes("bot")
  );
  useEffect(() => {
    onAgentSpeakingChange?.(agentParticipant?.isSpeaking ?? false);
  }, [agentParticipant?.isSpeaking, onAgentSpeakingChange]);

  // Barge-in
  const triggerBargeIn = useCallback(async () => {
    if (!localParticipant || !room) return;
    try {
      const payload = JSON.stringify({
        type: "barge_in",
        message: "Browser detected STOP",
        timestamp: Date.now(),
      });
      const encoder = new TextEncoder();
      await room.localParticipant.publishData(encoder.encode(payload), {
        reliable: true,
      });
      setStatusMessage("🛑 INTERRUPTED");
      setTimeout(() => {
        setStatusMessage(isChrome ? "💤 Standby..." : "Mic Closed");
      }, 1500);
    } catch (e) {
      console.error("Failed to send barge-in:", e);
    }
  }, [localParticipant, room, isChrome]);

  // Gate control
  const setGateState = useCallback(
    async (isOpen: boolean) => {
      if (!localParticipant) return;
      if (localParticipant.isMicrophoneEnabled === isOpen && !isOpen) return;
      try {
        await localParticipant.setMicrophoneEnabled(isOpen);
        if (isOpen) {
          setProgress(100);
          if (progressIntervalRef.current)
            clearInterval(progressIntervalRef.current);
          const step = 100 / (MIC_OPEN_DURATION / 100);
          progressIntervalRef.current = setInterval(() => {
            setProgress((prev) => Math.max(0, prev - step));
          }, 100);
        } else {
          setProgress(0);
          if (progressIntervalRef.current)
            clearInterval(progressIntervalRef.current);
        }
      } catch (e) {
        console.error(e);
      }
    },
    [localParticipant]
  );

  const resetAutoCloseTimer = useCallback(() => {
    if (micTimeoutRef.current) clearTimeout(micTimeoutRef.current);
    setProgress(100);
    micTimeoutRef.current = setTimeout(() => {
      setGateState(false);
      setStatusMessage(isChrome ? "💤 Standby..." : "Mic Closed");
    }, MIC_OPEN_DURATION);
  }, [setGateState, isChrome]);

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

  // Speech recognition
  useEffect(() => {
    if (!isChrome || !isSystemArmed) {
      if (recognitionRef.current) recognitionRef.current.abort();
      return;
    }
    const SpeechRecognitionAPI =
      (window as any).SpeechRecognition ||
      (window as any).webkitSpeechRecognition;
    if (!SpeechRecognitionAPI) return;

    const recognition = new SpeechRecognitionAPI();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    recognition.onresult = (event: any) => {
      const results = event.results;
      const transcript = results[results.length - 1][0].transcript
        .toLowerCase()
        .trim();

      const interruptWord = INTERRUPT_WORDS.find((w) =>
        transcript.includes(w)
      );
      if (interruptWord) {
        triggerBargeIn();
        return;
      }

      if (localParticipant?.isMicrophoneEnabled) {
        resetAutoCloseTimer();
      } else {
        const wakeWord = WAKE_WORDS.find((w) => transcript.includes(w));
        if (wakeWord) {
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
      if (progressIntervalRef.current)
        clearInterval(progressIntervalRef.current);
    };
  }, [
    isChrome,
    isSystemArmed,
    setGateState,
    localParticipant,
    resetAutoCloseTimer,
    triggerBargeIn,
  ]);

  return (
    <div className="flex flex-col items-center gap-2 w-full">
      {/* Status */}
      <span
        className={`text-xs font-mono transition-colors duration-300 ${
          isMicrophoneEnabled
            ? "text-lime-500 font-bold"
            : "text-softgray-400"
        }`}
      >
        {statusMessage}
      </span>

      {/* Progress bar */}
      {isMicrophoneEnabled && (
        <div className="w-full max-w-[180px] h-1.5 bg-softgray-200 rounded-full overflow-hidden">
          <div
            className={`h-full transition-all duration-100 ease-linear rounded-full ${
              progress > 30 ? "bg-lime-500" : "bg-tangerine-500"
            }`}
            style={{ width: `${progress}%` }}
          />
        </div>
      )}

      {/* Mic toggle exposed via ref */}
      <button
        id="livekit-mic-toggle"
        onClick={toggleMic}
        className="hidden"
        data-mic-enabled={isMicrophoneEnabled ? "true" : "false"}
      />
      <button
        id="livekit-barge-in"
        onClick={triggerBargeIn}
        className="hidden"
      />
    </div>
  );
};

// =============================================================================
// Voice Session (wraps LiveKitRoom)
// =============================================================================

interface VoiceSessionProps {
  onStatusChange?: (status: string) => void;
  onSpeakingChange?: (isSpeaking: boolean) => void;
  onAgentSpeakingChange?: (isSpeaking: boolean) => void;
}

const VoiceSession = ({
  onStatusChange,
  onSpeakingChange,
  onAgentSpeakingChange,
}: VoiceSessionProps) => {
  const [room] = useState(() => new Room());
  const [token, setToken] = useState<string | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [connectionError, setConnectionError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    const connect = async () => {
      setIsConnecting(true);
      setConnectionError(null);
      onStatusChange?.("Connecting...");
      try {
        const identity = generateUserIdentity();
        const newToken = await fetchLiveKitToken(
          identity,
          LIVEKIT_CONFIG.roomName,
          "opus"
        );
        if (!isMounted) return;
        setToken(newToken);
        await room.connect(LIVEKIT_CONFIG.url, newToken);
        if (isMounted) {
          setIsConnecting(false);
          onStatusChange?.("Connected ✓");
        }
      } catch (error) {
        if (isMounted) {
          setIsConnecting(false);
          const msg =
            error instanceof Error ? error.message : "Connection failed";
          setConnectionError(msg);
          onStatusChange?.(`Error: ${msg}`);
        }
      }
    };
    connect();
    return () => {
      isMounted = false;
      room.disconnect();
    };
  }, [room, onStatusChange]);

  if (isConnecting || !token) {
    return (
      <div className="flex flex-col items-center gap-2 py-4">
        <div className="animate-spin w-6 h-6 border-3 border-blueberry-500 border-t-transparent rounded-full" />
        <span className="text-xs text-softgray-500">Connecting...</span>
      </div>
    );
  }

  if (connectionError) {
    return (
      <div className="flex flex-col items-center gap-2 py-4 px-4 text-center">
        <span className="text-2xl">⚠️</span>
        <span className="text-xs text-softgray-600">Voice unavailable</span>
        <span className="text-[10px] text-softgray-400">{connectionError}</span>
      </div>
    );
  }

  return (
    <LiveKitRoom
      room={room}
      token={token}
      serverUrl={LIVEKIT_CONFIG.url}
      connect={true}
    >
      <RoomAudioRenderer />
      <LiveKitVoiceControls
        onStatusChange={onStatusChange}
        onSpeakingChange={onSpeakingChange}
        onAgentSpeakingChange={onAgentSpeakingChange}
      />
    </LiveKitRoom>
  );
};

// =============================================================================
// Speech Bubble Content by State
// =============================================================================

const TextModeContent = ({
  messages,
  messagesEndRef,
}: {
  messages: Message[];
  messagesEndRef: React.RefObject<HTMLDivElement>;
}) => (
  <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3 scrollbar-thin">
    {messages.map((msg, idx) => (
      <motion.div
        key={msg.id}
        initial={{ opacity: 0, scale: 0.85, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        transition={{ type: "spring", stiffness: 400, damping: 28, delay: idx === messages.length - 1 ? 0 : 0 }}
        className={`flex ${msg.sender === "user" ? "justify-end" : "justify-start"}`}
      >
        <div
          className={`max-w-[82%] px-4 py-2.5 text-[15px] leading-relaxed font-inter ${
            msg.sender === "user"
              ? "bg-blueberry-500 text-white rounded-[20px] rounded-br-[6px]"
              : "bg-white text-softgray-800 border-2 border-softgray-100 rounded-[20px] rounded-bl-[6px] shadow-sm"
          }`}
        >
          {msg.text}
        </div>
      </motion.div>
    ))}
    <div ref={messagesEndRef} />
  </div>
);

const AudioModeContent = ({
  isListening,
  statusMessage,
}: {
  isListening: boolean;
  statusMessage: string;
}) => (
  <div className="flex-1 flex flex-col items-center justify-center gap-4 px-6">
    {/* Pulsing blob background */}
    <motion.div
      className="absolute inset-0 rounded-[2rem] opacity-10"
      style={{ background: "radial-gradient(circle, #4F46E5 0%, transparent 70%)" }}
      animate={isListening ? { scale: [1, 1.15, 1] } : { scale: 1 }}
      transition={{ duration: 1.2, repeat: Infinity, ease: "easeInOut" }}
    />
    <AudioVisualizer active={isListening} />
    <motion.p
      className="text-[15px] font-fredoka text-blueberry-600 font-semibold text-center"
      animate={isListening ? { opacity: [1, 0.6, 1] } : { opacity: 1 }}
      transition={{ duration: 1.5, repeat: Infinity }}
    >
      {isListening ? "🎙️ Listening..." : statusMessage}
    </motion.p>
    <p className="text-[11px] text-softgray-400 text-center">
      Say <span className="text-lime-600 font-bold">"hey genie"</span> to wake •{" "}
      <span className="text-tangerine-500 font-bold">"stop"</span> to interrupt
    </p>
  </div>
);

const VideoModeContent = () => (
  <div className="flex-1 flex flex-col items-center justify-center gap-3 px-4 relative">
    {/* Sci-fi border decoration */}
    <div className="absolute inset-2 rounded-2xl border-2 border-blueberry-300 opacity-40 pointer-events-none" />
    <div className="absolute top-3 left-3 w-4 h-4 border-t-2 border-l-2 border-blueberry-500 rounded-tl-lg" />
    <div className="absolute top-3 right-3 w-4 h-4 border-t-2 border-r-2 border-blueberry-500 rounded-tr-lg" />
    <div className="absolute bottom-3 left-3 w-4 h-4 border-b-2 border-l-2 border-blueberry-500 rounded-bl-lg" />
    <div className="absolute bottom-3 right-3 w-4 h-4 border-b-2 border-r-2 border-blueberry-500 rounded-br-lg" />

    {/* Video placeholder */}
    <div className="w-full aspect-video bg-softgray-900 rounded-xl flex flex-col items-center justify-center gap-3 border border-blueberry-800/30 relative overflow-hidden">
      {/* Scanline effect */}
      <div
        className="absolute inset-0 opacity-5 pointer-events-none"
        style={{
          backgroundImage:
            "repeating-linear-gradient(0deg, transparent, transparent 2px, rgba(255,255,255,0.1) 2px, rgba(255,255,255,0.1) 4px)",
        }}
      />
      <span className="text-4xl">📹</span>
      <span className="text-softgray-400 text-sm font-fredoka">
        Video coming soon
      </span>
      <span className="text-softgray-600 text-xs">
        Camera mode is experimental
      </span>
    </div>

    {/* Sticker decorations */}
    <div className="flex gap-2 text-lg">
      <span>🚀</span>
      <span>⚡</span>
      <span>🌟</span>
    </div>
  </div>
);

// =============================================================================
// Main LabPartner Component — "The Living Companion"
// =============================================================================

export default function LabPartner({
  currentQuestionId,
  currentQuestionText,
  hint,
}: LabPartnerProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [interactionState, setInteractionState] =
    useState<InteractionState>("text");
  const [messages, setMessages] = useState<Message[]>(initialMessages);
  const [inputText, setInputText] = useState("");
  const [shouldWiggle, setShouldWiggle] = useState(false);
  const [showStuckToast, setShowStuckToast] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState("Ready");
  const [isUserSpeaking, setIsUserSpeaking] = useState(false);
  const [isAgentSpeaking, setIsAgentSpeaking] = useState(false);
  const [isMicOn, setIsMicOn] = useState(false);
  const [isCameraOn, setIsCameraOn] = useState(false);
  const [newMessagePop, setNewMessagePop] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const stuckTimerRef = useRef<NodeJS.Timeout | null>(null);
  const lastQuestionIdRef = useRef<string | undefined>(undefined);
  const robotControls = useAnimation();

  // Wiggle robot every 10s when closed
  useEffect(() => {
    if (isOpen) return;
    const interval = setInterval(() => {
      setShouldWiggle(true);
      setTimeout(() => setShouldWiggle(false), 1000);
    }, 10000);
    return () => clearInterval(interval);
  }, [isOpen]);

  // Wiggle robot when agent is speaking
  useEffect(() => {
    if (isAgentSpeaking) {
      robotControls.start({
        rotate: [0, -4, 4, -4, 4, 0],
        transition: { duration: 0.5, repeat: Infinity },
      });
    } else {
      robotControls.stop();
      robotControls.set({ rotate: 0 });
    }
  }, [isAgentSpeaking, robotControls]);

  // Stuck timer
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
      if (stuckTimerRef.current) clearTimeout(stuckTimerRef.current);
    };
  }, [currentQuestionId, isOpen]);

  // Scroll to bottom
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Pop animation on new message
  useEffect(() => {
    if (messages.length > 1) {
      setNewMessagePop(true);
      setTimeout(() => setNewMessagePop(false), 400);
    }
  }, [messages.length]);

  const handleStuckToastClick = useCallback(() => {
    setShowStuckToast(false);
    setIsOpen(true);
    const hintText =
      hint ||
      currentQuestionText ||
      "Let me help you think through this! What part is confusing you?";
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now().toString(),
        text: `💡 ${hintText}`,
        sender: "bot",
        timestamp: new Date(),
      },
    ]);
  }, [currentQuestionText, hint]);

  const handleSend = () => {
    if (!inputText.trim()) return;
    const userMsg: Message = {
      id: Date.now().toString(),
      text: inputText,
      sender: "user",
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setInputText("");

    setTimeout(() => {
      const responses = [
        "🧪 Great question! Let me think about that...",
        "🔬 Science is all about curiosity! What else would you like to know?",
        "🌟 Excellent! You're thinking like a true scientist!",
        "⚡ Wow! That's an interesting observation!",
        "🎯 Let me help you discover the answer together!",
      ];
      setMessages((prev) => [
        ...prev,
        {
          id: (Date.now() + 1).toString(),
          text: responses[Math.floor(Math.random() * responses.length)],
          sender: "bot",
          timestamp: new Date(),
        },
      ]);
    }, 1000);
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleMicClick = () => {
    const newMicState = !isMicOn;
    setIsMicOn(newMicState);
    if (newMicState) {
      setInteractionState("audio");
      // Trigger the hidden LiveKit mic button
      document.getElementById("livekit-mic-toggle")?.click();
    } else {
      setInteractionState("text");
      document.getElementById("livekit-mic-toggle")?.click();
    }
  };

  const handleCameraClick = () => {
    const newCamState = !isCameraOn;
    setIsCameraOn(newCamState);
    setInteractionState(newCamState ? "video" : "text");
  };

  // Bubble shape variants per state
  const bubbleVariants = {
    text: {
      width: 360,
      height: 380,
      borderRadius: "2rem",
    },
    audio: {
      width: 320,
      height: 280,
      borderRadius: "3rem",
    },
    video: {
      width: 400,
      height: 420,
      borderRadius: "1.5rem",
    },
  };

  return (
    <>
      {/* Stuck Toast */}
      <AnimatePresence>
        {showStuckToast && (
          <motion.div
            initial={{ opacity: 0, y: 50, scale: 0.9 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 20, scale: 0.9 }}
            onClick={handleStuckToastClick}
            className="fixed bottom-32 right-6 z-50 cursor-pointer"
          >
            <div className="bg-gradient-to-r from-tangerine-500 to-blueberry-500 text-white px-5 py-4 rounded-2xl shadow-pop border-2 border-white/30 max-w-[280px]">
              <div className="flex items-start gap-3">
                <span className="text-2xl animate-bounce">💡</span>
                <div>
                  <p className="font-bold text-sm mb-1">Need some help?</p>
                  <p className="text-xs opacity-90 leading-relaxed">
                    Tap here for a hint! I'm here to help you explore science
                    together! 🔬
                  </p>
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* ===== LIVING COMPANION WIDGET ===== */}
      <div className="fixed bottom-6 right-6 z-50 flex flex-col items-end gap-3">
        {/* Dynamic Speech Bubble */}
        <AnimatePresence>
          {isOpen && (
            <motion.div
              layoutId="speech-bubble"
              key="speech-bubble"
              initial={{ opacity: 0, scale: 0.7, y: 30, originX: 1, originY: 1 }}
              animate={{
                opacity: 1,
                scale: 1,
                y: 0,
                ...bubbleVariants[interactionState],
              }}
              exit={{ opacity: 0, scale: 0.7, y: 30 }}
              transition={{ type: "spring", stiffness: 320, damping: 28 }}
              className="relative bg-white shadow-pop border-2 border-softgray-100 overflow-hidden flex flex-col"
              style={{
                width: bubbleVariants[interactionState].width,
                height: bubbleVariants[interactionState].height,
                borderRadius: bubbleVariants[interactionState].borderRadius,
              }}
            >
              {/* Bubble pop effect on new message */}
              <AnimatePresence>
                {newMessagePop && interactionState === "text" && (
                  <motion.div
                    key="pop"
                    initial={{ scale: 1 }}
                    animate={{ scale: [1, 1.03, 1] }}
                    exit={{ scale: 1 }}
                    transition={{ duration: 0.3, type: "spring" }}
                    className="absolute inset-0 pointer-events-none"
                  />
                )}
              </AnimatePresence>

              {/* Header */}
              <div
                className={`flex items-center justify-between px-4 py-3 border-b border-softgray-100 ${
                  interactionState === "audio"
                    ? "bg-gradient-to-r from-blueberry-500 to-blueberry-600"
                    : interactionState === "video"
                    ? "bg-gradient-to-r from-softgray-900 to-blueberry-900"
                    : "bg-gradient-to-r from-blueberry-500 to-blueberry-600"
                }`}
              >
                <div className="flex items-center gap-2">
                  <div className="w-8 h-8">
                    <RobotFace
                      isListening={interactionState === "audio" && isMicOn}
                      isSpeaking={isAgentSpeaking}
                    />
                  </div>
                  <div>
                    <h3 className="font-fredoka font-bold text-white text-base leading-tight">
                      Univox
                    </h3>
                    <p className="text-white/70 text-[10px] leading-tight">
                      {interactionState === "audio"
                        ? isMicOn
                          ? "🎙️ Listening..."
                          : "Voice Mode"
                        : interactionState === "video"
                        ? "📹 Video Mode"
                        : isAgentSpeaking
                        ? "🤖 Speaking..."
                        : "Your AI Companion"}
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setIsOpen(false)}
                  className="w-7 h-7 rounded-full bg-white/20 hover:bg-white/30 flex items-center justify-center transition-colors"
                >
                  <X className="w-4 h-4 text-white" />
                </button>
              </div>

              {/* Content Area — morphs by state */}
              <AnimatePresence mode="wait">
                {interactionState === "text" && (
                  <motion.div
                    key="text-content"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.2 }}
                    className="flex-1 flex flex-col overflow-hidden bg-cloud-50"
                  >
                    <TextModeContent
                      messages={messages}
                      messagesEndRef={messagesEndRef}
                    />
                  </motion.div>
                )}

                {interactionState === "audio" && (
                  <motion.div
                    key="audio-content"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.2 }}
                    className="flex-1 flex flex-col overflow-hidden bg-blueberry-50 relative"
                  >
                    <AudioModeContent
                      isListening={isMicOn}
                      statusMessage={voiceStatus}
                    />
                    {/* Voice status from LiveKit */}
                    <div className="px-4 pb-3">
                      <VoiceSession
                        onStatusChange={setVoiceStatus}
                        onSpeakingChange={setIsUserSpeaking}
                        onAgentSpeakingChange={setIsAgentSpeaking}
                      />
                    </div>
                  </motion.div>
                )}

                {interactionState === "video" && (
                  <motion.div
                    key="video-content"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.2 }}
                    className="flex-1 flex flex-col overflow-hidden bg-softgray-900"
                  >
                    <VideoModeContent />
                  </motion.div>
                )}
              </AnimatePresence>

              {/* Bubble tail */}
              <div className="absolute -bottom-3 right-10 w-5 h-5 bg-white border-r-2 border-b-2 border-softgray-100 transform rotate-45" />
            </motion.div>
          )}
        </AnimatePresence>

        {/* ===== FLOATING ACTION BAR ===== */}
        <AnimatePresence>
          {isOpen && (
            <motion.div
              initial={{ opacity: 0, y: 10, scale: 0.9 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 10, scale: 0.9 }}
              transition={{ type: "spring", stiffness: 300, damping: 25, delay: 0.05 }}
              className="flex items-center gap-2 bg-white rounded-full shadow-pop border-2 border-softgray-100 px-3 py-2"
              style={{ width: bubbleVariants[interactionState].width }}
            >
              {/* Text Input — shrinks in audio/video mode */}
              <AnimatePresence>
                {interactionState === "text" && (
                  <motion.div
                    key="text-input"
                    initial={{ opacity: 0, width: 0 }}
                    animate={{ opacity: 1, width: "auto", flex: 1 }}
                    exit={{ opacity: 0, width: 0 }}
                    transition={{ duration: 0.25 }}
                    className="overflow-hidden"
                  >
                    <input
                      type="text"
                      value={inputText}
                      onChange={(e) => setInputText(e.target.value)}
                      onKeyPress={handleKeyPress}
                      placeholder="Ask me anything..."
                      className="w-full px-4 py-2 rounded-full bg-cloud-50 border border-softgray-200 focus:border-blueberry-400 focus:outline-none text-[15px] text-softgray-800 placeholder:text-softgray-400 font-inter"
                    />
                  </motion.div>
                )}
              </AnimatePresence>

              {/* Send button (text mode only) */}
              <AnimatePresence>
                {interactionState === "text" && (
                  <motion.button
                    key="send-btn"
                    initial={{ opacity: 0, scale: 0 }}
                    animate={{ opacity: 1, scale: 1 }}
                    exit={{ opacity: 0, scale: 0 }}
                    whileTap={{ scale: 0.9 }}
                    onClick={handleSend}
                    disabled={!inputText.trim()}
                    className="w-10 h-10 rounded-full bg-blueberry-500 hover:bg-blueberry-600 disabled:bg-softgray-200 disabled:cursor-not-allowed flex items-center justify-center transition-colors flex-shrink-0"
                  >
                    <Send className="w-4 h-4 text-white" />
                  </motion.button>
                )}
              </AnimatePresence>

              {/* Spacer in non-text modes */}
              {interactionState !== "text" && (
                <div className="flex-1 text-center">
                  <span className="text-xs text-softgray-400 font-inter">
                    {interactionState === "audio"
                      ? isMicOn
                        ? "🎙️ Mic is open"
                        : "Click mic to speak"
                      : "📹 Camera mode"}
                  </span>
                </div>
              )}

              {/* Mic Button */}
              <motion.button
                whileTap={{ scale: 0.9 }}
                whileHover={{ scale: 1.05 }}
                onClick={handleMicClick}
                className={`w-12 h-12 rounded-full flex items-center justify-center transition-all flex-shrink-0 border-2 ${
                  isMicOn
                    ? "bg-lime-500 border-lime-400 text-white shadow-[0_0_12px_rgba(132,204,22,0.5)]"
                    : "bg-blueberry-100 border-blueberry-200 text-blueberry-600 hover:bg-blueberry-200"
                }`}
              >
                {isMicOn ? (
                  <Mic className="w-5 h-5" />
                ) : (
                  <MicOff className="w-5 h-5" />
                )}
              </motion.button>

              {/* Camera Button */}
              <motion.button
                whileTap={{ scale: 0.9 }}
                whileHover={{ scale: 1.05 }}
                onClick={handleCameraClick}
                className={`w-12 h-12 rounded-full flex items-center justify-center transition-all flex-shrink-0 border-2 ${
                  isCameraOn
                    ? "bg-tangerine-500 border-tangerine-400 text-white shadow-[0_0_12px_rgba(249,115,22,0.5)]"
                    : "bg-tangerine-50 border-tangerine-200 text-tangerine-600 hover:bg-tangerine-100"
                }`}
              >
                {isCameraOn ? (
                  <Camera className="w-5 h-5" />
                ) : (
                  <CameraOff className="w-5 h-5" />
                )}
              </motion.button>
            </motion.div>
          )}
        </AnimatePresence>

        {/* ===== ROBOT MASCOT BUTTON ===== */}
        <motion.button
          onClick={() => setIsOpen(!isOpen)}
          whileHover={{ scale: 1.06 }}
          whileTap={{ scale: 0.94 }}
          animate={
            shouldWiggle
              ? {
                  rotate: [0, -12, 12, -12, 12, 0],
                  scale: [1, 1.1, 1, 1.1, 1],
                }
              : {}
          }
          transition={
            shouldWiggle
              ? { duration: 0.5, ease: "easeInOut" }
              : { type: "spring", stiffness: 300, damping: 20 }
          }
          className="relative w-[72px] h-[72px] rounded-full bg-gradient-to-br from-blueberry-500 to-blueberry-700 shadow-[0_8px_24px_rgba(79,70,229,0.4)] border-4 border-white flex items-center justify-center"
        >
          <motion.div animate={robotControls} className="w-12 h-12">
            <RobotFace
              isListening={isMicOn}
              isSpeaking={isAgentSpeaking}
            />
          </motion.div>

          {/* Sparkle when closed */}
          {!isOpen && (
            <motion.div
              initial={{ opacity: 0, scale: 0 }}
              animate={{ opacity: [0, 1, 0], scale: [0.5, 1.3, 0.5] }}
              transition={{ duration: 2, repeat: Infinity, delay: 1.5 }}
              className="absolute -top-1 -right-1 text-sunshine-400 text-lg"
            >
              ✨
            </motion.div>
          )}

          {/* Notification dot */}
          {!isOpen && messages.length > 1 && (
            <motion.div
              initial={{ scale: 0 }}
              animate={{ scale: 1 }}
              className="absolute -top-1 -right-1 w-5 h-5 bg-tangerine-500 rounded-full border-2 border-white flex items-center justify-center"
            >
              <span className="text-[9px] text-white font-bold">
                {messages.length > 9 ? "9+" : messages.length - 1}
              </span>
            </motion.div>
          )}

          {/* Mic active indicator */}
          {isMicOn && (
            <motion.div
              animate={{ scale: [1, 1.4, 1], opacity: [0.8, 0.3, 0.8] }}
              transition={{ duration: 1, repeat: Infinity }}
              className="absolute inset-0 rounded-full border-4 border-lime-400"
            />
          )}
        </motion.button>
      </div>
    </>
  );
}
