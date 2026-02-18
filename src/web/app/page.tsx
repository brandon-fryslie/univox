"use client";

/**
 * Univox Web Client - Wake-to-Talk Edition
 * ========================================
 * * Architecture:
 * 1. STANDBY: Mic is muted (Gate Closed). Browser listens locally for wake words.
 * 2. WAKE: User says "Hey Univox" -> Browser un-mutes Mic (Gate Open).
 * 3. STREAM: Audio flows to Agent.
 * 4. COOLDOWN: If silence for 10s, Mic re-mutes (Gate Closed).
 */

/// <reference path="../types/speech.d.ts" />

import { useEffect, useState, useCallback, useRef } from "react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useParticipants,
  ConnectionStateToast,
  useLocalParticipant,
  useRoomContext,
} from "@livekit/components-react";
import { Room, LocalTrackPublication } from "livekit-client";
import "@livekit/components-styles";

// =============================================================================
// Configuration
// =============================================================================

// Words that TRIGGER the microphone to open
const WAKE_WORDS = ["start", "hi dude", "hey dude", "hello dude", "wake up", 
  "hi genie", "genie", "hey genie", "hello genie"] as const;

// How long (in ms) to keep the connection open after the last detected speech
const MIC_OPEN_DURATION = 10000; 

// Available audio codecs for TTS/STT
const AUDIO_CODECS = [
  { value: "opus", label: "Opus (Compressed)", description: "Lower bandwidth, good quality" },
  { value: "pcm", label: "PCM (Uncompressed)", description: "Higher bandwidth, best quality" },
] as const;

// =============================================================================
// Main Component
// =============================================================================

export default function Home() {
  const [token, setToken] = useState<string>("");
  const [isMounted, setIsMounted] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedCodec, setSelectedCodec] = useState<string>("opus");

  useEffect(() => {
    setIsMounted(true);
  }, []);

  const handleConnect = useCallback(async () => {
    setIsLoading(true);
    try {
      const username = `user-${Math.floor(Math.random() * 1000)}`;
      // ⚠️ CHANGE THIS IP to your specific backend IP
      const hostIp = "192.168.1.245"; 
      
      const resp = await fetch(
        `http://${hostIp}:8080/token?room=univox-room&username=${username}&codec=${selectedCodec}`
      );
      if (!resp.ok) throw new Error("Token server unreachable");
      const data = await resp.json();
      setToken(data.token);
    } catch (e) {
      console.error("Connection failed:", e);
      alert("Token server error. Check if Docker port 8080 is active and firewall is disabled.");
    } finally {
      setIsLoading(false);
    }
  }, [selectedCodec]);

  if (!isMounted) return null;

  // 1. Landing / Login Page
  if (!token) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-[#050505] text-white p-6">
        <h1 className="text-7xl font-black mb-4 italic text-blue-500">UNIVOX</h1>

        {/* Codec Selection */}
        <div className="mb-8 w-full max-w-md">
          <label className="block text-sm font-bold text-zinc-400 uppercase tracking-widest mb-3 text-center">
            Audio Codec
          </label>
          <div className="flex gap-4 justify-center">
            {AUDIO_CODECS.map((codec) => (
              <button
                key={codec.value}
                onClick={() => setSelectedCodec(codec.value)}
                className={`px-6 py-3 rounded-lg border-2 transition-all ${
                  selectedCodec === codec.value
                    ? "border-blue-500 bg-blue-500/20 text-blue-400"
                    : "border-zinc-700 bg-zinc-900 text-zinc-400 hover:border-zinc-500"
                }`}
              >
                <div className="font-bold text-sm">{codec.label}</div>
                <div className="text-xs opacity-70 mt-1">{codec.description}</div>
              </button>
            ))}
          </div>
        </div>

        <button
          onClick={handleConnect}
          disabled={isLoading}
          className="px-12 py-5 bg-white text-black rounded-full font-black text-sm tracking-widest hover:bg-blue-500 hover:text-white transition-all"
        >
          {isLoading ? "CONNECTING..." : "ENTER INTERFACE"}
        </button>
      </div>
    );
  }

  // 2. Active Room Page
  return (
    <main className="h-screen bg-black text-white flex flex-col font-sans">
      <LiveKitRoom
        audio={false} // We handle audio manually in CustomControlBar
        video={false}
        token={token}
        serverUrl="ws://192.168.1.245:7880" // ⚠️ Check this IP matches your LiveKit server
        onDisconnected={() => setToken("")}
        className="h-full flex flex-col"
      >
        <div className="flex-1 flex flex-col items-center justify-center relative p-8">
          {/* Room content visualization */}
          <RoomContent />

          {/* This component renders the audio tracks */}
          <RoomAudioRenderer />
          <ConnectionStateToast />
        </div>

        <footer className="p-8 bg-zinc-900/50 backdrop-blur-xl border-t border-white/5 flex justify-center gap-6">
          <CustomControlBar onDisconnect={() => setToken("")} />
        </footer>
      </LiveKitRoom>
    </main>
  );
}

// =============================================================================
// Room Content Component (Visualizer)
// =============================================================================

function RoomContent() {
  const participants = useParticipants();

  return (
    <div className="w-full max-w-4xl flex flex-wrap justify-center gap-8">
      {participants.length <= 1 ? (
        <div className="text-center">
          <div className="w-12 h-12 border-2 border-blue-500 border-t-transparent rounded-full animate-spin mx-auto mb-4" />
          <p className="text-zinc-500 animate-pulse">Waiting for Agent to publish audio...</p>
        </div>
      ) : (
        participants.map((p) => (
          <div key={p.identity} className="flex flex-col items-center gap-4">
            <div
              className={`w-40 h-40 rounded-2xl bg-zinc-900 border-2 flex items-center justify-center text-5xl transition-all duration-300 ${
                p.isSpeaking
                  ? "border-blue-500 scale-105 shadow-[0_0_20px_rgba(59,130,246,0.5)]"
                  : "border-zinc-800"
              }`}
            >
              {p.identity.includes("agent") ? "🤖" : "👤"}
            </div>
            <div className="text-center">
              <p className="text-xs font-bold text-zinc-400 uppercase tracking-widest">
                {p.identity}
              </p>
              {p.isSpeaking && (
                <p className="text-[10px] text-green-500 font-bold animate-pulse">SPEAKING</p>
              )}
            </div>
          </div>
        ))
      )}
    </div>
  );
}

// =============================================================================
// Custom Control Bar (Click-to-Toggle Mic)
// =============================================================================

function CustomControlBar({ onDisconnect }: { onDisconnect: () => void }) {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const room = useRoomContext();

  // ---------------------------------------------------------------------------
  // State
  // ---------------------------------------------------------------------------
  const [isSystemArmed, setIsSystemArmed] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Initializing...");
  const [isChrome, setIsChrome] = useState(false);
  const [progress, setProgress] = useState(0);

  // Refs
  const recognitionRef = useRef<any>(null);
  const micTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const progressIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // ---------------------------------------------------------------------------
  // 1. Browser Detection
  // ---------------------------------------------------------------------------
  useEffect(() => {
    const isChromium = !!(window as any).chrome; 
    setIsChrome(isChromium);

    if (isChromium) {
        setIsSystemArmed(true);
        setStatusMessage("System Ready (Say 'Hi Genie')");
    } else {
        setIsSystemArmed(false);
        setStatusMessage("Push Mic Button to Talk");
    }
  }, []);

  // ---------------------------------------------------------------------------
  // 2. Audio Gate Control + Visual Timer Logic
  // ---------------------------------------------------------------------------
  const setGateState = useCallback(async (isOpen: boolean) => {
    if (!localParticipant) return;
    
    // Skip if state isn't changing (unless we want to force reset timer)
    if (localParticipant.isMicrophoneEnabled === isOpen && !isOpen) return;

    try {
        await localParticipant.setMicrophoneEnabled(isOpen);
        
        // --- VISUAL TIMER LOGIC ---
        if (isOpen) {
            setProgress(100);
            if (progressIntervalRef.current) clearInterval(progressIntervalRef.current);
            const step = 100 / (MIC_OPEN_DURATION / 100); 
            progressIntervalRef.current = setInterval(() => {
                setProgress(prev => Math.max(0, prev - step));
            }, 100);
        } else {
            setProgress(0);
            if (progressIntervalRef.current) clearInterval(progressIntervalRef.current);
        }

    } catch (e) {
        console.error("[Gate] Failed to toggle mic:", e);
    }
  }, [localParticipant]);

  // ---------------------------------------------------------------------------
  // 3. Helper: Reset Timer (Keeps mic open while talking)
  // ---------------------------------------------------------------------------
  const resetAutoCloseTimer = useCallback(() => {
    if (micTimeoutRef.current) clearTimeout(micTimeoutRef.current);
    setProgress(100); // Visual reset to full
    micTimeoutRef.current = setTimeout(() => {
        setGateState(false);
        setStatusMessage(isChrome ? "💤 Standby..." : "Mic Closed (Silence)");
    }, MIC_OPEN_DURATION);
  }, [setGateState, isChrome]);

  // ---------------------------------------------------------------------------
  // 4. Toggle Handler (The new "Click" logic)
  // ---------------------------------------------------------------------------
  const toggleMic = () => {
      if (isMicrophoneEnabled) {
          // If ON -> Turn OFF
          setGateState(false);
          setStatusMessage("Mic Closed");
      } else {
          // If OFF -> Turn ON
          setGateState(true);
          resetAutoCloseTimer();
          setStatusMessage("listening...");
      }
  };

  // ---------------------------------------------------------------------------
  // 5. Wake Word Logic
  // ---------------------------------------------------------------------------
  const handleWakeWordTrigger = useCallback((word: string) => {
    console.log(`[WakeWord] Triggered by: "${word}"`);
    setStatusMessage(`🎯 Detected "${word}"`);
    setGateState(true);
    resetAutoCloseTimer();
  }, [setGateState, resetAutoCloseTimer]);

  // ---------------------------------------------------------------------------
  // 6. Speech API Effect
  // ---------------------------------------------------------------------------
  useEffect(() => {
    if (!isChrome || !isSystemArmed) {
        if (recognitionRef.current) {
            recognitionRef.current.abort();
            recognitionRef.current = null;
        }
        return;
    }

    const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognition) return;

    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    recognition.onresult = (event: any) => {
      const results = event.results;
      const transcript = results[results.length - 1][0].transcript.toLowerCase().trim();
      
      if (localParticipant?.isMicrophoneEnabled) {
          // If mic is open and user speaks -> Reset the 10s timer
          resetAutoCloseTimer();
      } else {
          const detectedWord = WAKE_WORDS.find(w => transcript.includes(w));
          if (detectedWord) handleWakeWordTrigger(detectedWord);
      }
    };

    recognition.onend = () => {
        if (isChrome && isSystemArmed) {
            try { recognition.start(); } catch(e) {}
        }
    };

    recognitionRef.current = recognition;
    try { recognition.start(); } catch(e) {}

    return () => {
        recognition.abort();
        if (micTimeoutRef.current) clearTimeout(micTimeoutRef.current);
        if (progressIntervalRef.current) clearInterval(progressIntervalRef.current);
    };
  }, [isChrome, isSystemArmed, handleWakeWordTrigger, setGateState, localParticipant, resetAutoCloseTimer]);


  // ---------------------------------------------------------------------------
  // Render
  // ---------------------------------------------------------------------------
  return (
    <div className="flex flex-col items-center gap-6 w-full max-w-md pb-2">
      
      {/* --- STATUS TEXT (Top) --- */}
      <div className="flex flex-col items-center h-6">
           <span className={`text-xs font-mono transition-colors duration-300 ${isMicrophoneEnabled ? "text-green-400 font-bold" : "text-zinc-500"}`}>
             {statusMessage}
           </span>
      </div>

      {/* --- CONTROLS (Middle) --- */}
      <div className="flex items-center gap-6">
        
        {/* ARM BUTTON (Wake Word Toggle) */}
        {isChrome ? (
            <button
            onClick={() => setIsSystemArmed(!isSystemArmed)}
            className={`w-16 h-16 rounded-full flex flex-col items-center justify-center transition-all border-4 ${
                isSystemArmed 
                    ? "bg-zinc-900 border-green-500 text-green-500 shadow-[0_0_15px_rgba(34,197,94,0.3)]" 
                    : "bg-zinc-900 border-zinc-700 text-zinc-600"
            }`}
            >
            <span className="text-xl">{isSystemArmed ? "👂" : "💤"}</span>
            <span className="text-[9px] font-bold mt-1">{isSystemArmed ? "AUTO" : "OFF"}</span>
            </button>
        ) : (
            <div className="w-16 h-16 rounded-full flex flex-col items-center justify-center bg-zinc-900 border-4 border-zinc-800 opacity-50 cursor-not-allowed">
                 <span className="text-xl">🚫</span>
            </div>
        )}

        {/* MIC BUTTON (Toggle Switch) */}
        <button
          onClick={toggleMic}
          className={`w-24 h-24 rounded-full flex items-center justify-center transition-all shadow-xl border-4 ${
            isMicrophoneEnabled
                ? "bg-green-500 border-green-400 text-black scale-95 shadow-inner animate-pulse" 
                : "bg-blue-600 border-blue-500 hover:bg-blue-500 text-white"
          }`}
        >
          <span className="text-4xl">
            {isMicrophoneEnabled ? "⏹️" : "🎤"}
          </span>
        </button>

        {/* DISCONNECT */}
        <button
          onClick={onDisconnect}
          className="w-16 h-16 rounded-full flex items-center justify-center bg-zinc-900 hover:bg-red-900/50 text-zinc-500 hover:text-red-500 transition-all border border-zinc-800"
        >
          ✕
        </button>
      </div>

      {/* --- HELP TEXT --- */}
      <div className="text-[10px] text-zinc-600 text-center -mt-2 mb-2">
        {isChrome 
            ? isSystemArmed ? "Say 'Hi Genie' or Click Mic to Talk" : "Wake Word Off. Click Mic to Talk."
            : "Chrome required for Wake Word. Click Mic to Talk."}
      </div>

      {/* --- VISUAL TIMER BAR (Bottom) --- */}
      <div className="w-full flex flex-col gap-1">
        <div className="h-1.5 w-full bg-zinc-800 rounded-full overflow-hidden relative border border-zinc-700/50">
            <div 
                className={`h-full transition-all duration-100 ease-linear ${
                    progress > 30 ? "bg-green-500 shadow-[0_0_10px_#22c55e]" : "bg-red-500 shadow-[0_0_10px_#ef4444]"
                }`}
                style={{ width: `${progress}%` }}
            />
        </div>
        {/* Time Remaining Text */}
        <div className="text-[9px] text-zinc-600 text-right h-3">
             {isMicrophoneEnabled ? `${Math.ceil((progress/100) * (MIC_OPEN_DURATION/1000))}s until auto-close` : ""}
        </div>
      </div>

    </div>
  );
}