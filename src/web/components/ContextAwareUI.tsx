"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import ReactDOM from "react-dom";
import { usePathname } from "next/navigation";
import { motion, AnimatePresence, useDragControls } from "framer-motion";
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
  MessageSquare
} from "lucide-react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useLocalParticipant,
  useRoomContext,
  useParticipants,
} from "@livekit/components-react";
import { Room } from "livekit-client";
import { useGenieCommunication, useMobileResponsive, useVideoGridLayout } from "@/hooks";

// Types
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

const MIC_OPEN_DURATION = 10000;
const INITIAL_MESSAGE = "Greetings! 🧞‍♂️ I am your Genie. Rub the lamp (or click the mic) to speak!";

// Genie Button Drag Constants
const GENIE_BUTTON_SIZE = 80;
const GENIE_BUTTON_STORAGE_KEY = "genie-button-position";
// Responsive spacing: 1rem (16px) on mobile, 1.5rem (24px) on md+
const GENIE_BUTTON_SPACING_MOBILE = 16; // bottom-4 right-4
const GENIE_BUTTON_SPACING_DESKTOP = 24; // bottom-6 right-6
const MOBILE_BREAKPOINT = 768; // md breakpoint

const WAKE_WORDS = [
  "start", "hi genie", "genie", "hey genie", "hello genie", "abracadabra"
];

const INTERRUPT_WORDS = ["stop", "wait", "hold on", "quiet", "shut up"];

const LIVEKIT_CONFIG = {
  wsUrl: process.env.NEXT_PUBLIC_LIVEKIT_URL || "ws://localhost:7880",
  tokenUrl: process.env.NEXT_PUBLIC_LIVEKIT_TOKEN_URL || "http://localhost:8080",
};

// --- Helper: Portal Component ---
const Portal = ({ children }: { children: React.ReactNode }) => {
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  if (!mounted) return null;
  return typeof document !== "undefined"
    ? ReactDOM.createPortal(children, document.body)
    : null;
};

// --- Visual Assets ---

const GenieAvatar = ({ isListening, isSpeaking }: { isListening?: boolean; isSpeaking?: boolean }) => (
  <svg viewBox="0 0 100 100" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-full h-full drop-shadow-xl">
    <circle cx="50" cy="50" r="45" fill="url(#genieGlow)" opacity={isSpeaking ? 0.9 : 0.4}>
       {isSpeaking && <animate attributeName="opacity" values="0.4; 0.9; 0.6; 0.9; 0.4" dur="2s" repeatCount="indefinite" />}
    </circle>
    <defs>
      <radialGradient id="genieGlow" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(50 50) rotate(90) scale(45)">
        <stop stopColor="#4F46E5" />
        <stop offset="1" stopColor="#4F46E5" stopOpacity="0" />
      </radialGradient>
    </defs>

    <g>
      {isSpeaking && (
        <animateTransform 
          attributeName="transform" 
          type="rotate" 
          values="0 50 90; 3 50 90; 0 50 90; -3 50 90; 0 50 90" 
          dur="4s" 
          repeatCount="indefinite" 
        />
      )}
      <path d="M20 90 C 20 80, 80 80, 80 90" fill="#4338CA" />
      <path d="M50 85 C 75 85, 85 60, 85 45 C 85 25, 70 10, 50 10 C 30 10, 15 25, 15 45 C 15 60, 25 85, 50 85 Z" fill="#4F46E5" stroke="#312E81" strokeWidth="2" />
      <g>
        <path d="M50 10 C 50 0, 60 0, 60 5" stroke="#312E81" strokeWidth="3" strokeLinecap="round">
           {isSpeaking && <animate attributeName="d" values="M50 10 C 50 0, 60 0, 60 5; M50 10 C 50 -5, 65 -2, 60 8; M50 10 C 50 0, 60 0, 60 5" dur="1.2s" repeatCount="indefinite" />}
        </path>
        <circle cx="60" cy="5" r="3" fill="#FCD34D" />
      </g>
      <g>
        <ellipse cx="38" cy="40" rx="6" ry="8" fill="white" />
        <ellipse cx="62" cy="40" rx="6" ry="8" fill="white" />
        <g>
           <circle cx="38" cy="40" r="2.5" fill="#1E1B4B" />
           <circle cx="62" cy="40" r="2.5" fill="#1E1B4B" />
           {isListening && !isSpeaking && (
             <animateTransform attributeName="transform" type="translate" values="0 0; 2 0; -2 0; 0 0" dur="5s" repeatCount="indefinite" />
           )}
        </g>
        <ellipse cx="38" cy="40" rx="6" ry="0" fill="#4F46E5">
           <animate attributeName="ry" values="0; 8; 0; 0; 0" keyTimes="0; 0.02; 0.04; 0.6; 1" dur="6s" repeatCount="indefinite" />
        </ellipse>
        <ellipse cx="62" cy="40" rx="6" ry="0" fill="#4F46E5">
           <animate attributeName="ry" values="0; 8; 0; 0; 0" keyTimes="0; 0.02; 0.04; 0.6; 1" dur="6s" repeatCount="indefinite" />
        </ellipse>
      </g>
      <g>
         {isSpeaking && (
            <animateTransform attributeName="transform" type="translate" 
              values="0 0; 0 -3; 0 -1; 0 -4; 0 0" 
              keyTimes="0; 0.2; 0.5; 0.7; 1"
              dur="1.5s" 
              repeatCount="indefinite" 
            />
         )}
         <path d={isListening ? "M30 30 Q38 25 46 30" : "M30 28 Q38 22 46 28"} stroke="#1E1B4B" strokeWidth="2.5" strokeLinecap="round" fill="none" />
         <path d={isListening ? "M54 30 Q62 25 70 30" : "M54 28 Q62 22 70 28"} stroke="#1E1B4B" strokeWidth="2.5" strokeLinecap="round" fill="none" />
      </g>
      {isSpeaking ? (
        <g>
          <path fill="#1E1B4B" stroke="#1E1B4B" strokeWidth="1">
            <animate attributeName="d" 
              dur="0.8s" 
              repeatCount="indefinite"
              values="
                M42 65 Q50 65 58 65;
                M40 65 Q50 82 60 65;
                M45 65 Q50 75 55 65;
                M38 65 Q50 70 62 65;
                M40 65 Q50 82 60 65
              "
              keyTimes="0; 0.25; 0.5; 0.75; 1"
            />
          </path>
          <path d="M46 70 Q50 75 54 70" stroke="#F87171" strokeWidth="2" strokeLinecap="round" opacity="0.8">
             <animate attributeName="d" values="M46 70 Q50 75 54 70; M46 75 Q50 80 54 75; M46 70 Q50 75 54 70" dur="0.8s" repeatCount="indefinite" />
          </path>
        </g>
      ) : (
        <path d="M40 60 Q50 68 60 60" stroke="#1E1B4B" strokeWidth="3" strokeLinecap="round" fill="none">
           {isListening && <animate attributeName="d" values="M40 60 Q50 68 60 60; M40 60 Q50 72 60 60; M40 60 Q50 68 60 60" dur="2s" repeatCount="indefinite" />}
        </path>
      )}
      <path d="M50 85 L 53 90 L 47 90 Z" fill="#1E1B4B" />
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
          <circle cx="90" cy="55" r="2" fill="#60A5FA" opacity="0.8">
             <animate attributeName="cy" values="55; 40; 30" dur="2s" repeatCount="indefinite" />
             <animate attributeName="opacity" values="0.8; 0" dur="2s" repeatCount="indefinite" />
          </circle>
          <circle cx="85" cy="50" r="1.5" fill="#60A5FA" opacity="0.6">
             <animate attributeName="cy" values="50; 35; 25" dur="2.5s" repeatCount="indefinite" begin="0.5s" />
             <animate attributeName="opacity" values="0.6; 0" dur="2.5s" repeatCount="indefinite" begin="0.5s" />
          </circle>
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

// --- Logic Components ---

const generateUserIdentity = () => `user-${Math.floor(Math.random() * 10000)}`;

const fetchLiveKitToken = async (roomName: string, username: string, codec: string = "opus"): Promise<string> => {
  const response = await fetch(
    `${LIVEKIT_CONFIG.tokenUrl}/token?room=${roomName}&username=${username}&codec=${codec}`
  );
  if (!response.ok) throw new Error("Failed to fetch token");
  const data = await response.json();
  return data.token;
};

const VoiceSession = ({
  onStatusChange,
  onSpeakingChange,
  onAgentSpeakingChange,
}: {
  onStatusChange?: (status: string) => void;
  onSpeakingChange?: (isSpeaking: boolean) => void;
  onAgentSpeakingChange?: (isSpeaking: boolean) => void;
}) => {
  const [room] = useState(() => new Room());
  const [token, setToken] = useState<string | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);

  useEffect(() => {
    let isMounted = true;
    const connect = async () => {
      setIsConnecting(true);
      onStatusChange?.("Connecting...");
      try {
        const identity = generateUserIdentity();
        const roomName = "univox-room";
        const newToken = await fetchLiveKitToken(roomName, identity);
        if (!isMounted) return;
        setToken(newToken);
        await room.connect(LIVEKIT_CONFIG.wsUrl, newToken);
        if (isMounted) {
          setIsConnecting(false);
          onStatusChange?.("Connected");
        }
      } catch (error) {
        if (isMounted) {
          setIsConnecting(false);
          const msg = error instanceof Error ? error.message : "Connection failed";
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

  if (!token) return null;

  return (
    <LiveKitRoom room={room} token={token} serverUrl={LIVEKIT_CONFIG.wsUrl} connect={true}>
      <RoomAudioRenderer />
      <LiveKitVoiceControls
        onStatusChange={onStatusChange}
        onSpeakingChange={onSpeakingChange}
        onAgentSpeakingChange={onAgentSpeakingChange}
      />
    </LiveKitRoom>
  );
};

const LiveKitVoiceControls = ({
  onStatusChange,
  onSpeakingChange,
  onAgentSpeakingChange,
}: {
  onStatusChange?: (status: string) => void;
  onSpeakingChange?: (isSpeaking: boolean) => void;
  onAgentSpeakingChange?: (isSpeaking: boolean) => void;
}) => {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const room = useRoomContext();
  const participants = useParticipants();
  const [isSystemArmed, setIsSystemArmed] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Initializing...");
  const [isChrome, setIsChrome] = useState(false);
  const recognitionRef = useRef<any>(null);
  const micTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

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
      if (localParticipant.isMicrophoneEnabled === isOpen && !isOpen) return;
      try {
        await localParticipant.setMicrophoneEnabled(isOpen);
      } catch (e) {
        console.error(e);
      }
    },
    [localParticipant]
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

      const interruptWord = INTERRUPT_WORDS.find((w) => transcript.includes(w));
      if (interruptWord) {
        triggerBargeIn();
        return;
      }

      if (localParticipant?.isMicrophoneEnabled) {
        resetAutoCloseTimer();
      } else {
        const wakeWord = WAKE_WORDS.find((w) => transcript.includes(w));
        if (wakeWord) {
          setStatusMessage(`Detected "${wakeWord}"`);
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
    };
  }, [isChrome, isSystemArmed, setGateState, localParticipant, resetAutoCloseTimer, triggerBargeIn]);

  return (
    <div className="hidden">
      <button id="livekit-mic-toggle" onClick={toggleMic} />
      <button id="livekit-barge-in" onClick={triggerBargeIn} />
    </div>
  );
};

// --- UI Sub-Components ---

// Inner component that has access to LiveKit Room context
// MUST be defined outside ContextAwareUI to prevent infinite re-renders
const RoomContent = ({
  isOpen,
  isFullScreen,
  setVoiceStatus,
  setIsAgentSpeaking,
  renderUIContent,
  renderControlDeck,
  dragControls,
}: {
  isOpen: boolean;
  isFullScreen: boolean;
  setVoiceStatus: (status: string) => void;
  setIsAgentSpeaking: (speaking: boolean) => void;
  renderUIContent: () => React.ReactNode;
  renderControlDeck: () => React.ReactNode;
  dragControls: ReturnType<typeof useDragControls>;
}) => {
  return (
    <>
      <RoomAudioRenderer />
      <LiveKitVoiceControls 
        onStatusChange={setVoiceStatus} 
        onAgentSpeakingChange={setIsAgentSpeaking} 
      />
      <motion.div
        drag={!isFullScreen}
        dragListener={false}
        dragControls={dragControls}
        dragMomentum={false}
        className="fixed z-50 bottom-4 right-4 md:bottom-6 md:right-6 flex flex-col items-end gap-3"
      >
        {!isFullScreen && (
          <>
            {isOpen && renderUIContent()}
            {renderControlDeck()}
          </>
        )}
      </motion.div>
      {isFullScreen && (
        <Portal>
          <div className="fixed inset-0 z-[100] pointer-events-none">
            {renderUIContent()}
            {renderControlDeck()}
          </div>
        </Portal>
      )}
    </>
  );
};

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
          className={`max-w-[85%] px-4 py-2.5 text-[14px] leading-relaxed font-inter ${
            msg.sender === "user"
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

const ConferenceGrid = ({
  isMicOn,
  isCameraOn,
  isAgentSpeaking,
  isTheaterMode,
  isFullScreen,
  toggleTheaterMode,
  toggleFullScreen
}: {
  isMicOn: boolean;
  isCameraOn: boolean;
  isAgentSpeaking: boolean;
  isTheaterMode: boolean;
  isFullScreen: boolean;
  toggleTheaterMode: () => void;
  toggleFullScreen: () => void;
}) => {
  const { layout, participantTiles, gridStyles } = useVideoGridLayout();
  const participants = useParticipants();
  const { localParticipant } = useLocalParticipant();

  const tileVariants = {
    hidden: { opacity: 0, scale: 0.9 },
    visible: { opacity: 1, scale: 1 },
  };

  // Render participant tile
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
        className={`relative rounded-[24px] overflow-hidden border-2 transition-all duration-300 ${
          isSpeaking
            ? 'border-lime-400 shadow-[0_0_20px_rgba(132,204,22,0.5)]'
            : 'border-softgray-700'
        } ${
          isAgent
            ? 'bg-gradient-to-br from-blueberry-600 to-blueberry-800'
            : 'bg-softgray-800'
        }`}
      >
        {isLocal ? (
          // Local participant (You)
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
          // Agent (Genie)
          <div className="absolute inset-0 flex flex-col items-center justify-center p-4">
            <div className="w-28 h-28 relative">
              <GenieAvatar isSpeaking={isAgentSpeaking} isListening={isMicOn} />
            </div>
            <div className="mt-2 flex items-center gap-2 bg-black/20 backdrop-blur-md px-3 py-1 rounded-full">
              <span className="text-white text-xs font-bold tracking-wide">GENIE AI</span>
              {isAgentSpeaking && <AudioVisualizer active={true} />}
            </div>
          </div>
        ) : (
          // Other remote participant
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

  return (
    <div className="w-full h-full p-2 overflow-hidden">
      {participants.length === 0 ? (
        // Waiting for agent
        <div className="w-full h-full flex flex-col items-center justify-center">
          <div className="w-12 h-12 border-2 border-blueberry-500 border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-softgray-500 animate-pulse">Waiting for Agent to join...</p>
        </div>
      ) : (
        <div style={gridStyles}>
          {participantTiles.map((tile, index) => renderParticipantTile(tile, index))}
        </div>
      )}
    </div>
  );
};

// --- Main Component ---

export const ContextAwareUI: React.FC<ContextAwareUIProps> = ({
  currentQuestionId,
  currentQuestionText,
  hint,
  onMessageSent,
  onModeChange,
}) => {
  // Route detection for context-awareness
  const pathname = usePathname();
  const [currentRoute, setCurrentRoute] = useState<string>("");
  
  const [isOpen, setIsOpen] = useState(false);
  const [interactionMode, setInteractionMode] = useState<InteractionMode>("text");
  const [messages, setMessages] = useState<Message[]>([
    { id: "init", text: INITIAL_MESSAGE, sender: "bot", timestamp: new Date() }
  ]);
  const [inputText, setInputText] = useState("");
  const [shouldWiggle, setShouldWiggle] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState("Ready");
  const [isAgentSpeaking, setIsAgentSpeaking] = useState(false);
  const [isMicOn, setIsMicOn] = useState(false);
  const [isCameraOn, setIsCameraOn] = useState(false);
  
  const [windowSize, setWindowSize] = useState({ width: 765, height: 510 }); // Reduced by ~15% from 900x600
  const [isFullScreen, setIsFullScreen] = useState(false);
  const [isTheaterMode, setIsTheaterMode] = useState(false); 
  const [sidebarWidth, setSidebarWidth] = useState(340);
  
  const [isResizingWindow, setIsResizingWindow] = useState(false);
  const [isResizingSplit, setIsResizingSplit] = useState(false);

  // --- Genie Button Drag State ---
  // Helper function to calculate default position based on viewport size
  const getDefaultGeniePosition = useCallback(() => {
    if (typeof window === 'undefined') return { x: 0, y: 0 };
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const spacing = viewportWidth < MOBILE_BREAKPOINT ? GENIE_BUTTON_SPACING_MOBILE : GENIE_BUTTON_SPACING_DESKTOP;
    
    // Calculate position: bottom-right corner with responsive spacing
    const x = viewportWidth - GENIE_BUTTON_SIZE - spacing;
    const y = viewportHeight - GENIE_BUTTON_SIZE - spacing;
    
    // Return as percentages for responsive behavior
    return {
      x: x / viewportWidth,
      y: y / viewportHeight
    };
  }, []);
  
  // Initialize with approximate bottom-right position to prevent flash of wrong position
  // The useEffect will calculate and set the precise position on mount
  const [geniePosition, setGeniePosition] = useState<{ x: number; y: number }>({ x: 0.9, y: 0.9 });
  const [isDragging, setIsDragging] = useState(false);
  const [hasDragged, setHasDragged] = useState(false);
  const genieButtonRef = useRef<HTMLDivElement>(null);
  const dragStartPos = useRef<{ x: number; y: number } | null>(null);
  const lastDragTime = useRef<number>(0);
  const isInitialMount = useRef(true);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const dragControls = useDragControls();
  const roomRef = useRef<Room | null>(null);

  // Mobile responsive hook
  const { isMobile, getResponsiveWindowStyles } = useMobileResponsive();
  
  // --- Genie Button Position Persistence ---
  // Load position from localStorage on mount, clear on hard refresh
  useEffect(() => {
    if (typeof window === 'undefined') return;
    
    // Check if this is a hard refresh (navigation type)
    // Use performance.navigation or PerformanceNavigationTiming
    const isHardRefresh = typeof performance !== 'undefined' &&
      performance.getEntriesByType('navigation').length > 0 &&
      (performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming)?.type === 'reload';
    
    if (isHardRefresh) {
      // Clear stored position on hard refresh
      localStorage.removeItem(GENIE_BUTTON_STORAGE_KEY);
      const defaultPos = getDefaultGeniePosition();
      setGeniePosition(defaultPos);
      console.log('[ContextAwareUI] Hard refresh detected, reset genie position to default:', defaultPos);
    } else {
      // Try to load saved position
      const savedPosition = localStorage.getItem(GENIE_BUTTON_STORAGE_KEY);
      if (savedPosition) {
        try {
          const parsed = JSON.parse(savedPosition);
          // Validate the position is within bounds
          if (typeof parsed.x === 'number' && typeof parsed.y === 'number' &&
              parsed.x >= 0 && parsed.x <= 1 && parsed.y >= 0 && parsed.y <= 1) {
            setGeniePosition(parsed);
            console.log('[ContextAwareUI] Loaded genie position from localStorage:', parsed);
          } else {
            // Invalid saved position, use default
            setGeniePosition(getDefaultGeniePosition());
          }
        } catch (e) {
          console.warn('[ContextAwareUI] Failed to parse saved position:', e);
          setGeniePosition(getDefaultGeniePosition());
        }
      } else {
        // No saved position, use default
        const defaultPos = getDefaultGeniePosition();
        setGeniePosition(defaultPos);
        console.log('[ContextAwareUI] No saved position, using default:', defaultPos);
      }
    }
    
    isInitialMount.current = false;
  }, [getDefaultGeniePosition]);
  
  // Save position to localStorage when it changes
  useEffect(() => {
    if (isInitialMount.current || typeof window === 'undefined') return;
    localStorage.setItem(GENIE_BUTTON_STORAGE_KEY, JSON.stringify(geniePosition));
  }, [geniePosition]);
  
  // Handle window resize - recalculate position to stay within bounds
  useEffect(() => {
    const handleResize = () => {
      // Position is percentage-based, so it automatically adjusts
      // Just ensure it stays within bounds
      setGeniePosition(prev => ({
        x: Math.min(1, Math.max(0, prev.x)),
        y: Math.min(1, Math.max(0, prev.y))
      }));
    };
    
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);
  
  // Track route changes for context-aware behavior
  useEffect(() => {
    if (pathname) {
      setCurrentRoute(pathname);
      console.log('[ContextAwareUI] Route changed to:', pathname);
      
      // Optional: Add contextual message when route changes
      // You can customize this based on the route
      const routeContext: Record<string, string> = {
        '/': 'Home',
        '/appointment': 'Appointment Booking',
        '/profile': 'Profile',
        '/call': 'Call',
      };
      
      // Check if it's a quiz page
      if (pathname.startsWith('/quiz/')) {
        console.log('[ContextAwareUI] Quiz page detected');
      }
    }
  }, [pathname]);

  // Token state for LiveKit connection
  const [token, setToken] = useState<string | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [hasConnected, setHasConnected] = useState(false); // Track if user initiated connection
  
  // Fetch token and connect ONLY when user opens the chat (not on mount)
  // This prevents automatic connection attempts before user interaction
  const initializeConnection = useCallback(async () => {
    if (hasConnected || token) return; // Already connected or connecting
    
    setIsConnecting(true);
    try {
      const username = generateUserIdentity();
      const roomName = "univox-room";
      const newToken = await fetchLiveKitToken(roomName, username, "opus");
      setToken(newToken);
      // Initialize room ref
      if (!roomRef.current) {
        roomRef.current = new Room();
      }
      setHasConnected(true);
      console.log('[ContextAwareUI] Token fetched, connection ready');
    } catch (error) {
      console.error("Failed to fetch LiveKit token:", error);
    } finally {
      setIsConnecting(false);
    }
  }, [hasConnected, token]);
  
  // Connect to LiveKit after token is available and user has initiated connection
  useEffect(() => {
    if (token && hasConnected && roomRef.current) {
      console.log('[ContextAwareUI] Token available, connecting to LiveKit...');
      // The LiveKitRoom component will handle the connection when token is provided
    }
  }, [token, hasConnected]);

  const { state: commState, actions: commActions } = useGenieCommunication({
    liveKitUrl: LIVEKIT_CONFIG.wsUrl,
    token: token || "",
    roomName: "univox-room",
    wakeWords: WAKE_WORDS,
    interruptWords: INTERRUPT_WORDS,
    // Pass existing room to prevent duplicate connections
    existingRoom: roomRef.current,
    onAgentMessage: (text) => {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now().toString(),
          text,
          sender: "bot",
          timestamp: new Date(),
        },
      ]);
    },
    onUserMessage: (text) => {
      // Handle user voice transcription from STT
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now().toString(),
          text,
          sender: "user",
          timestamp: new Date(),
        },
      ]);
    },
    onConnectionStateChange: (status) => {
      const statusMap: Record<string, string> = {
        connected: "Connected",
        reconnecting: "Reconnecting...",
        disconnected: "Disconnected",
        error: "Connection Error",
      };
      setVoiceStatus(statusMap[status] || status);
    },
  });

  useEffect(() => {
    onModeChange?.(interactionMode);
  }, [interactionMode, onModeChange]);

  useEffect(() => {
    if (isOpen) return;
    const interval = setInterval(() => {
      setShouldWiggle(true);
      setTimeout(() => setShouldWiggle(false), 2000);
    }, 10000);
    return () => clearInterval(interval);
  }, [isOpen]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleSend = () => {
    if (!inputText.trim()) return;
    
    // Add to local UI immediately for feedback
    const userMsg: Message = {
      id: Date.now().toString(),
      text: inputText,
      sender: "user",
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, userMsg]);
    
    // Send via communication layer
    commActions.sendMessage(inputText, {
      questionId: currentQuestionId,
    });
    
    setInputText("");
    onMessageSent?.(inputText);
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleMicClick = useCallback(async () => {
    await commActions.toggleMicrophone();
    setIsMicOn((prev) => !prev);
    setInteractionMode((prev) => (prev === "audio" ? "text" : "audio"));
  }, [commActions]);

  const handleCameraClick = () => {
    const newCamState = !isCameraOn;
    setIsCameraOn(newCamState);
    if (newCamState) setInteractionMode("video");
  };

  const handleExpand = () => setIsOpen(true);
  const handleCollapse = () => setIsOpen(false);
  const toggleFullScreen = () => setIsFullScreen(!isFullScreen);
  const toggleTheaterMode = () => setIsTheaterMode(!isTheaterMode);

  // --- Genie Button Drag Handlers ---
  const handleGeniePointerDown = (e: React.PointerEvent) => {
    // Only start drag on left mouse button or touch
    if (e.button !== 0 && e.pointerType !== 'touch') return;
    
    e.preventDefault();
    e.stopPropagation();
    
    // Prevent text selection while dragging
    document.body.style.userSelect = 'none';
    document.body.style.webkitUserSelect = 'none';
    
    // Capture pointer for reliable move/end events
    if (genieButtonRef.current) {
      genieButtonRef.current.setPointerCapture(e.pointerId);
    }
    
    dragStartPos.current = { x: e.clientX, y: e.clientY };
    lastDragTime.current = Date.now();
    setIsDragging(true);
    setHasDragged(false);
  };

  const handleGeniePointerMove = useCallback((e: PointerEvent) => {
    if (!isDragging || !dragStartPos.current) return;
    
    const deltaX = e.clientX - dragStartPos.current.x;
    const deltaY = e.clientY - dragStartPos.current.y;
    const distance = Math.hypot(deltaX, deltaY);
    
    // Mark as dragged if moved more than 5px
    if (distance > 5) {
      setHasDragged(true);
    }
    
    // Calculate new position as percentage of viewport
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    
    // Convert current position to pixels, add delta, then back to percentage
    const currentX = geniePosition.x * viewportWidth;
    const currentY = geniePosition.y * viewportHeight;
    
    const newX = currentX + deltaX;
    const newY = currentY + deltaY;
    
    // Constrain within viewport boundaries (accounting for button size)
    const margin = 10; // 10px margin from edges
    const constrainedX = Math.max(margin, Math.min(viewportWidth - GENIE_BUTTON_SIZE - margin, newX));
    const constrainedY = Math.max(margin, Math.min(viewportHeight - GENIE_BUTTON_SIZE - margin, newY));
    
    // Convert to percentage
    const newPercentX = constrainedX / viewportWidth;
    const newPercentY = constrainedY / viewportHeight;
    
    setGeniePosition({ x: newPercentX, y: newPercentY });
    
    // Update drag start position for next delta calculation
    dragStartPos.current = { x: e.clientX, y: e.clientY };
  }, [isDragging, geniePosition]);

  const handleGeniePointerUp = useCallback((e: PointerEvent) => {
    if (!isDragging) return;
    
    // Restore text selection
    document.body.style.userSelect = '';
    document.body.style.webkitUserSelect = '';
    
    // Release pointer capture
    if (genieButtonRef.current) {
      try {
        genieButtonRef.current.releasePointerCapture(e.pointerId);
      } catch (err) {
        // Ignore if already released
      }
    }
    
    setIsDragging(false);
    dragStartPos.current = null;
    
    // If we dragged, prevent the click event from firing
    if (hasDragged) {
      // Reset hasDragged after a short delay to allow click event to be processed
      setTimeout(() => setHasDragged(false), 100);
    }
  }, [isDragging, hasDragged]);

  // Set up pointer move and up listeners when dragging
  useEffect(() => {
    if (!isDragging) return;
    
    window.addEventListener('pointermove', handleGeniePointerMove);
    window.addEventListener('pointerup', handleGeniePointerUp);
    window.addEventListener('pointercancel', handleGeniePointerUp);
    
    return () => {
      window.removeEventListener('pointermove', handleGeniePointerMove);
      window.removeEventListener('pointerup', handleGeniePointerUp);
      window.removeEventListener('pointercancel', handleGeniePointerUp);
    };
  }, [isDragging, handleGeniePointerMove, handleGeniePointerUp]);

  const handleGenieClick = (e: React.MouseEvent) => {
    // Prevent click if we just dragged
    if (hasDragged || isDragging) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    
    // Also check time since last drag to prevent accidental clicks
    const timeSinceDrag = Date.now() - lastDragTime.current;
    if (timeSinceDrag < 100 && hasDragged) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    
    if (isFullScreen) {
      setIsFullScreen(false);
    } else {
      // Initialize connection when user opens the chat
      if (!hasConnected) {
        initializeConnection();
      }
      setIsOpen(!isOpen);
    }
  };

  // Calculate genie button position in pixels
  const getGenieButtonStyle = useCallback(() => {
    if (typeof window === 'undefined') return {};
    
    const x = geniePosition.x * window.innerWidth;
    const y = geniePosition.y * window.innerHeight;
    
    return {
      position: 'fixed' as const,
      left: `${x}px`,
      top: `${y}px`,
      zIndex: isDragging ? 9999 : 50,
      transition: isDragging ? 'none' : 'transform 0.2s ease-out, box-shadow 0.2s ease-out',
      userSelect: 'none' as const,
      WebkitUserSelect: 'none' as const,
      touchAction: 'none' as const,
    };
  }, [geniePosition, isDragging]);

  const handleResizeWindowStart = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsResizingWindow(true);
  };

  const handleSplitStart = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsResizingSplit(true);
  };

  useEffect(() => {
    if (!isResizingWindow && !isResizingSplit) return;

    const handleMouseMove = (e: MouseEvent) => {
      if (isResizingWindow) {
        const anchorX = window.innerWidth - 24;
        const anchorY = window.innerHeight - 24;
        const newWidth = Math.max(500, anchorX - e.clientX);
        const newHeight = Math.max(300, anchorY - e.clientY);
        setWindowSize({ width: newWidth, height: newHeight });
      }

      if (isResizingSplit) {
        setSidebarWidth((prev) => Math.max(250, Math.min(600, prev - e.movementX)));
      }
    };

    const handleMouseUp = () => {
      setIsResizingWindow(false);
      setIsResizingSplit(false);
    };

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [isResizingWindow, isResizingSplit]);

  const renderUIContent = () => (
    <motion.div
      initial={{ opacity: 0, scale: 0.8, y: 20, originY: 1 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.8, y: 20 }}
      transition={{ type: "spring", stiffness: 250, damping: 25 }}
      style={isFullScreen ? { position: 'fixed', inset: 0, width: '100vw', height: '100vh', zIndex: 100, borderRadius: 0 } : { width: windowSize.width, height: windowSize.height }}
      className={`bg-cloud-50 shadow-2xl overflow-hidden flex flex-col md:flex-row p-2 gap-2 pointer-events-auto ${!isFullScreen && "absolute bottom-[110%] right-0 border-0 md:border-2 md:border-softgray-100 rounded-none md:rounded-[2rem] origin-bottom-right"}`}
    >
      {!isFullScreen && (
        <div onMouseDown={handleResizeWindowStart} className="absolute top-0 left-0 w-8 h-8 z-50 cursor-nw-resize flex items-center justify-center hover:bg-black/10 rounded-br-xl transition-colors pointer-events-auto">
           <Grip className="w-4 h-4 text-softgray-400 rotate-90" />
        </div>
      )}

      <div className="relative flex-1 bg-softgray-50 rounded-[1.5rem] overflow-hidden flex flex-col h-[55%] md:h-full w-full border border-softgray-100 shadow-inner">
         <div onPointerDown={(e) => !isFullScreen && dragControls.start(e)} className={`hidden md:flex items-center justify-between px-6 py-3 bg-white/50 backdrop-blur-sm border-b border-softgray-100 ${!isFullScreen && "cursor-move"}`}>
            <div className="flex items-center gap-2">
               <div className="w-6 h-6"><GenieLamp /></div>
               <span className="font-fredoka font-bold text-blueberry-600 select-none">Univox</span>
            </div>
            <div className="flex items-center gap-2 pointer-events-auto">
               {!isFullScreen && (
                <div 
                  onPointerDown={(e) => dragControls.start(e)} 
                  className="flex items-center gap-1 bg-softgray-100 rounded-full px-2 py-1 mr-2 cursor-grab active:cursor-grabbing hover:bg-softgray-200 transition-colors"
                >
                   <Move className="w-3 h-3 text-softgray-400" />
                   <span className="text-[10px] text-softgray-500 font-medium">Drag</span>
                </div>
               )}
               <button onClick={toggleTheaterMode} className="p-2 hover:bg-softgray-100 rounded-full transition-colors" title={isTheaterMode ? "Show Chat" : "Theater Mode"}>
                {isTheaterMode ? <MessageSquare className="w-4 h-4 text-softgray-500" /> : <Tv className="w-4 h-4 text-softgray-500" />}
              </button>
            </div>
         </div>
         <div className="md:hidden flex items-center justify-between px-4 py-3 bg-white border-b border-softgray-100">
            <div className="flex items-center gap-2"><div className="w-6 h-6"><GenieLamp /></div><span className="font-fredoka font-bold text-blueberry-600">Univox</span></div>
            <button onClick={handleCollapse} className="p-2 bg-softgray-100 rounded-full"><Minimize2 className="w-4 h-4 text-softgray-600" /></button>
         </div>
          <ConferenceGrid 
            isMicOn={isMicOn} 
            isCameraOn={isCameraOn} 
            isAgentSpeaking={isAgentSpeaking}
            isTheaterMode={isTheaterMode}
            isFullScreen={isFullScreen}
            toggleTheaterMode={toggleTheaterMode}
            toggleFullScreen={toggleFullScreen}
          />
      </div>

      {!isTheaterMode && (
        <div onMouseDown={handleSplitStart} className="hidden md:block w-1.5 cursor-col-resize group self-stretch relative transition-colors pointer-events-auto">
          <div className="absolute inset-y-4 left-1/2 -translate-x-1/2 w-[2px] bg-softgray-200 group-hover:bg-blueberry-400 rounded-full transition-colors" />
        </div>
      )}

      {!isTheaterMode && (
        <div className="flex flex-col h-[45%] md:h-full w-full bg-white rounded-[1.5rem] border border-softgray-200 relative z-40 overflow-hidden shadow-sm" style={{ width: window.innerWidth > 768 ? sidebarWidth : '100%' }}>
           <div className="hidden md:flex items-center justify-between px-5 py-4 border-b border-softgray-100 bg-white">
             <div className="flex items-center gap-2"><div className="w-8 h-8 p-1"><GenieLamp /></div><div><h3 className="font-fredoka font-bold text-softgray-800 text-sm">Mission Log</h3><p className="text-[10px] text-softgray-400 font-mono uppercase tracking-wider">Online</p></div></div>
             <button onClick={toggleFullScreen} className="p-2 hover:bg-softgray-50 rounded-full transition-colors">
                {isFullScreen ? <Minimize className="w-4 h-4 text-softgray-400" /> : <Maximize className="w-4 h-4 text-softgray-400" />}
             </button>
           </div>
           <div className="md:hidden px-4 py-2 bg-softgray-50 border-b border-softgray-100"><span className="text-xs font-bold text-softgray-500 uppercase tracking-wide">Recent Activity</span></div>
           <MessageList messages={messages} messagesEndRef={messagesEndRef} />
        </div>
      )}
    </motion.div>
  );

  const renderControlDeck = () => (
    <div className={`relative pointer-events-auto flex items-center gap-3 ${!isFullScreen && "cursor-move"}`} style={isFullScreen ? { position: 'fixed', bottom: '2rem', left: '50%', transform: 'translateX(-50%)', width: '90%', maxWidth: '800px', zIndex: 110 } : { width: isOpen ? windowSize.width : 'auto' }}>
      <AnimatePresence>
        {isOpen && (
          <motion.div initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 20 }} className="flex-1 flex items-center gap-3 w-full">
              <div className="flex-1 min-w-0">
                <div className="relative bg-white/90 backdrop-blur-xl rounded-full shadow-pop border border-white/40 p-1 flex items-center cursor-text" onPointerDown={(e) => e.stopPropagation()}>
                   <input type="text" value={inputText} onChange={(e) => setInputText(e.target.value)} onKeyPress={handleKeyPress} placeholder="Ask the Genie..." className="w-full pl-5 pr-12 py-3 rounded-full bg-softgray-50 border border-transparent focus:bg-white focus:border-blueberry-300 focus:outline-none text-base text-softgray-800 placeholder:text-softgray-400 transition-all shadow-inner" />
                   <AnimatePresence>{inputText.trim() && (<motion.button initial={{ scale: 0 }} animate={{ scale: 1 }} exit={{ scale: 0 }} onClick={handleSend} className="absolute right-2 top-2 bottom-2 aspect-square bg-blueberry-600 rounded-full flex items-center justify-center text-white hover:bg-blueberry-700 shadow-md"><Send className="w-4 h-4" /></motion.button>)}</AnimatePresence>
                </div>
              </div>
              <div className="flex-none flex items-center gap-2 bg-white/90 backdrop-blur-xl rounded-full shadow-pop border border-white/40 p-2" onPointerDown={(e) => e.stopPropagation()}>
                <motion.button whileTap={{ scale: 0.9 }} onClick={handleMicClick} className={`w-12 h-12 rounded-full flex items-center justify-center transition-all border-2 ${isMicOn ? "bg-lime-500 border-lime-400 text-white shadow-lg shadow-lime-500/30" : "bg-softgray-50 border-softgray-100 text-softgray-500 hover:bg-softgray-100"}`}>{isMicOn ? <Mic className="w-5 h-5" /> : <MicOff className="w-5 h-5" />}</motion.button>
                <motion.button whileTap={{ scale: 0.9 }} onClick={handleCameraClick} className={`w-12 h-12 rounded-full flex items-center justify-center transition-all border-2 ${isCameraOn ? "bg-tangerine-500 border-tangerine-400 text-white shadow-lg shadow-tangerine-500/30" : "bg-softgray-50 border-softgray-100 text-softgray-500 hover:bg-softgray-100"}`}>{isCameraOn ? <Camera className="w-5 h-5" /> : <CameraOff className="w-5 h-5" />}</motion.button>
              </div>
          </motion.div>
        )}
      </AnimatePresence>
      <motion.div
        ref={genieButtonRef}
        onClick={handleGenieClick}
        onPointerDown={handleGeniePointerDown}
        animate={shouldWiggle ? { rotate: [0, -15, 15, 0] } : isDragging ? { scale: 1.1, opacity: 0.9 } : { y: [0, -6, 0], scale: 1 }}
        transition={isDragging ? { duration: 0.15, ease: 'easeOut' } : { y: { duration: 2, repeat: Infinity }, scale: { duration: 0.2 } }}
        className={`relative w-[80px] h-[80px] rounded-full bg-gradient-to-br from-blueberry-600 to-blueberry-500 shadow-pop border-4 border-white flex items-center justify-center flex-shrink-0 ${isDragging ? 'cursor-grabbing shadow-2xl shadow-blueberry-500/50' : 'cursor-grab hover:shadow-lg'}`}
        style={{ willChange: isDragging ? 'transform' : 'auto' }}
      >
         <div className="w-12 h-12 pointer-events-none"><GenieLamp isListening={isMicOn} /></div>
         {!isOpen && messages.length > 1 && (<div className="absolute -top-1 -right-1 w-6 h-6 bg-tangerine-500 rounded-full border-2 border-white flex items-center justify-center text-[10px] text-white font-bold shadow-sm">{messages.length}</div>)}
      </motion.div>
    </div>
  );

  // Show loading state while connecting (after user clicks)
  if (isConnecting && hasConnected) {
    const buttonStyle = getGenieButtonStyle();
    return (
      <div style={buttonStyle} className="w-[80px] h-[80px] rounded-full bg-gradient-to-br from-blueberry-600 to-blueberry-500 shadow-pop border-4 border-white flex items-center justify-center cursor-wait">
        <div className="w-6 h-6 border-2 border-white border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  // Show Genie lamp button (always visible, even without token)
  // Connection is deferred until user clicks to open
  if (!token || !roomRef.current) {
    const buttonStyle = getGenieButtonStyle();
    return (
      <motion.div
        ref={genieButtonRef}
        style={buttonStyle}
        animate={isDragging ? { scale: 1.1, opacity: 0.9 } : { y: [0, -6, 0] }}
        transition={isDragging ? { duration: 0.15, ease: 'easeOut' } : { duration: 2, repeat: Infinity }}
        className={`w-[80px] h-[80px] rounded-full bg-gradient-to-br from-blueberry-600 to-blueberry-500 shadow-pop border-4 border-white flex items-center justify-center ${isDragging ? 'cursor-grabbing shadow-2xl shadow-blueberry-500/50' : 'cursor-grab hover:shadow-lg'}`}
        onPointerDown={handleGeniePointerDown}
        onClick={(e) => {
          // Prevent click if we just dragged
          if (hasDragged || isDragging) {
            e.preventDefault();
            e.stopPropagation();
            return;
          }
          // Initialize connection when user clicks
          initializeConnection();
          setIsOpen(true);
        }}
      >
        <div className="w-12 h-12 pointer-events-none">
          <GenieLamp />
        </div>
      </motion.div>
    );
  }

  return (
    <LiveKitRoom
      room={roomRef.current}
      token={token}
      serverUrl={LIVEKIT_CONFIG.wsUrl}
      connect={hasConnected} // Only connect when user has initiated
    >
      <RoomContent
        isOpen={isOpen}
        isFullScreen={isFullScreen}
        setVoiceStatus={setVoiceStatus}
        setIsAgentSpeaking={setIsAgentSpeaking}
        renderUIContent={renderUIContent}
        renderControlDeck={renderControlDeck}
        dragControls={dragControls}
      />
    </LiveKitRoom>
  );
};

export default ContextAwareUI;
