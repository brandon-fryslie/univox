"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import ReactDOM from "react-dom";
import { usePathname } from "next/navigation";
import { motion, AnimatePresence, useDragControls, useMotionValue } from "framer-motion";
import {
  Mic,
  MicOff,
  Camera,
  CameraOff,
  Send,
  Minimize2,
  Grip,
  Move,
  Maximize,
  Minimize,
  Tv,
  MessageSquare,
  X
} from "lucide-react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useLocalParticipant,
  useRoomContext,
  useParticipants,
} from "@livekit/components-react";
// 🟢 CHANGE 1: Imported RoomEvent
import { Room, RoomEvent } from "livekit-client";
import { fetchLiveKitToken, generateUserIdentity } from "@/lib/livekit-token";
import { useGenieCommunication, useMobileResponsive, useVideoGridLayout } from "@/hooks";

// --- Types ---
export type InteractionMode = "text" | "audio" | "video";

export interface Message {
  id: string;
  text: string;
  sender: "user" | "bot";
  timestamp: Date;
}

export interface ContextAwareUIProps {
  currentQuestionId?: string;
  currentQuestionText?: string;
  hint?: string;
  onMessageSent?: (message: string) => void;
  onModeChange?: (mode: InteractionMode) => void;
}

// ============================================================================
// --- GLOBAL CONFIGURATION & LAYOUT SETTINGS ---
// ============================================================================

// 1. DESKTOP DIMENSIONS (Pixels)
const DESKTOP_INITIAL_WIDTH = 461;
const DESKTOP_INITIAL_HEIGHT = 308;

// 2. MOBILE DIMENSIONS (CSS Units)
const MOBILE_WINDOW_WIDTH = '78vw';
const MOBILE_WINDOW_HEIGHT = '82dvh';

// 3. MOBILE LAYOUT RATIOS
const MOBILE_VIDEO_HEIGHT_PERCENT = '40%'; // Video takes top 40%
const MOBILE_VIDEO_MIN_HEIGHT = '200px';   // Minimum height for video grid

// 4. GENIE BUTTON SIZES (Pixels)
const GENIE_BUTTON_SIZE_DESKTOP = 80;
const GENIE_BUTTON_SIZE_MOBILE = 50;

// 5. SIDEBAR SETTINGS
const SIDEBAR_DEFAULT_WIDTH = 340;
const SIDEBAR_MOBILE_MIN_WIDTH = '180px';

// 6. GENERAL CONSTANTS
const GENIE_BUTTON_STORAGE_KEY = "genie-button-position";
const GENIE_SESSION_KEY = "genie-session-active"; // Key for persistence
const DEFAULT_OFFSET = { right: 24, bottom: 24 };
const MIC_OPEN_DURATION = 10000;
const INITIAL_MESSAGE = "Greetings! 🧞‍♂️ I am your Genie. Rub the lamp (or click the mic) to speak!";

// 7. VOICE RECOGNITION CONFIGURATION
// Controlled via .env vars: NEXT_PUBLIC_ENABLE_WAKE_WORDS / NEXT_PUBLIC_ENABLE_BARGE_IN
const WAKE_WORDS = ["start", "hi genie", "genie", "hey genie", "hello genie", "abracadabra"];
const INTERRUPT_WORDS = ["stop", "wait", "hold on", "quiet", "shut up"];

const LIVEKIT_CONFIG = {
  wsUrl: process.env.NEXT_PUBLIC_LIVEKIT_URL || "ws://localhost:7880",
};

// ============================================================================

// --- Visual Assets ---

// 🟢 CHANGE 2: Updated GenieAvatar to handle isThinking state
const GenieAvatar = ({ isListening, isSpeaking, isThinking }: { isListening?: boolean; isSpeaking?: boolean; isThinking?: boolean }) => (
  <svg viewBox="0 0 100 100" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-full h-full drop-shadow-xl">
    {/* Glow Circle - Changes to Purple when thinking */}
    <circle cx="50" cy="50" r="45" fill="url(#genieGlow)" opacity={isSpeaking ? 0.9 : (isThinking ? 0.7 : 0.4)}>
      {isSpeaking && <animate attributeName="opacity" values="0.4; 0.9; 0.6; 0.9; 0.4" dur="2s" repeatCount="indefinite" />}
      {isThinking && <animate attributeName="opacity" values="0.4; 0.7; 0.4" dur="1.5s" repeatCount="indefinite" />}
    </circle>

    <defs>
      <radialGradient id="genieGlow" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(50 50) rotate(90) scale(45)">
        <stop stopColor={isThinking ? "#A855F7" : "#4F46E5"} /> {/* Purple if thinking, Blue otherwise */}
        <stop offset="1" stopColor={isThinking ? "#A855F7" : "#4F46E5"} stopOpacity="0" />
      </radialGradient>
    </defs>

    <g>
      {/* Shake animation when speaking */}
      {isSpeaking && (
        <animateTransform attributeName="transform" type="rotate" values="0 50 90; 3 50 90; 0 50 90; -3 50 90; 0 50 90" dur="4s" repeatCount="indefinite" />
      )}

      {/* Body */}
      <path d="M20 90 C 20 80, 80 80, 80 90" fill="#4338CA" />
      <path d="M50 85 C 75 85, 85 60, 85 45 C 85 25, 70 10, 50 10 C 30 10, 15 25, 15 45 C 15 60, 25 85, 50 85 Z" fill="#4F46E5" stroke="#312E81" strokeWidth="2" />

      {/* Hair/Top Knot */}
      <g>
        <path d="M50 10 C 50 0, 60 0, 60 5" stroke="#312E81" strokeWidth="3" strokeLinecap="round">
          {isSpeaking && <animate attributeName="d" values="M50 10 C 50 0, 60 0, 60 5; M50 10 C 50 -5, 65 -2, 60 8; M50 10 C 50 0, 60 0, 60 5" dur="1.2s" repeatCount="indefinite" />}
        </path>
        <circle cx="60" cy="5" r="3" fill="#FCD34D" />
      </g>

      {/* Face Group - Moves up slightly when thinking */}
      <g transform={isThinking ? "translate(0, -2)" : "translate(0, 0)"}>
        <ellipse cx="38" cy="40" rx="6" ry="8" fill="white" />
        <ellipse cx="62" cy="40" rx="6" ry="8" fill="white" />
        <g>
          {/* Pupils look up when thinking */}
          <circle cx={isThinking ? 38 : 38} cy={isThinking ? 36 : 40} r="2.5" fill="#1E1B4B" />
          <circle cx={isThinking ? 62 : 62} cy={isThinking ? 36 : 40} r="2.5" fill="#1E1B4B" />
          {isListening && !isSpeaking && !isThinking && (<animateTransform attributeName="transform" type="translate" values="0 0; 2 0; -2 0; 0 0" dur="5s" repeatCount="indefinite" />)}
        </g>
      </g>

      {/* Thinking Bubbles Animation */}
      {isThinking && (
        <g opacity="0.9">
          <circle cx="30" cy="20" r="2" fill="#FCD34D"><animate attributeName="cy" values="20; 15; 20" dur="1s" repeatCount="indefinite" begin="0s" /></circle>
          <circle cx="50" cy="15" r="3" fill="#FCD34D"><animate attributeName="cy" values="15; 10; 15" dur="1s" repeatCount="indefinite" begin="0.2s" /></circle>
          <circle cx="70" cy="20" r="2" fill="#FCD34D"><animate attributeName="cy" values="20; 15; 20" dur="1s" repeatCount="indefinite" begin="0.4s" /></circle>
        </g>
      )}

      {/* Mouth */}
      {isSpeaking ? (
        <path d="M46 70 Q50 75 54 70" stroke="#F87171" strokeWidth="2" strokeLinecap="round" opacity="0.8">
          <animate attributeName="d" values="M46 70 Q50 75 54 70; M46 75 Q50 80 54 75; M46 70 Q50 75 54 70" dur="0.8s" repeatCount="indefinite" />
        </path>
      ) : (
        <path d={isThinking ? "M45 65 Q50 65 55 65" : "M40 60 Q50 68 60 60"} stroke="#1E1B4B" strokeWidth={isThinking ? 2 : 3} strokeLinecap="round" fill="none">
          {isListening && !isThinking && <animate attributeName="d" values="M40 60 Q50 68 60 60; M40 60 Q50 72 60 60; M40 60 Q50 68 60 60" dur="2s" repeatCount="indefinite" />}
        </path>
      )}
    </g>
  </svg>
);

const GenieLamp = ({ isListening }: { isListening?: boolean }) => (
  <svg viewBox="0 0 100 100" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-full h-full filter drop-shadow-lg">
    <path d="M20 60 Q 10 55, 10 45 Q 10 35, 25 35 L 70 35 Q 90 35, 90 55 Q 90 75, 50 75 L 30 75 Q 20 75, 20 60 Z" fill="#FCD34D" stroke="#B45309" strokeWidth="2" />
    <path d="M25 35 C 20 20, 30 10, 35 15" stroke="#FCD34D" strokeWidth="4" strokeLinecap="round" />
    <ellipse cx="50" cy="35" rx="20" ry="5" fill="#F59E0B" />
    {isListening && (
      <g>
        <circle cx="90" cy="55" r="2" fill="#60A5FA" opacity="0.8"><animate attributeName="cy" values="55; 40; 30" dur="2s" repeatCount="indefinite" /><animate attributeName="opacity" values="0.8; 0" dur="2s" repeatCount="indefinite" /></circle>
        <circle cx="85" cy="50" r="1.5" fill="#60A5FA" opacity="0.6"><animate attributeName="cy" values="50; 35; 25" dur="2.5s" repeatCount="indefinite" begin="0.5s" /><animate attributeName="opacity" values="0.6; 0" dur="2.5s" repeatCount="indefinite" begin="0.5s" /></circle>
      </g>
    )}
  </svg>
);

const AudioVisualizer = ({ active }: { active: boolean }) => {
  const colors = ["#4F46E5", "#F97316", "#84CC16"];
  return (
    <div className="flex items-end justify-center gap-1 h-4">
      {colors.map((color, i) => (
        <motion.div
          key={i}
          className="w-1.5 rounded-full"
          style={{ backgroundColor: color }}
          animate={active ? { height: [4, 16, 8, 14, 4] } : { height: 4 }}
          transition={
            active
              ? { duration: 0.5, repeat: Infinity, delay: i * 0.1, ease: "easeInOut" }
              : { duration: 0.3 }
          }
        />
      ))}
    </div>
  );
};

// --- Helpers ---

const Portal = ({ children }: { children: React.ReactNode }) => {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  if (!mounted) return null;
  return typeof document !== "undefined" ? ReactDOM.createPortal(children, document.body) : null;
};

// --- LiveKit Logic ---

const LiveKitVoiceControls = ({
  onStatusChange,
  onSpeakingChange,
  onAgentSpeakingChange,
  shouldListen
}: {
  onStatusChange?: (status: string) => void;
  onSpeakingChange?: (isSpeaking: boolean) => void;
  onAgentSpeakingChange?: (isSpeaking: boolean) => void;
  shouldListen: boolean;
}) => {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const room = useRoomContext();
  const participants = useParticipants();
  const [isSystemArmed, setIsSystemArmed] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Initializing...");
  const [isChrome, setIsChrome] = useState(false);
  const recognitionRef = useRef<any>(null);
  const micTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Configuration from Environment Variables
  const ENABLE_WAKE_WORDS = process.env.NEXT_PUBLIC_ENABLE_WAKE_WORDS === 'true';
  const ENABLE_BARGE_IN = process.env.NEXT_PUBLIC_ENABLE_BARGE_IN === 'true';

  // 🟢 NEW: The "Beep" Trick (Psychological Padding)
  // Plays a subtle chime when mic activates, encouraging user to wait briefly.
  const playActivationSound = useCallback(() => {
    try {
      const AudioContext = window.AudioContext || (window as any).webkitAudioContext;
      if (!AudioContext) return;
      const ctx = new AudioContext();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();

      osc.connect(gain);
      gain.connect(ctx.destination);

      // Pleasant "On" chime
      osc.type = 'sine';
      osc.frequency.setValueAtTime(440, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.15);

      gain.gain.setValueAtTime(0.1, ctx.currentTime);
      gain.gain.linearRampToValueAtTime(0, ctx.currentTime + 0.15);

      osc.start();
      osc.stop(ctx.currentTime + 0.15);
    } catch (e) {
      console.error("Audio chime failed", e);
    }
  }, []);

  useEffect(() => {
    const isChromium = typeof window !== "undefined" && !!(window as any).chrome;
    setIsChrome(isChromium);
    if (isChromium) {
      setIsSystemArmed(true);
      setStatusMessage("Ready");
    } else {
      setIsSystemArmed(false);
      setStatusMessage("Push Mic");
    }
  }, []);

  useEffect(() => {
    onStatusChange?.(statusMessage);
  }, [statusMessage, onStatusChange]);

  useEffect(() => {
    onSpeakingChange?.(isMicrophoneEnabled);
  }, [isMicrophoneEnabled, onSpeakingChange]);

  const agentParticipant = participants.find(
    (p) => p.identity.includes("agent") || p.identity.includes("bot")
  );
  useEffect(() => {
    onAgentSpeakingChange?.(agentParticipant?.isSpeaking ?? false);
  }, [agentParticipant?.isSpeaking, onAgentSpeakingChange]);

  const triggerBargeIn = useCallback(async () => {
    if (!localParticipant || !room) return;
    try {
      const payload = JSON.stringify({
        type: "barge_in",
        message: "Browser detected STOP",
        timestamp: Date.now(),
      });
      const encoder = new TextEncoder();
      await room.localParticipant.publishData(encoder.encode(payload), { reliable: true });
      setStatusMessage("Interrupted");
      setTimeout(() => {
        setStatusMessage(isChrome ? "Ready" : "Mic Closed");
      }, 1500);
    } catch (e) {
      console.error("Failed to send barge-in:", e);
    }
  }, [localParticipant, room, isChrome]);

  const setGateState = useCallback(
    async (isOpen: boolean) => {
      if (!localParticipant) return;
      if (localParticipant.isMicrophoneEnabled === isOpen) return;
      try {
        if (isOpen) playActivationSound(); // 🟢 ADDED: Play beep on activation
        await localParticipant.setMicrophoneEnabled(isOpen);
      } catch (e) {
        console.error(e);
      }
    },
    [localParticipant, playActivationSound]
  );

  const resetAutoCloseTimer = useCallback(() => {
    if (micTimeoutRef.current) clearTimeout(micTimeoutRef.current);
    micTimeoutRef.current = setTimeout(() => {
      setGateState(false);
      setStatusMessage(isChrome ? "Ready" : "Mic Closed");
    }, MIC_OPEN_DURATION);
  }, [setGateState, isChrome]);

  const toggleMic = () => {
    if (isMicrophoneEnabled) {
      setGateState(false);
      setStatusMessage("Mic Closed");
    } else {
      setGateState(true);
      resetAutoCloseTimer();
      setStatusMessage("Listening...");
    }
  };

  useEffect(() => {
    if (!shouldListen || !isChrome || !isSystemArmed) {
      if (recognitionRef.current) {
        recognitionRef.current.abort();
      }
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

      // BARGE-IN LOGIC
      if (ENABLE_BARGE_IN) {
        const interruptWord = INTERRUPT_WORDS.find((w) => transcript.includes(w));
        if (interruptWord) {
          triggerBargeIn();
          return;
        }
      }

      if (localParticipant?.isMicrophoneEnabled) {
        resetAutoCloseTimer();
      } else if (ENABLE_WAKE_WORDS) {
        // WAKE WORD LOGIC (Only if enabled)
        const wakeWord = WAKE_WORDS.find((w) => transcript.includes(w));
        if (wakeWord) {
          setStatusMessage(`Detected "${wakeWord}"`);
          setGateState(true);
          resetAutoCloseTimer();
        }
      }
    };

    recognition.onend = () => {
      if (shouldListen && isChrome && isSystemArmed) {
        try {
          recognition.start();
        } catch (e) { }
      }
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch (e) { }

    return () => {
      recognition.onstart = null;
      recognition.onend = null;
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.abort();
      try {
        recognition.stop();
      } catch (e) { }
      recognitionRef.current = null;
      if (micTimeoutRef.current) clearTimeout(micTimeoutRef.current);
    };
  }, [shouldListen, isChrome, isSystemArmed, setGateState, localParticipant, resetAutoCloseTimer, triggerBargeIn, ENABLE_BARGE_IN, ENABLE_WAKE_WORDS]);

  return (
    <div className="hidden">
      <button id="livekit-mic-toggle" onClick={toggleMic} />
      <button id="livekit-barge-in" onClick={triggerBargeIn} />
    </div>
  );
};

// --- UI Sub-Components ---

const MessageList = ({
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
        initial={{ opacity: 0, scale: 0.95, y: 5 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        className={`flex ${msg.sender === "user" ? "justify-end" : "justify-start"}`}
      >
        <div
          data-testid={msg.id === "init" ? "init-message" : `message-${msg.sender}`}
          className={`max-w-[85%] px-4 py-2.5 text-[14px] leading-relaxed font-inter ${msg.sender === "user"
            ? "bg-blueberry-500 text-white rounded-[18px] rounded-br-[4px]"
            : "bg-white text-softgray-800 border border-softgray-200 rounded-[18px] rounded-bl-[4px] shadow-sm"
            }`}
        >
          {msg.text}
        </div>
      </motion.div>
    ))}
    <div ref={messagesEndRef} />
  </div>
);

// 🟢 CHANGE 3: Updated ConferenceGrid to accept isThinking prop
const ConferenceGrid = ({
  isMicOn,
  isCameraOn,
  isAgentSpeaking,
  isThinking, // <--- New Prop
}: {
  isMicOn: boolean;
  isCameraOn: boolean;
  isAgentSpeaking: boolean;
  isThinking: boolean; // <--- Type Definition
}) => {
  const { participantTiles, gridStyles } = useVideoGridLayout();
  const participants = useParticipants();
  const { isMobile } = useMobileResponsive();

  const tileVariants = {
    hidden: { opacity: 0, scale: 0.9 },
    visible: { opacity: 1, scale: 1 },
  };

  const renderParticipantTile = (participant: typeof participantTiles[0], index: number) => {
    const isLocal = participant.isLocal;
    const isAgent = participant.isAgent;
    const isSpeaking = participant.isSpeaking || (isAgent && isAgentSpeaking);

    return (
      <motion.div
        key={participant.id}
        variants={tileVariants}
        initial="hidden"
        animate="visible"
        transition={{ delay: index * 0.1 }}
        // FIX: Ensure full width/height to fill container, preventing collapse
        className={`relative w-full h-full rounded-[24px] overflow-hidden border-2 transition-all duration-300 ${isSpeaking
          ? 'border-lime-400 shadow-[0_0_20px_rgba(132,204,22,0.5)]'
          : 'border-softgray-700'
          } ${isAgent
            ? 'bg-gradient-to-br from-blueberry-600 to-blueberry-800'
            : 'bg-softgray-800'
          }`}
      >
        {isLocal ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            {isCameraOn ? (
              <div className="absolute inset-0 bg-softgray-700 flex items-center justify-center">
                <span className="text-4xl">📷</span>
                <p className="absolute bottom-4 text-white/50 text-xs">Camera Feed</p>
              </div>
            ) : (
              <>
                <div className="w-20 h-20 rounded-full bg-softgray-600 flex items-center justify-center text-4xl border-4 border-softgray-500">
                  👤
                </div>
                <p className="mt-3 text-softgray-400 text-sm font-medium">You</p>
              </>
            )}
            <div className="absolute bottom-3 left-3 bg-black/40 backdrop-blur-md px-2 py-1 rounded-full border border-white/10 flex items-center gap-1.5">
              <div className={`w-2 h-2 rounded-full ${isMicOn ? 'bg-lime-500 animate-pulse' : 'bg-red-500'}`} />
              <span className="text-white/90 text-[10px] font-medium">
                {isMicOn ? 'Mic On' : 'Mic Off'}
              </span>
            </div>
          </div>
        ) : isAgent ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center p-4">
            <div className="w-28 h-28 relative">
              {/* Pass isThinking to Avatar */}
              <GenieAvatar
                isSpeaking={isAgentSpeaking}
                isListening={isMicOn}
                isThinking={isThinking}
              />
            </div>
            <div className="mt-2 flex items-center gap-2 bg-black/20 backdrop-blur-md px-3 py-1 rounded-full">
              {/* Update visual label based on state */}
              <span className="text-white text-xs font-bold tracking-wide">
                {isThinking ? "THINKING..." : "GENIE AI"}
              </span>
              {isAgentSpeaking && <AudioVisualizer active={true} />}
            </div>
          </div>
        ) : (
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            <div className="w-20 h-20 rounded-full bg-softgray-600 flex items-center justify-center text-4xl border-4 border-softgray-500">
              👤
            </div>
            <p className="mt-3 text-softgray-400 text-sm font-medium">
              {participant.identity}
            </p>
            {isSpeaking && (
              <div className="absolute bottom-3 left-3 bg-lime-500/20 backdrop-blur-md px-2 py-1 rounded-full border border-lime-500/30">
                <span className="text-lime-400 text-[10px] font-bold">SPEAKING</span>
              </div>
            )}
          </div>
        )}
      </motion.div>
    );
  };

  // Logic: 2 participants -> Vertical Stack. 3+ -> Grid
  // Force stack on mobile to prevent grid collapse
  const shouldUseVerticalStack = isMobile || participants.length === 2;

  return (
    <div className="w-full h-full p-2 overflow-hidden">
      {participants.length === 0 ? (
        <div className="w-full h-full flex flex-col items-center justify-center">
          <div className="w-12 h-12 border-2 border-blueberry-500 border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-softgray-500 animate-pulse">Waiting for Agent to join...</p>
        </div>
      ) : (
        <div
          style={shouldUseVerticalStack ? undefined : gridStyles}
          className={shouldUseVerticalStack ? "flex flex-col h-full gap-2" : ""}
        >
          {participantTiles.map((tile, index) => (
            // CRITICAL FIX: w-full h-full ensures tile fills the flex/grid item container
            <div key={tile.id} className={shouldUseVerticalStack ? "flex-1 w-full relative min-h-0" : "w-full h-full"}>
              {renderParticipantTile(tile, index)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

// --- Main ContextAwareUI Component ---

// 🟢 CHANGE 4: Updated RoomContent to accept isThinking props and listen for events
const RoomContent = ({
  isOpen,
  isFullScreen,
  setVoiceStatus,
  setIsAgentSpeaking,
  renderUIContent,
  renderControlDeck,
  dragControls,
  offsets,
  constraintsRef,
  handleDragEnd,
  isCameraOn,
  isMicOn,
  onDisconnect,
  isThinking,      // <--- New Prop
  setIsThinking,   // <--- New Prop
  onAgentChunk,    // 🟢 CHANGE 5: Pass new callback
  onAgentStart,    // 🟢 CHANGE 6: Pass Start Callback
}: {
  isOpen: boolean;
  isFullScreen: boolean;
  setVoiceStatus: (status: string) => void;
  setIsAgentSpeaking: (speaking: boolean) => void;
  renderUIContent: () => React.ReactNode;
  renderControlDeck: () => React.ReactNode;
  dragControls: ReturnType<typeof useDragControls>;
  offsets: { right: number; bottom: number };
  constraintsRef: React.RefObject<HTMLDivElement>;
  handleDragEnd: (event: any, info: any) => void;
  isCameraOn: boolean;
  isMicOn: boolean;
  onDisconnect: () => void;
  isThinking: boolean;               // <--- Type
  setIsThinking: (v: boolean) => void; // <--- Type
  onAgentChunk: (text: string) => void; // <--- Type
  onAgentStart: () => void; // <--- Type
}) => {

  // NEW: Force mute tracks when Minimized (isOpen = false)
  const { localParticipant } = useLocalParticipant();
  const room = useRoomContext(); // <--- Get Room Context

  // 🟢 NEW EVENT LISTENER: Catches "bot_started_speaking" from backend
  useEffect(() => {
    if (!room) return;

    const handleDataReceived = (payload: Uint8Array, participant: any, kind: any) => {
      try {
        const decoder = new TextDecoder();
        const text = decoder.decode(payload);

        // Listen for the specific event string from Python
        if (text === "bot_started_speaking") {
          setIsThinking(false); // Stop thinking when bot starts speaking
        }

        // Also check JSON format just in case
        try {
          const json = JSON.parse(text);
          if (json.type === "bot_started_speaking" || json.message === "bot_started_speaking") {
            setIsThinking(false);
          }
          
          // 🟢 NEW: Handle start event to reset UI bubble
          if (json.type === "agent_response_start") {
             setIsThinking(false);
             onAgentStart(); // Tell UI to create a fresh bubble
          }
          // 🟢 NEW: Handle buffered text updates
          if (json.type === "agent_text_buffer") {
             onAgentChunk(json.text);
          }
        } catch (e) { }
      } catch (e) {
        console.error("Failed to decode data message:", e);
      }
    };

    room.on(RoomEvent.DataReceived, handleDataReceived);
    return () => {
      room.off(RoomEvent.DataReceived, handleDataReceived);
    };
  }, [room, setIsThinking, onAgentChunk, onAgentStart]);

  useEffect(() => {
    if (!localParticipant) return;

    // MIC LOGIC: Only enable if user wants it ON AND window is OPEN
    const shouldMicBeEnabled = isMicOn && isOpen;

    if (shouldMicBeEnabled) {
      localParticipant.setMicrophoneEnabled(true).catch(e => console.error("Failed to enable mic:", e));
    } else {
      // Aggressively stop tracks to release hardware
      localParticipant.setMicrophoneEnabled(false).then(() => {
        // Double check tracks are stopped
        localParticipant.audioTrackPublications.forEach(pub => {
          if (pub.track) {
            pub.track.stop();
          }
        });
      }).catch(e => console.error("Failed to disable mic:", e));
    }

    // CAMERA LOGIC: Only enable if user wants it ON AND window is OPEN
    const shouldCameraBeEnabled = isCameraOn && isOpen;
    localParticipant.setCameraEnabled(shouldCameraBeEnabled).catch(e => console.error("Failed to sync camera:", e));

  }, [localParticipant, isMicOn, isCameraOn, isOpen]);

  return (
    <>
      <RoomAudioRenderer />
      {/* MIC PERMISSION FIX: Only listen if mic is ON */}
      <LiveKitVoiceControls
        onStatusChange={setVoiceStatus}
        onAgentSpeakingChange={setIsAgentSpeaking}
        shouldListen={isMicOn && isOpen}
      />

      <motion.div
        className="draggable-wrapper"
        drag={!isFullScreen}
        dragListener={false}
        dragControls={dragControls}
        dragConstraints={constraintsRef}
        dragMomentum={false}
        dragElastic={0.05}
        onDragEnd={handleDragEnd}
        // Removed 'layout' prop to prevent structural collapse
        style={!isFullScreen ? {
          position: 'fixed',
          right: offsets.right,
          bottom: offsets.bottom,
          zIndex: 50,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-end',
          gap: '12px',
          pointerEvents: 'none',
          touchAction: 'none'
        } : undefined}
      >
        {!isFullScreen && (
          <>
            <AnimatePresence>
              {isOpen && (
                <div className="relative group">
                  {/* Add explicit disconnect button when minimized? Optional, but safer */}
                  {renderUIContent()}
                </div>
              )}
            </AnimatePresence>
            {renderControlDeck()}
          </>
        )}
      </motion.div>

      {isFullScreen && (
        <Portal>
          <div className="fixed inset-0 z-[100] bg-softgray-900/60 backdrop-blur-xl flex flex-col p-4 md:p-8">
            <div className="flex-1 w-full max-w-6xl mx-auto flex flex-col gap-4">
              {renderUIContent()}
              {renderControlDeck()}
            </div>
          </div>
        </Portal>
      )}
    </>
  );
};

export const ContextAwareUI: React.FC<ContextAwareUIProps> = ({
  currentQuestionId,
  currentQuestionText,
  hint,
  onMessageSent,
  onModeChange,
}) => {
  const pathname = usePathname();
  const [isOpen, setIsOpen] = useState(false);
  const [interactionMode, setInteractionMode] = useState<InteractionMode>("text");
  const [messages, setMessages] = useState<Message[]>([{ id: "init", text: INITIAL_MESSAGE, sender: "bot", timestamp: new Date() }]);
  const [inputText, setInputText] = useState("");
  const [shouldWiggle, setShouldWiggle] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState("Ready");
  const [isAgentSpeaking, setIsAgentSpeaking] = useState(false);
  const [isMicOn, setIsMicOn] = useState(false);
  const [isCameraOn, setIsCameraOn] = useState(false);

  // 🟢 CHANGE 5: Add isThinking State
  const [isThinking, setIsThinking] = useState(false);

  // Use Global Config for Defaults
  const [windowSize, setWindowSize] = useState({ width: DESKTOP_INITIAL_WIDTH, height: DESKTOP_INITIAL_HEIGHT });

  const [isFullScreen, setIsFullScreen] = useState(false);
  const [isTheaterMode, setIsTheaterMode] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(SIDEBAR_DEFAULT_WIDTH);

  const [isResizingWindow, setIsResizingWindow] = useState(false);
  const [isResizingSplit, setIsResizingSplit] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const dragControls = useDragControls();
  const roomRef = useRef<Room | null>(null);
  const { isMobile } = useMobileResponsive();

  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const [offsets, setOffsets] = useState(DEFAULT_OFFSET);
  const [isPositionInitialized, setIsPositionInitialized] = useState(false);

  const constraintsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (typeof window === 'undefined') return;

    const isHardRefresh = typeof performance !== 'undefined' &&
      performance.getEntriesByType('navigation').length > 0 &&
      (performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming)?.type === 'reload';

    if (isHardRefresh) {
      localStorage.removeItem(GENIE_BUTTON_STORAGE_KEY);
      setOffsets(DEFAULT_OFFSET);
    } else {
      const saved = localStorage.getItem(GENIE_BUTTON_STORAGE_KEY);
      if (saved) {
        try {
          const parsed = JSON.parse(saved);
          const buttonSize = isMobile ? GENIE_BUTTON_SIZE_MOBILE : GENIE_BUTTON_SIZE_DESKTOP;
          const safeRight = Math.max(10, Math.min(parsed.right, window.innerWidth - buttonSize));
          const safeBottom = Math.max(10, Math.min(parsed.bottom, window.innerHeight - buttonSize));
          setOffsets({ right: safeRight, bottom: safeBottom });
        } catch {
          setOffsets(DEFAULT_OFFSET);
        }
      }
    }
    setIsPositionInitialized(true);
  }, [isMobile]);

  useEffect(() => {
    if (isPositionInitialized) {
      localStorage.setItem(GENIE_BUTTON_STORAGE_KEY, JSON.stringify(offsets));
    }
  }, [offsets, isPositionInitialized]);

  const handleDragEnd = (event: any, info: any) => {
    const deltaX = info.offset.x;
    const deltaY = info.offset.y;

    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const buttonSize = isMobile ? GENIE_BUTTON_SIZE_MOBILE : GENIE_BUTTON_SIZE_DESKTOP;

    setOffsets((prev) => {
      let newRight = prev.right - deltaX;
      let newBottom = prev.bottom - deltaY;

      const clampedRight = Math.max(10, Math.min(newRight, viewportWidth - buttonSize - 10));
      const clampedBottom = Math.max(10, Math.min(newBottom, viewportHeight - buttonSize - 10));

      return { right: clampedRight, bottom: clampedBottom };
    });

    x.set(0);
    y.set(0);
  };

  // Connection State
  const [token, setToken] = useState<string | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [hasConnected, setHasConnected] = useState(false);
  // FIX: Track connection errors to alert user instead of failing silently
  const [connectionError, setConnectionError] = useState<string | null>(null);

  // NEW: PERSISTENCE LOGIC
  // 1. On Mount: Check session storage. If valid session exists, auto-connect.
  useEffect(() => {
    const wasActive = sessionStorage.getItem(GENIE_SESSION_KEY);
    if (wasActive === "true" && !hasConnected && !token) {
      initializeConnection(true); // Auto-connect mode
    }
  }, []);

  const initializeConnection = useCallback(async (isAutoReconnect = false) => {
    if (hasConnected || (token && !isAutoReconnect)) return;
    setIsConnecting(true);
    setConnectionError(null);
    try {
      const username = generateUserIdentity();
      const roomName = "univox-room";
      const newToken = await fetchLiveKitToken(roomName, username);

      setToken(newToken);
      if (!roomRef.current) roomRef.current = new Room();
      setHasConnected(true);

      // Save session state
      sessionStorage.setItem(GENIE_SESSION_KEY, "true");

      // If manually connecting, open the window. If reconnecting, stay closed.
      if (!isAutoReconnect) {
        setIsOpen(true);
      }

    } catch (error: any) {
      console.error("Connection failed:", error);
      setConnectionError(error.message);
      // Only alert on manual clicks, silent fail on auto-reconnect
      if (!isAutoReconnect) {
        alert(`Connection Failed: ${error.message}`);
      }
    } finally {
      setIsConnecting(false);
    }
  }, [hasConnected, token]);

  const handleDisconnect = () => {
    setHasConnected(false);
    setToken(null);
    setIsOpen(false);
    sessionStorage.removeItem(GENIE_SESSION_KEY);
    if (roomRef.current) {
      roomRef.current.disconnect();
      roomRef.current = null;
    }
  };

  useEffect(() => {
    if (token && hasConnected && roomRef.current) {
      // Logic handled by LiveKitRoom
    }
  }, [token, hasConnected]);

  // 🟢 NEW: Handles Agent Start Event to create a clean bubble
  const handleAgentStart = useCallback(() => {
     setMessages(prev => [...prev, { id: Date.now().toString(), text: "", sender: "bot", timestamp: new Date() }]);
  }, []);

  // 🟢 NEW: Handle Agent Chunks (Append to last message)
  const handleAgentChunk = useCallback((text: string) => {
    setMessages(prev => {
      const lastMsg = prev[prev.length - 1];
      // Append if last msg is bot
      if (lastMsg && lastMsg.sender === "bot" && !lastMsg.id.startsWith("init")) {
         return [
             ...prev.slice(0, -1),
             { ...lastMsg, text: lastMsg.text + text }
         ];
      }
      return [...prev, { id: Date.now().toString(), text, sender: "bot", timestamp: new Date() }];
    });
  }, []);

  const { actions: commActions } = useGenieCommunication({
    liveKitUrl: LIVEKIT_CONFIG.wsUrl,
    token: token || "",
    roomName: "univox-room",
    wakeWords: WAKE_WORDS,
    interruptWords: INTERRUPT_WORDS,
    existingRoom: roomRef.current,
    // 🟢 CHANGE: Disable built-in handling to avoid double-text, rely on events
    onAgentMessage: (text) => {}, 
    onUserMessage: (text) => setMessages(prev => [...prev, { id: Date.now().toString(), text, sender: "user", timestamp: new Date() }]),
    onConnectionStateChange: (status) => {
      const map: any = { connected: "Connected", reconnecting: "Reconnecting...", disconnected: "Disconnected" };
      setVoiceStatus(map[status] || status);
    },
  });

  useEffect(() => { onModeChange?.(interactionMode); }, [interactionMode, onModeChange]);

  useEffect(() => {
    if (isOpen) return;
    const interval = setInterval(() => { setShouldWiggle(true); setTimeout(() => setShouldWiggle(false), 2000); }, 10000);
    return () => clearInterval(interval);
  }, [isOpen]);

  useEffect(() => { messagesEndRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);

  const handleSend = () => {
    if (!inputText.trim()) return;

    // 🟢 CHANGE 6: Set Thinking to True
    setIsThinking(true);

    setMessages(prev => [...prev, { id: Date.now().toString(), text: inputText, sender: "user", timestamp: new Date() }]);
    commActions.sendMessage(inputText, { questionId: currentQuestionId });
    setInputText("");
    onMessageSent?.(inputText);
  };

  const handleKeyPress = (e: React.KeyboardEvent) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); handleSend(); } };

  const handleMicClick = useCallback(async () => {
    if (!isMicOn) {
      try {
        // Check for existing permission using Permissions API if available
        let permissionGranted = false;
        if (navigator.permissions && (navigator.permissions as any).query) {
          try {
            const status = await navigator.permissions.query({ name: 'microphone' as any });
            if (status.state === 'granted') {
              permissionGranted = true;
            }
          } catch (e) {
            console.warn("Permissions API query failed:", e);
          }
        }

        // Only call getUserMedia if permission not already granted
        if (!permissionGranted) {
          if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
            const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            stream.getTracks().forEach((track) => track.stop());
          }
        }
      } catch (error) {
        console.error("Microphone permission denied or error:", error);
        return;
      }
    }
    setIsMicOn(prev => !prev);
    setInteractionMode(prev => prev === "audio" ? "text" : "audio");
  }, [isMicOn]);

  const handleCameraClick = () => {
    const newCam = !isCameraOn;
    setIsCameraOn(newCam);
    if (newCam) setInteractionMode("video");
  };

  // Resizing logic
  useEffect(() => {
    if (!isResizingWindow && !isResizingSplit) return;

    const handleMouseMove = (e: MouseEvent) => {
      if (isResizingWindow) {
        const anchorX = window.innerWidth - offsets.right;
        const anchorY = window.innerHeight - offsets.bottom;
        const newWidth = Math.max(350, anchorX - e.clientX);
        const newHeight = Math.max(200, anchorY - e.clientY);
        setWindowSize({ width: newWidth, height: newHeight });
      }
      if (isResizingSplit) {
        setSidebarWidth((prev) => Math.max(150, Math.min(600, prev - e.movementX)));
      }
    };

    const handleMouseUp = () => { setIsResizingWindow(false); setIsResizingSplit(false); };

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [isResizingWindow, isResizingSplit, offsets.right, offsets.bottom, isFullScreen, windowSize.width]);

  // --- Render Helpers ---

  const renderUIContent = () => {
    const contentStyle = !isFullScreen
      ? {
        width: isMobile ? MOBILE_WINDOW_WIDTH : windowSize.width,
        height: isMobile ? MOBILE_WINDOW_HEIGHT : windowSize.height
      }
      : { height: '100%', width: '100%' };

    const chatSidebarStyle = {
      width: isMobile
        ? '100%'
        : (isFullScreen ? '320px' : sidebarWidth),
      maxWidth: isCameraOn ? '30%' : '50%',
      minWidth: isMobile ? 'auto' : SIDEBAR_MOBILE_MIN_WIDTH
    };

    return (
      <motion.div
        initial={!isFullScreen ? { opacity: 0, scale: 0.8, y: 20, originY: 1, originX: 1 } : { opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={!isFullScreen ? { opacity: 0, scale: 0.8, y: 20, originY: 1, originX: 1 } : { opacity: 0, scale: 0.95 }}
        transition={{ type: "spring", stiffness: 250, damping: 25 }}
        style={contentStyle}
        className={`bg-cloud-50 shadow-2xl overflow-hidden flex flex-col md:flex-row p-2 gap-2 pointer-events-auto border border-softgray-200
            ${isFullScreen ? 'flex-1 rounded-[1.5rem]' : 'rounded-[2rem] origin-bottom-right'}`}
      >
        {!isFullScreen && !isMobile && (
          <div
            className="absolute top-0 left-0 w-8 h-8 z-50 cursor-nw-resize flex items-center justify-center hover:bg-black/10 rounded-br-xl transition-colors pointer-events-auto"
            onMouseDown={() => setIsResizingWindow(true)}
          >
            <Grip className="w-4 h-4 text-softgray-400 rotate-90" />
          </div>
        )}

        {/* Left Side: Video/Grid */}
        <div
          className={`relative bg-softgray-50 rounded-[1.5rem] overflow-hidden flex flex-col border border-softgray-100 shadow-inner 
            ${isMobile ? 'flex-none' : 'flex-1 h-full'}`}
          style={isMobile ? { height: MOBILE_VIDEO_HEIGHT_PERCENT, minHeight: MOBILE_VIDEO_MIN_HEIGHT } : {}}
        >
          <div className="flex items-center justify-between px-6 py-3 bg-white/50 backdrop-blur-sm border-b border-softgray-100 flex-none">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6"><GenieLamp /></div>
              <span className="font-fredoka font-bold text-blueberry-600 select-none">Univox</span>
            </div>
            <div className="flex items-center gap-2 pointer-events-auto">
              {!isFullScreen && !isMobile && (
                <div onPointerDown={(e) => dragControls.start(e)} className="flex items-center gap-1 bg-softgray-100 rounded-full px-2 py-1 mr-2 cursor-grab active:cursor-grabbing hover:bg-softgray-200 transition-colors">
                  <Move className="w-3 h-3 text-softgray-400" />
                  <span className="text-[10px] text-softgray-500 font-medium">Drag</span>
                </div>
              )}
              <button onClick={() => setIsTheaterMode(!isTheaterMode)} className="p-2 hover:bg-softgray-100 rounded-full transition-colors">
                {isTheaterMode ? <MessageSquare className="w-4 h-4 text-softgray-500" /> : <Tv className="w-4 h-4 text-softgray-500" />}
              </button>
              {isMobile && !isFullScreen && (
                <button onClick={() => setIsOpen(false)} className="p-2 bg-softgray-100 rounded-full"><Minimize2 className="w-4 h-4 text-softgray-600" /></button>
              )}
              {/* ADDED: Explicit disconnect button in window header */}
              <button onClick={handleDisconnect} className="p-2 hover:bg-red-100 rounded-full transition-colors group-hover/close:text-red-500">
                <X className="w-4 h-4 text-softgray-400 group-hover/close:text-red-500" />
              </button>
            </div>
          </div>
          {/* CRITICAL FIX: Added min-h-[200px] to prevent collapse */}
          <div className="flex-1 min-h-[200px] relative w-full">
            <ConferenceGrid
              isMicOn={isMicOn}
              isCameraOn={isCameraOn}
              isAgentSpeaking={isAgentSpeaking}
              isThinking={isThinking} // 🟢 CHANGE 7: Pass isThinking prop
            />
          </div>
        </div>

        {/* Splitter Handle */}
        {!isTheaterMode && !isMobile && (
          <div onMouseDown={() => setIsResizingSplit(true)} className="w-1.5 cursor-col-resize group self-stretch relative transition-colors pointer-events-auto flex-none">
            <div className="absolute inset-y-4 left-1/2 -translate-x-1/2 w-[2px] bg-softgray-200 group-hover:bg-blueberry-400 rounded-full transition-colors" />
          </div>
        )}

        {/* Right Side: Chat Sidebar */}
        {!isTheaterMode && (
          <div
            className={`flex flex-col bg-white rounded-[1.5rem] border border-softgray-200 relative z-40 overflow-hidden shadow-sm ${isMobile ? 'flex-1 min-h-0' : 'h-full'}`}
            style={chatSidebarStyle}
          >
            <div className="hidden md:flex items-center justify-between px-5 py-4 border-b border-softgray-100 bg-white">
              <div className="flex items-center gap-2"><div className="w-8 h-8 p-1"><GenieLamp /></div><div><h3 className="font-fredoka font-bold text-softgray-800 text-sm">Mission Log</h3><p className="text-[10px] text-softgray-400 font-mono uppercase tracking-wider">Online</p></div></div>
              <button onClick={() => setIsFullScreen(!isFullScreen)} className="p-2 hover:bg-softgray-50 rounded-full transition-colors">
                {isFullScreen ? <Minimize className="w-4 h-4 text-softgray-400" /> : <Maximize className="w-4 h-4 text-softgray-400" />}
              </button>
            </div>
            <div className="md:hidden px-4 py-2 bg-softgray-50 border-b border-softgray-100"><span className="text-xs font-bold text-softgray-500 uppercase tracking-wide">Recent Activity</span></div>
            <MessageList messages={messages} messagesEndRef={messagesEndRef} />
          </div>
        )}
      </motion.div>
    );
  };

  const renderControlDeck = () => (
    <div className={`relative flex items-center gap-3 w-full ${!isFullScreen ? 'justify-end' : ''}`}>
      <AnimatePresence>
        {(isOpen || isFullScreen) && (
          <motion.div initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 20 }} className="flex-1 flex items-center gap-3 w-full pointer-events-auto">
            <div className="flex-1 min-w-0">
              <div className="relative bg-white/90 backdrop-blur-xl rounded-full shadow-pop border border-white/40 p-1 flex items-center cursor-text" onPointerDown={(e) => e.stopPropagation()}>
                <input type="text" value={inputText} onChange={(e) => setInputText(e.target.value)} onKeyPress={handleKeyPress} placeholder="Ask the Genie..." className="w-full pl-5 pr-12 py-3 rounded-full bg-softgray-50 border border-transparent focus:bg-white focus:border-blueberry-300 focus:outline-none text-base text-softgray-800 placeholder:text-softgray-400 transition-all shadow-inner" />
                <AnimatePresence>{inputText.trim() && (<motion.button initial={{ scale: 0 }} animate={{ scale: 1 }} exit={{ scale: 0 }} onClick={handleSend} className="absolute right-2 top-2 bottom-2 aspect-square bg-blueberry-600 rounded-full flex items-center justify-center text-white hover:bg-blueberry-700 shadow-md"><Send className="w-4 h-4" /></motion.button>)}</AnimatePresence>
              </div>
            </div>
            <div className="flex-none flex items-center gap-2 bg-white/90 backdrop-blur-xl rounded-full shadow-pop border border-white/40 p-2" onPointerDown={(e) => e.stopPropagation()}>
              <motion.button id="genie-mic-btn" whileTap={{ scale: 0.9 }} onClick={handleMicClick} className={`w-12 h-12 rounded-full flex items-center justify-center transition-all border-2 ${isMicOn ? "bg-lime-500 border-lime-400 text-white shadow-lg shadow-lime-500/30" : "bg-softgray-50 border-softgray-100 text-softgray-500 hover:bg-softgray-100"}`}>{isMicOn ? <Mic className="w-5 h-5" /> : <MicOff className="w-5 h-5" />}</motion.button>
              <motion.button whileTap={{ scale: 0.9 }} onClick={handleCameraClick} className={`w-12 h-12 rounded-full flex items-center justify-center transition-all border-2 ${isCameraOn ? "bg-tangerine-500 border-tangerine-400 text-white shadow-lg shadow-tangerine-500/30" : "bg-softgray-50 border-softgray-100 text-softgray-500 hover:bg-softgray-100"}`}>{isCameraOn ? <Camera className="w-5 h-5" /> : <CameraOff className="w-5 h-5" />}</motion.button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      <motion.div
        // This is the entry point to the whole voice assistant, and it was a bare
        // div: no role, no name, no tab stop. That left it unreachable by keyboard
        // and screen reader, and absent from the accessibility tree entirely - the
        // most important control on the page was the only one assistive tech could
        // not see. It behaves as a button, so it now says so.
        role="button"
        tabIndex={0}
        aria-label="Genie voice assistant"
        aria-expanded={isOpen}
        className={`flex-shrink-0 rounded-full bg-gradient-to-br from-blueberry-600 to-blueberry-500 shadow-pop border-4 border-white flex items-center justify-center hover:shadow-lg pointer-events-auto ${!isFullScreen ? 'cursor-grab active:cursor-grabbing' : 'cursor-pointer'}`}
        style={{ width: isMobile ? GENIE_BUTTON_SIZE_MOBILE : GENIE_BUTTON_SIZE_DESKTOP, height: isMobile ? GENIE_BUTTON_SIZE_MOBILE : GENIE_BUTTON_SIZE_DESKTOP }}
        onPointerDown={(e) => !isFullScreen && dragControls.start(e)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" && e.key !== " ") return;
          e.preventDefault();
          if (!hasConnected) initializeConnection();
          setIsOpen(!isOpen);
        }}
        onClick={() => {
          if (!hasConnected) initializeConnection();
          setIsOpen(!isOpen);
        }}
        animate={shouldWiggle ? { rotate: [0, -15, 15, 0] } : { y: [0, -6, 0] }}
        transition={shouldWiggle ? { duration: 0.5 } : { duration: 2, repeat: Infinity }}
      >
        {isConnecting && !hasConnected ? (
          <div className="w-6 h-6 border-2 border-white border-t-transparent rounded-full animate-spin" />
        ) : (
          <>
            <div className="w-12 h-12 pointer-events-none"><GenieLamp isListening={isMicOn} /></div>
            {!isOpen && !isFullScreen && messages.length > 1 && (<div className="absolute -top-1 -right-1 w-6 h-6 bg-tangerine-500 rounded-full border-2 border-white flex items-center justify-center text-[10px] text-white font-bold shadow-sm">{messages.length}</div>)}
          </>
        )}
      </motion.div>
    </div>
  );

  // STABLE PARENT WRAPPER STRATEGY:
  // Use a single wrapper for both "Button" and "Window" states.
  // This preserves drag state and prevents "Won't Open" bugs.
  return (
    <>
      <div ref={constraintsRef} className="fixed inset-[10px] pointer-events-none z-0" />

      <motion.div
        className="draggable-wrapper fixed z-50 pointer-events-auto"
        drag
        dragControls={dragControls}
        dragConstraints={constraintsRef}
        dragMomentum={false}
        dragElastic={0.05}
        onDragEnd={handleDragEnd}
        // Removed 'layout' to prevent transform bugs during state switch
        style={{
          position: 'fixed',
          right: offsets.right,
          bottom: offsets.bottom,
          touchAction: 'none',
          // If connected (Window mode), wrapper is transparent container
          // If disconnected (Button mode), wrapper contains just the button
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-end',
          gap: '12px',
        }}
      >
        {!hasConnected ? (
          // --- IDLE STATE (BUTTON ONLY) ---
          <motion.div
            id="genie-connect-btn"
            // Same reasoning as the connected-state button below: this is the entry
            // point to the entire voice assistant and it was a bare div, so it had
            // no name, no role and no tab stop - the one control on the page that
            // assistive tech could not reach.
            role="button"
            tabIndex={0}
            aria-label="Start the Genie voice assistant"
            className={`flex-shrink-0 rounded-full bg-gradient-to-br from-blueberry-600 to-blueberry-500 shadow-pop border-4 border-white flex items-center justify-center hover:shadow-lg cursor-grab active:cursor-grabbing`}
            style={{ width: isMobile ? GENIE_BUTTON_SIZE_MOBILE : GENIE_BUTTON_SIZE_DESKTOP, height: isMobile ? GENIE_BUTTON_SIZE_MOBILE : GENIE_BUTTON_SIZE_DESKTOP }}
            onKeyDown={(e) => {
              if (e.key !== "Enter" && e.key !== " ") return;
              e.preventDefault();
              initializeConnection();
              setIsOpen(true);
            }}
            onClick={() => { initializeConnection(); setIsOpen(true); }}
            animate={shouldWiggle ? { rotate: [0, -15, 15, 0] } : { y: [0, -6, 0] }}
            transition={shouldWiggle ? { duration: 0.5 } : { duration: 2, repeat: Infinity }}
          >
            {isConnecting ? (
              <div className="w-6 h-6 border-2 border-white border-t-transparent rounded-full animate-spin" />
            ) : (
              <div className="w-12 h-12 pointer-events-none"><GenieLamp isListening={false} /></div>
            )}
          </motion.div>
        ) : (
          // --- CONNECTED STATE (WINDOW + LIVEKIT) ---
          // LiveKitRoom is mounted ONLY here, preventing mic checks on home page
          <LiveKitRoom
            room={roomRef.current}
            token={token}
            serverUrl={LIVEKIT_CONFIG.wsUrl}
            connect={hasConnected}
            style={{ display: 'contents' }} // Ensure it doesn't break flex layout
          >
            <RoomContent
              isOpen={isOpen}
              isFullScreen={isFullScreen}
              setVoiceStatus={setVoiceStatus}
              setIsAgentSpeaking={setIsAgentSpeaking}
              renderUIContent={renderUIContent}
              renderControlDeck={renderControlDeck}
              dragControls={dragControls}
              offsets={offsets}
              constraintsRef={constraintsRef}
              handleDragEnd={handleDragEnd}
              isCameraOn={isCameraOn}
              isMicOn={isMicOn}
              onDisconnect={handleDisconnect}
              isThinking={isThinking}      // 🟢 CHANGE 8: Pass State
              setIsThinking={setIsThinking} // 🟢 CHANGE 8: Pass Setter
              onAgentChunk={handleAgentChunk} // 🟢 CHANGE 9: Pass Chunk Handler
              onAgentStart={handleAgentStart} // 🟢 CHANGE 10: Pass Start Handler
            />
          </LiveKitRoom>
        )}
      </motion.div>
    </>
  );
};

export default ContextAwareUI;