import { AccessToken } from 'livekit-server-sdk';
import { NextResponse } from 'next/server';

export async function GET(request: Request) {
  // Extract room name from the URL, default to 'univox-room' (which your agent uses)
  const { searchParams } = new URL(request.url);
  const roomName = searchParams.get('room') || 'univox-room';
  
  // Generate a random identity for the dashboard so multiple tabs don't collide
  const participantIdentity = `admin-dashboard-${Math.floor(Math.random() * 10000)}`;

  const apiKey = process.env.LIVEKIT_API_KEY;
  const apiSecret = process.env.LIVEKIT_API_SECRET;

  if (!apiKey || !apiSecret) {
    return NextResponse.json(
      { error: "LiveKit API Key or Secret is missing in Next.js environment" },
      { status: 500 }
    );
  }

  // Create the token
  const at = new AccessToken(apiKey, apiSecret, {
    identity: participantIdentity,
    name: "Telemetry Dashboard",
  });

  // Grant permissions: Join the room, subscribe to tracks/data, but DO NOT publish audio
  at.addGrant({
    roomJoin: true,
    room: roomName,
    canPublish: false,       // Dashboard shouldn't send audio
    canSubscribe: true,      // Must be true to receive data channel messages
    canPublishData: false,   // Dashboard only listens, doesn't talk back
  });

  return NextResponse.json({ token: await at.toJwt() });
}
