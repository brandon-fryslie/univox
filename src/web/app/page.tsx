"use client";

/**
 * Univox Web Client
 * ==================
 *
 * A real-time voice chat interface with:
 * - LiveKit WebRTC audio streaming
 * - Standard barge-in functionality (button-based interruption)
 * - Wake word detection (browser-based, triggers barge-in)
 * - Codec selection (Opus/PCM)
 *
 * Barge-In Architecture:
 * - Standard Barge-In: User clicks button → sends data message to agent → agent interrupts TTS
 * - Wake Word Barge-In: Browser detects wake word → triggers standard barge-in → agent interrupts TTS
 *
 * The wake word functionality depends on the standard barge-in function.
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

// Available audio codecs for TTS
const AUDIO_CODECS = [
  { value: "opus", label: "Opus (Compressed)", description: "Lower bandwidth, good quality" },
  { value: "pcm", label: "PCM (Uncompressed)", description: "Higher bandwidth, best quality" },
] as const;

// Wake word configuration
const WAKE_WORDS = ["stop", "wait", "hold on", "hey univox"] as const;
const WAKE_WORD_ENABLED_DEFAULT = false; // Disabled by default - user must explicitly enable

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
      // Change '192.168.1.245' to match your 'hostname -I' result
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
        audio={false}
        token={token}
        serverUrl="ws://192.168.1.245:7880"
        onDisconnected={() => setToken("")}
        className="h-full flex flex-col"
      >
        <div className="flex-1 flex flex-col items-center justify-center relative p-8">
          {/* Room content with barge-in and wake word support */}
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
// Room Content Component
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
// Custom Control Bar with Barge-In and Wake Word
// =============================================================================

function CustomControlBar({ onDisconnect }: { onDisconnect: () => void }) {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const room = useRoomContext();

  // ---------------------------------------------------------------------------
  // State
  // ---------------------------------------------------------------------------
  const [wakeWordEnabled, setWakeWordEnabled] = useState(WAKE_WORD_ENABLED_DEFAULT);
  const [isListeningForWakeWord, setIsListeningForWakeWord] = useState(false);
  const [lastWakeWordDetected, setLastWakeWordDetected] = useState<string | null>(null);

  // Refs for wake word detection - using 'any' for browser compatibility
  const recognitionRef = useRef<any>(null);
  const wakeWordTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // ---------------------------------------------------------------------------
  // Standard Barge-In Function
  // ---------------------------------------------------------------------------
  /**
   * Send a barge-in signal to the agent to interrupt TTS.
   *
   * This function sends a data message to the agent via LiveKit's data channel.
   * The agent receives this message and triggers an InterruptionFrame to stop TTS.
   *
   * The wake word functionality depends on this function - when a wake word is
   * detected, it calls this function to trigger the interruption.
   */
  const triggerBargeIn = useCallback(async () => {
    if (!localParticipant) {
      console.warn("[BargeIn] No local participant");
      return;
    }

    console.log("[BargeIn] Triggering barge-in...");

    try {
      // Send data message to agent via LiveKit data channel
      // The agent's on_data_received handler will process this
      const payload = JSON.stringify({
        type: "barge_in",
        timestamp: new Date().toISOString(),
        message: "INTERRUPT", // Signal for the agent to stop TTS
      });

      // Broadcast to all participants (agent will receive this)
      const encoder = new TextEncoder();
      const data = encoder.encode(payload);

      // LiveKit SDK expects an options object with 'reliable' property
      await room.localParticipant.publishData(data, { reliable: true });

      console.log("[BargeIn] Signal sent successfully");
      setLastWakeWordDetected("Manual Barge-In");
    } catch (error) {
      console.error("[BargeIn] Failed to send signal:", error);
    }
  }, [localParticipant, room]);

  // ---------------------------------------------------------------------------
  // Wake Word Detection
  // ---------------------------------------------------------------------------
  /**
   * Initialize browser-based speech recognition for wake word detection.
   *
   * Uses the Web Speech API (SpeechRecognition) to detect wake words locally
   * in the browser. When a wake word is detected, it triggers the standard
   * barge-in function.
   *
   * Note: This runs entirely in the browser - no server-side processing.
   * The wake word detection depends on the standard barge-in function.
   */
  const initWakeWordDetection = useCallback(() => {
    // Check for browser support
    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

    if (!SpeechRecognition) {
      console.warn("[WakeWord] Speech Recognition not supported in this browser");
      return null;
    }

    // Create recognition instance
    const recognition = new SpeechRecognition();
    recognition.continuous = true; // Keep listening
    recognition.interimResults = true; // Get partial results
    recognition.lang = "en-US"; // English language

    // Handle results
    recognition.onresult = (event: any) => {
      const results = event.results;
      const lastResult = results[results.length - 1];
      const transcript = lastResult[0].transcript.toLowerCase().trim();

      // Check for wake words
      for (const wakeWord of WAKE_WORDS) {
        if (transcript.includes(wakeWord)) {
          console.log(`[WakeWord] Detected: "${wakeWord}"`);
          setLastWakeWordDetected(wakeWord);

          // Trigger standard barge-in
          triggerBargeIn();

          // Clear the detection after a delay
          if (wakeWordTimeoutRef.current) {
            clearTimeout(wakeWordTimeoutRef.current);
          }
          wakeWordTimeoutRef.current = setTimeout(() => {
            setLastWakeWordDetected(null);
          }, 2000);

          break;
        }
      }
    };

    recognition.onerror = (event: any) => {
      if (event.error === "no-speech") {
        console.log("[WakeWord] No speech detected.");
      } else {
        console.error("[WakeWord] Recognition error:", event.error);
      }
    };

    recognition.onend = () => {
      console.log("[WakeWord] Recognition ended");
      setIsListeningForWakeWord(false);
      // Restart if still enabled
      if (wakeWordEnabled) {
        setTimeout(() => {
          if (recognitionRef.current && wakeWordEnabled) {
            try {
              recognitionRef.current.start();
              setIsListeningForWakeWord(true);
            } catch (e) {
              console.warn("[WakeWord] Failed to restart:", e);
            }
          }
        }, 100);
      }
    };

    return recognition;
  }, [triggerBargeIn, wakeWordEnabled]);

  // ---------------------------------------------------------------------------
  // Toggle Wake Word Detection (Frontend + Backend Sync)
  // ---------------------------------- -----------------------------------------
const toggleWakeWord = useCallback(async () => {
    const newState = !wakeWordEnabled;
    console.log(`[WakeWord] Toggling to: ${newState}`);
    
    // 1. Update Frontend State
    setWakeWordEnabled(newState);
    
    // 2. Manage Browser-side Detection (Web Speech API)
    if (newState) {
        const recognition = initWakeWordDetection();
        if (recognition) {
            recognitionRef.current = recognition;
            try { recognition.start(); setIsListeningForWakeWord(true); } 
            catch(e) { console.error(e); }
        }
    } else {
        if (recognitionRef.current) {
            recognitionRef.current.abort();
            recognitionRef.current = null;
        }
        setIsListeningForWakeWord(false);
    }

    // 3. Signal Backend to Toggle KeywordInterrupter
    // We use the data channel to tell the Python agent to stop processing keywords
    if (localParticipant) {
        try {
            const payload = JSON.stringify({
                type: "config_update",
                feature: "wake_word",
                enabled: newState
            });
            const encoder = new TextEncoder();
            await room.localParticipant.publishData(encoder.encode(payload), { reliable: true });
            console.log(`[WakeWord] Sent config update to backend: ${newState}`);
        } catch (e) {
            console.error("[WakeWord] Failed to send backend config:", e);
        }
    }
  }, [wakeWordEnabled, initWakeWordDetection, localParticipant, room]);

  // Render remains the same (Keep Mic button, Wake Word button, Barge-in button)

// ---------------------------------------------------------------------------
  // Toggle Microphone (Fixed)
  // ---------------------------------------------------------------------------
  const toggleMic = async () => {
    // Check for browser permissions (specifically for mobile)
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      alert("Microphone API not found. Please use HTTPS or enable Chrome insecure flags.");
      return;
    }
    
    const newMicState = !isMicrophoneEnabled;
    console.log(`[Mic] Toggling microphone: ${newMicState ? 'ENABLE' : 'DISABLE'}`);
    
    // --- TEARDOWN SEQUENCE (If muting) ---
    if (!newMicState) {
      // 1. Stop Wake Word Detection immediately
      if (recognitionRef.current) {
        console.log(`[Mic] Aborting wake word detection`);
        recognitionRef.current.abort(); // Use abort() for immediate stop
        recognitionRef.current = null;
        setIsListeningForWakeWord(false);
      }
      
      // 2. Manually capture and kill all audio tracks *before* SDK state change
      const tracksToKill: LocalTrackPublication[] = [];
      
      // Collect audio tracks
      localParticipant.trackPublications.forEach((pub) => {
        if (pub.kind === 'audio') {
          tracksToKill.push(pub);
        }
      });
      
      console.log(`[Mic] Found ${tracksToKill.length} active audio tracks to kill`);
      
      for (const pub of tracksToKill) {
        // We can only unpublish if we have the actual track object
        if (pub.track) {
            try {
                // FIX: Pass the track object (pub.track), not the string (pub.trackSid)
                await localParticipant.unpublishTrack(pub.track);
                console.log(`[Mic] Unpublished track: ${pub.trackSid}`);
            } catch (e) {
                console.warn(`[Mic] Failed to unpublish ${pub.trackSid}`, e);
            }

            // Hard Stop the MediaStreamTrack (Browser layer)
            if (pub.track.mediaStreamTrack) {
                pub.track.mediaStreamTrack.stop();
                console.log(`[Mic] Hard stopped MediaStreamTrack for ${pub.trackSid}`);
            }
        }
      }
    }
    
    // --- STATE UPDATE ---
    try {
        // 3. Update LiveKit SDK State
        await localParticipant.setMicrophoneEnabled(newMicState);
    } catch (e) {
        console.error("[Mic] Error updating participant state:", e);
    }
    
    // --- STARTUP SEQUENCE (If unmuting) ---
    if (newMicState) {
      // 4. Restart Wake Word if needed
      if (wakeWordEnabled && !isListeningForWakeWord) {
        console.log(`[Mic] Restarting wake word detection (mic on)`);
        const recognition = initWakeWordDetection();
        if (recognition) {
          recognitionRef.current = recognition;
          try {
            recognition.start();
            setIsListeningForWakeWord(true);
          } catch (e) {
            console.warn("[Mic] Failed to restart wake word detection:", e);
          }
        }
      }
    }
  };

  // ---------------------------------------------------------------------------
  // Cleanup on unmount
  // ---------------------------------------------------------------------------
  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.stop();
      }
      if (wakeWordTimeoutRef.current) {
        clearTimeout(wakeWordTimeoutRef.current);
      }
    };
  }, []);

  // ---------------------------------------------------------------------------
  // Auto-start wake word detection when mic is enabled
  // ---------------------------------------------------------------------------
  useEffect(() => {
    if (isMicrophoneEnabled && wakeWordEnabled && !isListeningForWakeWord) {
      // Start wake word detection when mic is enabled
      const recognition = initWakeWordDetection();
      if (recognition) {
        recognitionRef.current = recognition;
        try {
          recognition.start();
          setIsListeningForWakeWord(true);
        } catch (e) {
          console.warn("[WakeWord] Auto-start failed:", e);
        }
      }
    }
  }, [isMicrophoneEnabled, wakeWordEnabled, isListeningForWakeWord, initWakeWordDetection]);

  // ---------------------------------------------------------------------------
  // Render
  // ---------------------------------------------------------------------------
  return (
    <div className="flex flex-col items-center gap-4">
      {/* Status indicators */}
      <div className="flex gap-4 text-xs text-zinc-500">
        {lastWakeWordDetected && (
          <span className="text-yellow-500 animate-pulse">
            🎯 Detected: "{lastWakeWordDetected}"
          </span>
        )}
        {isListeningForWakeWord && (
          <span className="text-green-500">👂 Listening for wake words...</span>
        )}
      </div>

      {/* Control buttons */}
      <div className="flex items-center gap-4">
        {/* Microphone Toggle */}
        <button
          onClick={toggleMic}
          className={`w-14 h-14 rounded-full flex items-center justify-center transition-all ${
            isMicrophoneEnabled ? "bg-zinc-800" : "bg-red-600"
          }`}
          title={isMicrophoneEnabled ? "Mute microphone" : "Unmute microphone"}
        >
          {isMicrophoneEnabled ? "🎤" : "🔇"}
        </button>

        {/* Wake Word Toggle */}
        <button
          onClick={toggleWakeWord}
          className={`w-14 h-14 rounded-full flex items-center justify-center transition-all ${
            wakeWordEnabled ? "bg-blue-600" : "bg-zinc-800"
          }`}
          title={
            wakeWordEnabled
              ? "Disable wake word detection"
              : "Enable wake word detection (say 'stop' to interrupt)"
          }
        >
          {wakeWordEnabled ? "👂" : "👂🏻"}
        </button>

        {/* Manual Barge-In Button */}
        <button
          onClick={triggerBargeIn}
          className="w-14 h-14 rounded-full flex items-center justify-center bg-orange-600 hover:bg-orange-500 transition-all"
          title="Interrupt TTS (Barge-In)"
        >
          ⏹️
        </button>

        {/* Disconnect */}
        <button
          onClick={onDisconnect}
          className="px-8 py-3 bg-zinc-800 hover:bg-red-600 rounded-full text-xs font-bold transition-all"
        >
          DISCONNECT
        </button>
      </div>

      {/* Help text */}
      <div className="text-xs text-zinc-600 text-center max-w-md">
        {wakeWordEnabled ? (
          <p>
            💡 Say <span className="text-zinc-400">"stop"</span>,{" "}
            <span className="text-zinc-400">"wait"</span>, or{" "}
            <span className="text-zinc-400">"hold on"</span> to interrupt the agent.
          </p>
        ) : (
          <p>💡 Enable wake word detection to interrupt by voice, or use the stop button.</p>
        )}
      </div>
    </div>
  );
}
