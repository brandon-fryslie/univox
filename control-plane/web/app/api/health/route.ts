import { NextResponse } from 'next/server'

// Disable body parsing for minimal overhead
export const dynamic = 'force-static' // Optional: cache healthcheck response
export const revalidate = 0            // Always fresh

export async function GET() {
  // Optional: Add lightweight dependency checks here
  // await redis.ping().catch(() => { throw new Error('Redis down') })

  return NextResponse.json(
    { 
      status: 'ok', 
      timestamp: new Date().toISOString(),
      // version: process.env.NEXT_PUBLIC_APP_VERSION 
    },
    { status: 200 }
  )
}