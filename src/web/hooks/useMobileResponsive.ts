/**
 * Mobile Responsive Hook
 *
 * Features:
 * - Detect mobile devices (< 768px)
 * - Auto-resize floating window for mobile
 * - Adjust layout based on screen size
 * - Handle orientation changes
 */

import { useState, useEffect, useCallback } from 'react';

export interface MobileResponsiveState {
  /** Whether device is mobile */
  isMobile: boolean;
  /** Current screen width */
  width: number;
  /** Current screen height */
  height: number;
  /** Current orientation */
  orientation: 'portrait' | 'landscape';
  /** Safe area insets for notched devices */
  safeAreaInsets: {
    top: number;
    bottom: number;
    left: number;
    right: number;
  };
}

export interface WindowDimensions {
  width: number;
  height: number;
}

const MOBILE_BREAKPOINT = 768;

export function useMobileResponsive() {
  const [state, setState] = useState<MobileResponsiveState>({
    isMobile: false,
    width: typeof window !== 'undefined' ? window.innerWidth : 1024,
    height: typeof window !== 'undefined' ? window.innerHeight : 768,
    orientation: 'portrait',
    safeAreaInsets: { top: 0, bottom: 0, left: 0, right: 0 },
  });

  const updateDimensions = useCallback(() => {
    const width = window.innerWidth;
    const height = window.innerHeight;

    // Get safe area insets for notched devices
    const safeAreaTop = parseInt(
      getComputedStyle(document.documentElement).getPropertyValue('--sat') || '0'
    );
    const safeAreaBottom = parseInt(
      getComputedStyle(document.documentElement).getPropertyValue('--sab') || '0'
    );
    const safeAreaLeft = parseInt(
      getComputedStyle(document.documentElement).getPropertyValue('--sal') || '0'
    );
    const safeAreaRight = parseInt(
      getComputedStyle(document.documentElement).getPropertyValue('--sar') || '0'
    );

    setState({
      isMobile: width < MOBILE_BREAKPOINT,
      width,
      height,
      orientation: width > height ? 'landscape' : 'portrait',
      safeAreaInsets: {
        top: safeAreaTop,
        bottom: safeAreaBottom,
        left: safeAreaLeft,
        right: safeAreaRight,
      },
    });
  }, []);

  useEffect(() => {
    // Initial check
    updateDimensions();

    // Listen for resize events
    window.addEventListener('resize', updateDimensions);
    window.addEventListener('orientationchange', updateDimensions);

    return () => {
      window.removeEventListener('resize', updateDimensions);
      window.removeEventListener('orientationchange', updateDimensions);
    };
  }, [updateDimensions]);

  /**
   * Calculate optimal window dimensions for mobile
   */
  const getMobileWindowDimensions = useCallback((): WindowDimensions => {
    if (!state.isMobile) {
      return { width: 765, height: 510 }; // Default desktop size
    }

    // Mobile: full width minus padding, comfortable height
    const padding = 32; // 16px on each side
    const width = state.width - padding;
    const height = Math.min(state.height * 0.7, 600); // Max 70% of screen height

    return { width, height };
  }, [state.isMobile, state.width, state.height]);

  /**
   * Get responsive styles for the floating window
   */
  const getResponsiveWindowStyles = useCallback(() => {
    const dims = getMobileWindowDimensions();

    if (state.isMobile) {
      return {
        position: 'fixed' as const,
        top: '50%',
        left: '50%',
        transform: 'translate(-50%, -50%)',
        width: dims.width,
        height: dims.height,
        borderRadius: '1.5rem',
        margin: 0,
      };
    }

    // Desktop: floating window
    return {
      position: 'absolute' as const,
      bottom: '110%',
      right: 0,
      width: dims.width,
      height: dims.height,
      borderRadius: '2rem',
    };
  }, [state.isMobile, getMobileWindowDimensions]);

  return {
    ...state,
    getMobileWindowDimensions,
    getResponsiveWindowStyles,
  };
}
