import { AccessToken } from 'livekit-server-sdk';
import { NextResponse } from 'next/server';

export async function GET(request: Request) {
  // 1. You could add Next.js admin authentication/session checks here later

  const { searchParams } = new URL(request.url);
  const roomName = searchParams.get('room') || 'univox-room';
  
  // 2. Generate a unique identity so you can open multiple dashboard tabs
  const participantIdentity = `admin-observer-${Math.floor(Math.random() * 100000)}`;

  const apiKey = process.env.LIVEKIT_API_KEY;
  const apiSecret = process.env.LIVEKIT_API_SECRET;

  if (!apiKey || !apiSecret) {
    return NextResponse.json(
      { error: "LiveKit API credentials missing" },
      { status: 500 }
    );
  }

  const at = new AccessToken(apiKey, apiSecret, {
    identity: participantIdentity,
    name: "Telemetry Dashboard",
  });

  // 3. LEAST PRIVILEGE GRANTS
  at.addGrant({
    roomJoin: true,
    room: roomName,
    canPublish: false,       // 🔒 FORBIDDEN: Cannot turn on mic/camera
    canPublishData: false,   // 🔒 FORBIDDEN: Cannot send WebSocket messages to the agent
    canSubscribe: true,      // ✅ ALLOWED: Can listen to the agent's telemetry
    hidden: true,            // 👻 OPTIONAL: Hides this participant from the normal user UI
  });

  return NextResponse.json({ token: await at.toJwt() });
}
