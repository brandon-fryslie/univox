import { create } from 'zustand';
import { persist } from 'zustand/middleware';

// Comprehensive TypeScript interfaces for survey data
export interface SurveyAnswer {
  questionId: string;
  questionText: string;
  selectedOptionId: string;
  selectedOptionText: string;
  timestamp: number;
}

export interface SurveySession {
  sessionId: string;
  childName?: string;
  age?: number;
  startTime: number;
  endTime?: number;
  answers: SurveyAnswer[];
  isComplete: boolean;
}

interface SurveyState {
  // Current active session
  currentSession: SurveySession | null;
  
  // Historical sessions (for persistence)
  sessions: SurveySession[];
  
  // Actions
  startSession: (childName?: string, age?: number) => void;
  addAnswer: (answer: Omit<SurveyAnswer, 'timestamp'>) => void;
  completeSession: () => void;
  submitAnswers: () => Promise<void>;
  clearCurrentSession: () => void;
  getSessionProgress: () => number;
}

export const useSurveyStore = create<SurveyState>()(
  persist(
    (set, get) => ({
      // Initial state
      currentSession: null,
      sessions: [],

      // Start a new survey session
      startSession: (childName?: string, age?: number) => {
        const newSession: SurveySession = {
          sessionId: `session-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`,
          childName,
          age,
          startTime: Date.now(),
          answers: [],
          isComplete: false,
        };
        
        set({ currentSession: newSession });
        console.log('[SurveyStore] New session started:', newSession.sessionId);
      },

      // Add an answer to the current session
      addAnswer: (answer: Omit<SurveyAnswer, 'timestamp'>) => {
        const { currentSession } = get();
        
        if (!currentSession) {
          console.error('[SurveyStore] Cannot add answer: No active session');
          return;
        }

        const fullAnswer: SurveyAnswer = {
          ...answer,
          timestamp: Date.now(),
        };

        set({
          currentSession: {
            ...currentSession,
            answers: [...currentSession.answers, fullAnswer],
          },
        });

        console.log('[SurveyStore] Answer added:', fullAnswer);
      },

      // Mark current session as complete
      completeSession: () => {
        const { currentSession, sessions } = get();
        
        if (!currentSession) {
          console.error('[SurveyStore] Cannot complete: No active session');
          return;
        }

        const completedSession: SurveySession = {
          ...currentSession,
          endTime: Date.now(),
          isComplete: true,
        };

        set({
          currentSession: completedSession,
          sessions: [...sessions, completedSession],
        });

        console.log('[SurveyStore] Session completed:', completedSession.sessionId);
      },

      // Submit answers - serializes to JSON and outputs to console
      submitAnswers: async () => {
        const { currentSession } = get();
        
        if (!currentSession) {
          console.error('[SurveyStore] Cannot submit: No active session');
          throw new Error('No active session to submit');
        }

        if (!currentSession.isComplete) {
          console.warn('[SurveyStore] Submitting incomplete session');
        }

        // Prepare the complete answer object
        const submissionData = {
          session: currentSession,
          metadata: {
            submittedAt: Date.now(),
            totalQuestions: currentSession.answers.length,
            duration: currentSession.endTime 
              ? currentSession.endTime - currentSession.startTime 
              : Date.now() - currentSession.startTime,
          },
        };

        // Serialize to JSON
        const jsonPayload = JSON.stringify(submissionData, null, 2);
        
        console.log('[SurveyStore] ==========================================');
        console.log('[SurveyStore] SUBMITTING SURVEY ANSWERS');
        console.log('[SurveyStore] ==========================================');
        console.log('[SurveyStore] Session ID:', currentSession.sessionId);
        console.log('[SurveyStore] Child Name:', currentSession.childName || 'Not provided');
        console.log('[SurveyStore] Age:', currentSession.age || 'Not provided');
        console.log('[SurveyStore] Total Answers:', currentSession.answers.length);
        console.log('[SurveyStore] JSON Payload:');
        console.log(jsonPayload);
        console.log('[SurveyStore] ==========================================');
        console.log('[SurveyStore] Ready for API integration - POST to /api/survey/submit');
        console.log('[SurveyStore] ==========================================');

        // TODO: Future API integration
        // const response = await fetch('/api/survey/submit', {
        //   method: 'POST',
        //   headers: { 'Content-Type': 'application/json' },
        //   body: jsonPayload,
        // });
        // if (!response.ok) throw new Error('Submission failed');

        // Simulate network delay for demonstration
        await new Promise(resolve => setTimeout(resolve, 500));
        
        console.log('[SurveyStore] Submission simulated successfully');
      },

      // Clear the current session
      clearCurrentSession: () => {
        set({ currentSession: null });
        console.log('[SurveyStore] Current session cleared');
      },

      // Get progress percentage
      getSessionProgress: () => {
        const { currentSession } = get();
        if (!currentSession) return 0;
        
        // Assuming a typical survey has 10 questions
        // This can be adjusted based on actual quiz length
        const typicalLength = 10;
        return Math.min(
          Math.round((currentSession.answers.length / typicalLength) * 100),
          100
        );
      },
    }),
    {
      name: 'survey-storage', // LocalStorage key
      partialize: (state) => ({ 
        sessions: state.sessions,
        currentSession: state.currentSession 
      }),
    }
  )
);

// Selector hooks for optimized re-renders
export const useCurrentSession = () => useSurveyStore((state) => state.currentSession);
export const useSessionAnswers = () => useSurveyStore((state) => state.currentSession?.answers || []);
export const useIsSurveyComplete = () => useSurveyStore((state) => state.currentSession?.isComplete || false);
