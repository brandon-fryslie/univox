"use client";

import { useEffect, useState, useCallback } from "react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  useParticipants,
  ConnectionStateToast,
  useLocalParticipant,
  ParticipantTile,
} from "@livekit/components-react";
import { Track } from "livekit-client";
import "@livekit/components-styles";

// Available audio codecs for TTS
const AUDIO_CODECS = [
  { value: "opus", label: "Opus (Compressed)", description: "Lower bandwidth, good quality" },
  { value: "pcm", label: "PCM (Uncompressed)", description: "Higher bandwidth, best quality" },
] as const;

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
        audio={true}
        token={token}
        serverUrl="ws://192.168.1.245:7880"
        onDisconnected={() => setToken("")}
        className="h-full flex flex-col"
      >
        <div className="flex-1 flex flex-col items-center justify-center relative p-8">
          {/* ✅ This sub-component handles the Agent visibility */}
          <RoomContent />
          
          {/* ✅ This component renders the audio tracks */}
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

// --- SUB-COMPONENTS ---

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
            <div className={`w-40 h-40 rounded-2xl bg-zinc-900 border-2 flex items-center justify-center text-5xl transition-all duration-300 ${p.isSpeaking ? 'border-blue-500 scale-105 shadow-[0_0_20px_rgba(59,130,246,0.5)]' : 'border-zinc-800'}`}>
              {p.identity.includes("agent") ? "🤖" : "👤"}
            </div>
            <div className="text-center">
              <p className="text-xs font-bold text-zinc-400 uppercase tracking-widest">{p.identity}</p>
              {p.isSpeaking && <p className="text-[10px] text-green-500 font-bold animate-pulse">SPEAKING</p>}
            </div>
          </div>
        ))
      )}
    </div>
  );
}

function CustomControlBar({ onDisconnect }: { onDisconnect: () => void }) {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();

  const toggleMic = async () => {
    // Check for browser permissions (specifically for mobile)
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        alert("Microphone API not found. Please use HTTPS or enable Chrome insecure flags.");
        return;
    }
    await localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled);
  };

  return (
    <div className="flex items-center gap-4">
      <button
        onClick={toggleMic}
        className={`w-14 h-14 rounded-full flex items-center justify-center transition-all ${
          isMicrophoneEnabled ? "bg-zinc-800" : "bg-red-600"
        }`}
      >
        {isMicrophoneEnabled ? "🎤" : "🔇"}
      </button>

      <button
        onClick={onDisconnect}
        className="px-8 py-3 bg-zinc-800 hover:bg-red-600 rounded-full text-xs font-bold transition-all"
      >
        DISCONNECT
      </button>
    </div>
  );
}