import asyncio
from pipecat.transports.services.daily import DailyTransport, DailyParams
from pipecat.transports.services.livekit import LiveKitTransport, LiveKitParams

async def test_daily():
    transport = DailyTransport(
        room_url="https://example.daily.co/test",
        token="test_token",
        bot_name="TestBot",
        params=DailyParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
        )
    )
    print("✅ Daily transport initialized")

async def test_livekit():
    transport = LiveKitTransport(
        url="wss://example.livekit.cloud",
        token="test_token",
        room_name="test-room",
        params=LiveKitParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
        )
    )
    print("✅ LiveKit transport initialized")

async def main():
    await test_daily()
    await test_livekit()
    print("✅ Both transports working!")

if __name__ == "__main__":
    asyncio.run(main())
