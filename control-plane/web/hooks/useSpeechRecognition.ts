/**
 * Speech Recognition Hook
 *
 * Handles browser-based speech recognition for:
 * - Wake word detection
 * - Keyword spotting for interruptions
 * - Continuous listening when armed
 */

import { useRef, useCallback, useState, useEffect } from 'react';

export interface SpeechRecognitionConfig {
  wakeWords?: string[];
  interruptWords?: string[];
  language?: string;
  continuous?: boolean;
  interimResults?: boolean;
}

export interface SpeechRecognitionState {
  isListening: boolean;
  isArmed: boolean;
  transcript: string;
  confidence: number;
  lastDetectedWord: string | null;
  error: string | null;
}

export interface SpeechRecognitionCallbacks {
  onWakeWord?: (word: string) => void;
  onInterruptWord?: (word: string) => void;
  onTranscript?: (text: string, isFinal: boolean) => void;
  onError?: (error: string) => void;
}

export function useSpeechRecognition(
  config: SpeechRecognitionConfig = {},
  callbacks: SpeechRecognitionCallbacks = {}
) {
  const recognitionRef = useRef<SpeechRecognition | null>(null);
  const isArmedRef = useRef(false);

  const [state, setState] = useState<SpeechRecognitionState>({
    isListening: false,
    isArmed: false,
    transcript: '',
    confidence: 0,
    lastDetectedWord: null,
    error: null,
  });

  const wakeWords = config.wakeWords || [
    'start',
    'hi genie',
    'genie',
    'hey genie',
    'hello genie',
    'abracadabra',
  ];

  const interruptWords = config.interruptWords || ['stop', 'wait', 'hold on', 'quiet', 'shut up'];

  // Check if browser supports SpeechRecognition
  const isSupported = useCallback((): boolean => {
    if (typeof window === 'undefined') return false;
    return !!(window.SpeechRecognition || window.webkitSpeechRecognition);
  }, []);

  // Start recognition
  const startListening = useCallback(() => {
    if (typeof window === 'undefined' || !isSupported()) {
      setState((prev) => ({ ...prev, error: 'Speech recognition not supported' }));
      return;
    }

    if (recognitionRef.current) {
      recognitionRef.current.stop();
    }

    const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition;
    const recognition = new SpeechRecognitionAPI();

    recognition.continuous = config.continuous ?? true;
    recognition.interimResults = config.interimResults ?? true;
    recognition.lang = config.language || 'en-US';

    recognition.onstart = () => {
      console.log('[SpeechRecognition] Started');
      setState((prev) => ({ ...prev, isListening: true, error: null }));
    };

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      const results = event.results;
      const lastResult = results[results.length - 1];
      const transcript = lastResult[0].transcript.toLowerCase().trim();
      const isFinal = lastResult.isFinal;
      const confidence = lastResult[0].confidence;

      setState((prev) => ({
        ...prev,
        transcript,
        confidence,
      }));

      callbacks.onTranscript?.(transcript, isFinal);

      // Check for interrupt words (always active)
      const interruptWord = interruptWords.find((w) => transcript.includes(w));
      if (interruptWord && isFinal) {
        console.log('[SpeechRecognition] Interrupt word detected:', interruptWord);
        setState((prev) => ({ ...prev, lastDetectedWord: interruptWord }));
        callbacks.onInterruptWord?.(interruptWord);
        return;
      }

      // Check for wake words (only when armed)
      if (isArmedRef.current && isFinal) {
        const wakeWord = wakeWords.find((w) => transcript.includes(w));
        if (wakeWord) {
          console.log('[SpeechRecognition] Wake word detected:', wakeWord);
          setState((prev) => ({ ...prev, lastDetectedWord: wakeWord }));
          callbacks.onWakeWord?.(wakeWord);
        }
      }
    };

    recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
      console.error('[SpeechRecognition] Error:', event.error);
      setState((prev) => ({ ...prev, error: event.error, isListening: false }));
      callbacks.onError?.(event.error);
    };

    recognition.onend = () => {
      console.log('[SpeechRecognition] Ended');
      setState((prev) => ({ ...prev, isListening: false }));

      // Auto-restart if still armed
      if (isArmedRef.current) {
        try {
          recognition.start();
        } catch (e) {
          console.error('[SpeechRecognition] Failed to restart:', e);
        }
      }
    };

    recognitionRef.current = recognition;

    try {
      recognition.start();
    } catch (e) {
      console.error('[SpeechRecognition] Failed to start:', e);
    }
  }, [config.continuous, config.interimResults, config.language, wakeWords, interruptWords, callbacks]);

  // Stop recognition
  const stopListening = useCallback(() => {
    if (recognitionRef.current) {
      recognitionRef.current.stop();
      recognitionRef.current = null;
    }
    setState((prev) => ({ ...prev, isListening: false }));
  }, []);

  // Arm/disarm wake word detection
  const setArmed = useCallback(
    (armed: boolean) => {
      isArmedRef.current = armed;
      setState((prev) => ({ ...prev, isArmed: armed }));

      if (armed && !state.isListening) {
        startListening();
      } else if (!armed && state.isListening) {
        stopListening();
      }
    },
    [state.isListening, startListening, stopListening]
  );

  // Cleanup
  useEffect(() => {
    return () => {
      stopListening();
    };
  }, [stopListening]);

  return {
    state,
    isSupported: isSupported(),
    startListening,
    stopListening,
    setArmed,
  };
}
