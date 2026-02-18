import { useEffect, useRef, useCallback } from 'react';
import { Room, RoomEvent, Participant, Track, LocalTrack, RemoteParticipant } from 'livekit-client';
import { useConferenceStore } from './useConferenceStore';

const LIVEKIT_URL = process.env.NEXT_PUBLIC_LIVEKIT_URL || 'ws://localhost:7880';
const ROOM_NAME = 'univox-room';

export function useLiveKit() {
  const roomRef = useRef<Room | null>(null);
  const {
    setConnected,
    setConnecting,
    setError,
    addParticipant,
    removeParticipant,
    updateParticipant,
    setLocalStream,
    isCameraActive,
  } = useConferenceStore();

  const connect = useCallback(async (token: string) => {
    try {
      setConnecting(true);
      setError(null);

      const room = new Room({
        adaptiveStream: true,
        dynacast: true,
      });

      roomRef.current = room;

      // Set up event listeners
      room.on(RoomEvent.ParticipantConnected, (participant: RemoteParticipant) => {
        console.log('Participant connected:', participant.identity);
        addParticipant({
          id: participant.sid,
          name: participant.name || participant.identity,
          isSpeaking: false,
          hasCamera: participant.getTrackPublication(Track.Source.Camera) !== undefined,
          isCameraOn: participant.isCameraEnabled,
        });
      });

      room.on(RoomEvent.ParticipantDisconnected, (participant: RemoteParticipant) => {
        console.log('Participant disconnected:', participant.identity);
        removeParticipant(participant.sid);
      });

      room.on(RoomEvent.TrackSubscribed, (track, publication, participant) => {
        console.log('Track subscribed:', track.kind, 'from', participant.identity);
        if (track.kind === Track.Kind.Video) {
          updateParticipant(participant.sid, {
            hasCamera: true,
            isCameraOn: true,
            stream: new MediaStream([track.mediaStreamTrack]),
          });
        }
      });

      room.on(RoomEvent.TrackUnsubscribed, (track, publication, participant) => {
        console.log('Track unsubscribed:', track.kind, 'from', participant.identity);
        if (track.kind === Track.Kind.Video) {
          updateParticipant(participant.sid, {
            isCameraOn: false,
            stream: undefined,
          });
        }
      });

      room.on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
        speakers.forEach((speaker) => {
          updateParticipant(speaker.sid, { isSpeaking: true });
        });
        // Reset non-speakers
        const speakerIds = new Set(speakers.map((s) => s.sid));
        useConferenceStore.getState().participants.forEach((p) => {
          if (!speakerIds.has(p.id)) {
            updateParticipant(p.id, { isSpeaking: false });
          }
        });
      });

      // Connect to room
      await room.connect(LIVEKIT_URL, token);
      console.log('Connected to LiveKit room:', room.name);

      // Enable camera if active
      if (isCameraActive) {
        await room.localParticipant.enableCameraAndMicrophone();
        const videoTrack = room.localParticipant.getTrackPublication(Track.Source.Camera);
        if (videoTrack && videoTrack.track) {
          setLocalStream(new MediaStream([videoTrack.track.mediaStreamTrack]));
        }
      }

      // Add existing participants
      room.remoteParticipants.forEach((participant) => {
        addParticipant({
          id: participant.sid,
          name: participant.name || participant.identity,
          isSpeaking: false,
          hasCamera: participant.getTrackPublication(Track.Source.Camera) !== undefined,
          isCameraOn: participant.isCameraEnabled,
        });
      });

      setConnected(true);
      setConnecting(false);
    } catch (err) {
      console.error('Failed to connect to LiveKit:', err);
      setError(err instanceof Error ? err.message : 'Failed to connect');
      setConnecting(false);
    }
  }, [addParticipant, removeParticipant, updateParticipant, setLocalStream, setConnected, setConnecting, setError, isCameraActive]);

  const disconnect = useCallback(async () => {
    if (roomRef.current) {
      await roomRef.current.disconnect();
      roomRef.current = null;
      setConnected(false);
      setLocalStream(null);
    }
  }, [setConnected, setLocalStream]);

  const toggleCamera = useCallback(async () => {
    if (!roomRef.current) return;

    const localParticipant = roomRef.current.localParticipant;
    if (localParticipant.isCameraEnabled) {
      await localParticipant.setCameraEnabled(false);
      setLocalStream(null);
    } else {
      await localParticipant.setCameraEnabled(true);
      const videoTrack = localParticipant.getTrackPublication(Track.Source.Camera);
      if (videoTrack && videoTrack.track) {
        setLocalStream(new MediaStream([videoTrack.track.mediaStreamTrack]));
      }
    }
  }, [setLocalStream]);

  const toggleMicrophone = useCallback(async () => {
    if (!roomRef.current) return;

    const localParticipant = roomRef.current.localParticipant;
    await localParticipant.setMicrophoneEnabled(!localParticipant.isMicrophoneEnabled);
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      disconnect();
    };
  }, [disconnect]);

  return {
    connect,
    disconnect,
    toggleCamera,
    toggleMicrophone,
  };
}
