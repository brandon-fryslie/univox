"use client";

import {
  LiveKitRoom,
  VideoConference,
  RoomAudioRenderer,
  ControlBar,
} from "@livekit/components-react";
import "@livekit/components-styles";
import { useEffect, useState } from "react";

export default function Home() {
  const [token, setToken] = useState("");
  const [isMounted, setIsMounted] = useState(false);

  // 1. Force Client-Side Only Rendering
  useEffect(() => {
    setIsMounted(true);
  }, []);

  // 2. Fetch Token
  useEffect(() => {
    (async () => {
      try {
        const username = "user-" + Math.floor(Math.random() * 1000);
        // Using port 8080 (your Docker mapped port)
        const resp = await fetch(
          "http://localhost:8080/token?room=univox-room&username=" + username
        );
        const data = await resp.json();
        setToken(data.token);
      } catch (e) {
        console.error("Failed to get token:", e);
      }
    })();
  }, []);

  // 3. Render NOTHING until the browser is ready (Prevents Server Crash)
  if (!isMounted) return null;

  // 4. Loading State
  if (token === "") {
    return (
      <div 
        suppressHydrationWarning={true}
        style={{ display: "flex", height: "100vh", alignItems: "center", justifyContent: "center", background: "#000", color: "#fff" }}
      >
        <div>Loading Token from API...</div>
      </div>
    );
  }

  // 5. Video Interface
  return (
    <LiveKitRoom
      video={true}
      audio={true}
      token={token}
      serverUrl="ws://localhost:7880"
      data-lk-theme="default"
      style={{ height: "100vh" }}
    >
      <VideoConference />
      <RoomAudioRenderer />
      <ControlBar />
    </LiveKitRoom>
  );
}
