// The one place that knows how a LiveKit token URL is built.
//
// This module exists because the knowledge used to live in two places. The genie
// button read NEXT_PUBLIC_LIVEKIT_TOKEN_URL (a complete endpoint, ".../token") and
// appended "/token" to it, while the /call page read NEXT_PUBLIC_API_URL (a base)
// and appended "/token" to that. Both are plain strings, so nothing could tell a
// base from an endpoint, and the genie spent its requests on /token/token -> 404.
// [LAW:one-source-of-truth] one env var, one builder, nothing left to disagree.

// [LAW:types-are-the-program] a base URL, and the sole thing permitted to name it.
// Next inlines this at build time only when written as a literal member access.
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8080";

/**
 * Mints a LiveKit access token for `username` to join `room`.
 *
 * [LAW:no-silent-failure] a rejected mint throws with the server's own words, so a
 * caller reports why it failed rather than showing an empty room.
 */
export async function fetchLiveKitToken(
  room: string,
  username: string,
  codec: string = "opus",
): Promise<string> {
  const url = `${API_BASE}/token?room=${encodeURIComponent(room)}&username=${encodeURIComponent(username)}&codec=${encodeURIComponent(codec)}`;

  const response = await fetch(url, {
    method: "GET",
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    const detail = await response.text().catch(() => "<no response body>");
    throw new Error(`Token request to ${url} failed (${response.status}): ${detail}`);
  }

  // [LAW:parse-dont-validate] the endpoint's contract is {token}; a response
  // without one is a failed mint wearing a 200, so it fails here, at the boundary,
  // instead of downstream as an undefined handed to LiveKitRoom.
  const data = await response.json();
  if (typeof data.token !== "string" || data.token.length === 0) {
    throw new Error(`Token response from ${url} had no token field: ${JSON.stringify(data)}`);
  }
  return data.token;
}

/** A fresh, collision-resistant participant identity. */
export function generateUserIdentity(): string {
  return `user-${Date.now()}-${Math.floor(Math.random() * 10000)}`;
}
