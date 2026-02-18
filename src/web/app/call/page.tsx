"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import { LiveKitRoom, VideoConference, RoomAudioRenderer } from "@livekit/components-react";
import "@livekit/components-styles";
import { Phone, PhoneOff, Mic, MicOff } from "lucide-react";
import LabPartner from "@/components/LabPartner";

// Wake words that trigger the microphone
const WAKE_WORDS = ["hey univox", "univox", "hey jarvis", "jarvis", "hello", "hi"];
const MIC_OPEN_DURATION = 5000; // 5 seconds

export default function CallPage() {
  const [token, setToken] = useState<string | null>(null);
  const [roomName, setRoomName] = useState<string>("univox-room");
  const [serverUrl, setServerUrl] = useState<string>("wss://univox-livekit:7880");
  const [isConnecting, setIsConnecting] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [micEnabled, setMicEnabled] = useState(true);
  const [status, setStatus] = useState<"idle" | "connecting" | "connected" | "error">("idle");
  const [errorMessage, setErrorMessage] = useState<string>("");
  const [isClient, setIsClient] = useState(false);

  const recognitionRef = useRef<SpeechRecognition | null>(null);
  const micTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Ensure we're on the client before rendering LiveKit
  useEffect(() => {
    setIsClient(true);
  }, []);

  // Initialize speech recognition for wake word detection
  const startListening = useCallback(() => {
    if (!("webkitSpeechRecognition" in window) && !("SpeechRecognition" in window)) {
      console.warn("Speech recognition not supported");
      return;
    }

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const recognition = new SpeechRecognition();

    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      const results = event.results;
      for (let i = event.resultIndex; i < results.length; i++) {
        const transcript = results[i][0].transcript.toLowerCase();
        const isFinal = results[i].isFinal;

        // Check for wake words
        for (const wakeWord of WAKE_WORDS) {
          if (transcript.includes(wakeWord)) {
            console.log(`Wake word detected: "${wakeWord}" in "${transcript}"`);
            openMicrophone();
            break;
          }
        }
      }
    };

    recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
      console.error("Speech recognition error:", event.error);
      if (event.error === "not-allowed") {
        setErrorMessage("Microphone permission denied. Please allow microphone access.");
      }
    };

    recognition.onend = () => {
      // Restart if we're still supposed to be listening
      if (isListening) {
        try {
          recognition.start();
        } catch (e) {
          console.error("Failed to restart recognition:", e);
        }
      }
    };

    recognitionRef.current = recognition;

    try {
      recognition.start();
      setIsListening(true);
      console.log("Speech recognition started - listening for wake words...");
    } catch (e) {
      console.error("Failed to start recognition:", e);
    }
  }, [isListening]);

  // Stop listening
  const stopListening = useCallback(() => {
    if (recognitionRef.current) {
      recognitionRef.current.stop();
      recognitionRef.current = null;
    }
    setIsListening(false);
  }, []);

  // Open microphone for a fixed duration
  const openMicrophone = useCallback(() => {
    setMicEnabled(true);
    console.log("Microphone opened for", MIC_OPEN_DURATION, "ms");

    // Clear any existing timeout
    if (micTimeoutRef.current) {
      clearTimeout(micTimeoutRef.current);
    }

    // Set timeout to close microphone
    micTimeoutRef.current = setTimeout(() => {
      console.log("Microphone auto-closed after timeout");
      // Note: We don't disable the mic in LiveKit as the user may want to keep talking
    }, MIC_OPEN_DURATION);
  }, []);

  // Connect to LiveKit room
  const connect = useCallback(async () => {
    setIsConnecting(true);
    setStatus("connecting");
    setErrorMessage("");

    try {
      // For this demo, we'll use a token fetched from an API
      // In production, you should implement proper token generation
      const response = await fetch("/api/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ room: roomName, identity: `user-${Date.now()}` }),
      });

      if (!response.ok) {
        // Fallback: use a demo token for testing
        // In production, this should be generated server-side
        console.warn("Token API not available, using demo connection");
        setServerUrl("wss://demo.livekit.cloud");
        // Demo token (this is a public demo token, replace in production)
        setToken("");
        setStatus("error");
        setErrorMessage("LiveKit token API not configured. Please set up token generation.");
        setIsConnecting(false);
        return;
      }

      const data = await response.json();
      setToken(data.token);
      setServerUrl(data.url || serverUrl);
      setStatus("connected");

      // Start listening for wake words after connection
      startListening();
    } catch (error) {
      console.error("Connection error:", error);
      setStatus("error");
      setErrorMessage("Failed to connect. Please check your LiveKit server configuration.");
    } finally {
      setIsConnecting(false);
    }
  }, [roomName, serverUrl, startListening]);

  // Disconnect from LiveKit room
  const disconnect = useCallback(() => {
    stopListening();
    if (micTimeoutRef.current) {
      clearTimeout(micTimeoutRef.current);
    }
    setToken(null);
    setStatus("idle");
    setMicEnabled(true);
  }, [stopListening]);

  // Toggle microphone
  const toggleMic = useCallback(() => {
    setMicEnabled((prev) => !prev);
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      stopListening();
      if (micTimeoutRef.current) {
        clearTimeout(micTimeoutRef.current);
      }
    };
  }, [stopListening]);

  // Don't render until we're on the client
  if (!isClient) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="text-center">
          <div className="w-12 h-12 border-4 border-sage-300 border-t-sage-500 rounded-full animate-spin mx-auto mb-4"></div>
          <p className="text-slate-600">Loading...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col">
      {/* Header */}
      <div className="px-6 py-4 border-b border-sage-200 bg-white/50">
        <h1 className="text-xl font-semibold text-slate-800">Voice Call</h1>
        <p className="text-sm text-slate-500">
          {status === "connected"
            ? "Connected to LiveKit room"
            : status === "connecting"
            ? "Connecting..."
            : "Ready to connect"}
        </p>
      </div>

      {/* Main Content */}
      <div className="flex-1 overflow-auto">
        {status === "connected" && token ? (
          <div className="h-full flex flex-col">
            {/* LiveKit Room */}
            <div className="flex-1 bg-slate-900 rounded-lg m-4 overflow-hidden">
              <LiveKitRoom
                serverUrl={serverUrl}
                token={token}
                connect={true}
                audio={micEnabled}
                video={false} // Audio-only for voice assistant
                onDisconnected={disconnect}
                onError={(error) => {
                  console.error("LiveKit error:", error);
                  setErrorMessage("Connection error occurred");
                }}
              >
                <VideoConference />
                <RoomAudioRenderer />
                
                {/* LabPartner Voice Assistant with Barge-In - Inside LiveKitRoom for context access */}
                <div className="absolute bottom-4 right-4 z-50">
                  <LabPartner />
                </div>
              </LiveKitRoom>
            </div>

            {/* Controls */}
            <div className="px-6 py-4 bg-white border-t border-sage-200">
              <div className="flex items-center justify-center gap-4">
                {/* Mic Toggle */}
                <button
                  onClick={toggleMic}
                  className={`touch-target btn-calm flex items-center gap-2 px-6 py-3 rounded-full font-medium transition-all ${
                    micEnabled
                      ? "bg-sage-500 text-white hover:bg-sage-600"
                      : "bg-sand-200 text-slate-700 hover:bg-sand-300"
                  }`}
                >
                  {micEnabled ? <Mic size={20} /> : <MicOff size={20} />}
                  <span>{micEnabled ? "Mic On" : "Mic Off"}</span>
                </button>

                {/* Disconnect */}
                <button
                  onClick={disconnect}
                  className="touch-target btn-calm flex items-center gap-2 px-6 py-3 rounded-full font-medium bg-rose-500 text-white hover:bg-rose-600 transition-all"
                >
                  <PhoneOff size={20} />
                  <span>End Call</span>
                </button>
              </div>

              {/* Wake Word Status */}
              {isListening && (
                <div className="mt-4 flex items-center justify-center gap-2 text-sm text-sage-600">
                  <span className="relative flex h-3 w-3">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-sage-400 opacity-75"></span>
                    <span className="relative inline-flex rounded-full h-3 w-3 bg-sage-500"></span>
                  </span>
                  <span>Listening for wake words: "{WAKE_WORDS.slice(0, 3).join('", "')}"...</span>
                </div>
              )}
            </div>
          </div>
        ) : (
          /* Connection Form */
          <div className="max-w-md mx-auto mt-12 px-6">
            <div className="card p-8">
              <div className="text-center mb-8">
                <div className="w-16 h-16 bg-sage-100 rounded-full flex items-center justify-center mx-auto mb-4">
                  <Phone className="w-8 h-8 text-sage-600" />
                </div>
                <h2 className="text-2xl font-semibold text-slate-800 mb-2">Start Voice Call</h2>
                <p className="text-slate-600">
                  Connect to your Univox AI assistant via LiveKit
                </p>
              </div>

              {errorMessage && (
                <div className="mb-6 p-4 bg-rose-50 border border-rose-200 rounded-lg text-rose-700 text-sm">
                  {errorMessage}
                </div>
              )}

              {/* Room Name Input */}
              <div className="mb-6">
                <label className="block text-sm font-medium text-slate-700 mb-2">
                  Room Name
                </label>
                <input
                  type="text"
                  value={roomName}
                  onChange={(e) => setRoomName(e.target.value)}
                  className="input-calm w-full px-4 py-3"
                  placeholder="Enter room name"
                />
              </div>

              {/* Server URL Input */}
              <div className="mb-8">
                <label className="block text-sm font-medium text-slate-700 mb-2">
                  LiveKit Server URL
                </label>
                <input
                  type="text"
                  value={serverUrl}
                  onChange={(e) => setServerUrl(e.target.value)}
                  className="input-calm w-full px-4 py-3"
                  placeholder="wss://your-livekit-server.com"
                />
                <p className="mt-2 text-xs text-slate-500">
                  Default: wss://univox-livekit:7880 (Docker internal)
                </p>
              </div>

              {/* Connect Button */}
              <button
                onClick={connect}
                disabled={isConnecting || !roomName}
                className={`touch-target btn-calm w-full py-4 rounded-full font-semibold text-lg transition-all ${
                  isConnecting || !roomName
                    ? "bg-sand-200 text-slate-400 cursor-not-allowed"
                    : "bg-sage-500 text-white hover:bg-sage-600"
                }`}
              >
                {isConnecting ? (
                  <span className="flex items-center justify-center gap-2">
                    <span className="w-5 h-5 border-2 border-white/30 border-t-white rounded-full animate-spin"></span>
                    Connecting...
                  </span>
                ) : (
                  <span className="flex items-center justify-center gap-2">
                    <Phone size={20} />
                    Connect to Call
                  </span>
                )}
              </button>

              {/* Info Note */}
              <div className="mt-6 p-4 bg-sand-100 rounded-lg">
                <p className="text-sm text-slate-600">
                  <strong>Note:</strong> This page uses LiveKit for voice communication. 
                  Wake word detection requires microphone permissions.
                </p>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
