import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  reactStrictMode: false,   // Disable React Strict Mode because LiveKit tries to connect to the video server twice instantly, causing the "duplicate participant" error
};

export default nextConfig;
