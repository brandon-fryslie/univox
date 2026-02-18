import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export interface Participant {
  id: string;
  name: string;
  isSpeaking: boolean;
  hasCamera: boolean;
  isCameraOn: boolean;
  stream?: MediaStream;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: Date;
}

type ConferenceState = 'collapsed' | 'default' | 'expanded' | 'fullscreen';

interface ConferenceStore {
  // Connection state
  isConnected: boolean;
  isConnecting: boolean;
  error: string | null;
  
  // Conference state
  conferenceState: ConferenceState;
  participants: Participant[];
  messages: ChatMessage[];
  
  // Local user state
  isMicActive: boolean;
  isCameraActive: boolean;
  localStream: MediaStream | null;
  
  // Actions
  setConnected: (connected: boolean) => void;
  setConnecting: (connecting: boolean) => void;
  setError: (error: string | null) => void;
  setConferenceState: (state: ConferenceState) => void;
  addParticipant: (participant: Participant) => void;
  removeParticipant: (id: string) => void;
  updateParticipant: (id: string, updates: Partial<Participant>) => void;
  addMessage: (message: ChatMessage) => void;
  toggleMic: () => void;
  toggleCamera: () => void;
  setLocalStream: (stream: MediaStream | null) => void;
  clearMessages: () => void;
}

export const useConferenceStore = create<ConferenceStore>()(
  persist(
    (set, get) => ({
      // Initial state
      isConnected: false,
      isConnecting: false,
      error: null,
      conferenceState: 'default',
      participants: [],
      messages: [],
      isMicActive: false,
      isCameraActive: false,
      localStream: null,
      
      // Actions
      setConnected: (connected) => set({ isConnected: connected }),
      setConnecting: (connecting) => set({ isConnecting: connecting }),
      setError: (error) => set({ error }),
      setConferenceState: (state) => set({ conferenceState: state }),
      
      addParticipant: (participant) =>
        set((state) => ({
          participants: [...state.participants, participant],
        })),
      
      removeParticipant: (id) =>
        set((state) => ({
          participants: state.participants.filter((p) => p.id !== id),
        })),
      
      updateParticipant: (id, updates) =>
        set((state) => ({
          participants: state.participants.map((p) =>
            p.id === id ? { ...p, ...updates } : p
          ),
        })),
      
      addMessage: (message) =>
        set((state) => ({
          messages: [...state.messages, message],
        })),
      
      toggleMic: () =>
        set((state) => ({ isMicActive: !state.isMicActive })),
      
      toggleCamera: () =>
        set((state) => ({ isCameraActive: !state.isCameraActive })),
      
      setLocalStream: (stream) => set({ localStream: stream }),
      
      clearMessages: () => set({ messages: [] }),
    }),
    {
      name: 'conference-storage',
      partialize: (state) => ({
        conferenceState: state.conferenceState,
        isMicActive: state.isMicActive,
        isCameraActive: state.isCameraActive,
      }),
    }
  )
);
