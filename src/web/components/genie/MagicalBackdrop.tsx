"use client";

import React from 'react';
import { motion } from 'framer-motion';
import type { MagicalBackdropProps, RoomTheme } from '@/types/genie';
import { getRoomThemeColors } from '@/types/genie';

/**
 * MagicalBackdrop - Animated background for the conference room
 * 
 * Themes:
 * - Magical Lab: Purple/pink gradients with bubbling potion effects
 * - Cloud Palace: Soft blues with floating cloud particles
 * - Starlight: Dark blues with twinkling star particles
 */
export const MagicalBackdrop: React.FC<MagicalBackdropProps> = ({
  theme,
  showParticles = true,
  className = "",
}) => {
  const colors = getRoomThemeColors(theme);

  // Generate particles based on theme
  const renderParticles = () => {
    if (!showParticles) return null;

    const particleCount = theme === 'starlight' ? 30 : 15;
    const particles = [];

    for (let i = 0; i < particleCount; i++) {
      const size = Math.random() * 6 + 2;
      const left = Math.random() * 100;
      const delay = Math.random() * 5;
      const duration = Math.random() * 4 + 4;

      particles.push(
        <motion.div
          key={`particle-${i}`}
          className="absolute rounded-full"
          style={{
            width: size,
            height: size,
            left: `${left}%`,
            backgroundColor: colors.particleColor,
          }}
          initial={{ 
            bottom: -20, 
            opacity: 0,
            scale: 0,
          }}
          animate={{
            bottom: ['0%', '100%'],
            opacity: [0, 1, 1, 0],
            scale: [0.5, 1, 1, 0.5],
            x: [0, Math.random() * 40 - 20, Math.random() * 40 - 20, 0],
          }}
          transition={{
            duration,
            delay,
            repeat: Infinity,
            ease: "linear",
          }}
        />
      );
    }

    return particles;
  };

  // Render theme-specific decorative elements
  const renderDecorations = () => {
    switch (theme) {
      case 'magical-lab':
        return (
          <>
            {/* Bubbles */}
            {[...Array(8)].map((_, i) => (
              <motion.div
                key={`bubble-${i}`}
                className="absolute rounded-full border border-white/20"
                style={{
                  width: Math.random() * 60 + 20,
                  height: Math.random() * 60 + 20,
                  left: `${Math.random() * 80 + 10}%`,
                  top: `${Math.random() * 80 + 10}%`,
                }}
                animate={{
                  y: [0, -20, 0],
                  scale: [1, 1.1, 1],
                  opacity: [0.1, 0.3, 0.1],
                }}
                transition={{
                  duration: 3 + Math.random() * 2,
                  repeat: Infinity,
                  delay: Math.random() * 2,
                }}
              />
            ))}
            {/* Magic circles */}
            <motion.div
              className="absolute top-10 right-10 w-32 h-32 rounded-full border-2 border-white/10"
              animate={{ rotate: 360 }}
              transition={{ duration: 20, repeat: Infinity, ease: "linear" }}
            />
            <motion.div
              className="absolute top-14 right-14 w-24 h-24 rounded-full border border-white/10"
              animate={{ rotate: -360 }}
              transition={{ duration: 15, repeat: Infinity, ease: "linear" }}
            />
          </>
        );

      case 'cloud-palace':
        return (
          <>
            {/* Clouds */}
            {[...Array(5)].map((_, i) => (
              <motion.div
                key={`cloud-${i}`}
                className="absolute"
                style={{
                  left: `${Math.random() * 80}%`,
                  top: `${Math.random() * 60}%`,
                }}
                animate={{
                  x: [0, 30, 0],
                  opacity: [0.3, 0.5, 0.3],
                }}
                transition={{
                  duration: 8 + Math.random() * 4,
                  repeat: Infinity,
                  delay: Math.random() * 3,
                }}
              >
                <svg width="80" height="40" viewBox="0 0 80 40" fill="none">
                  <ellipse cx="20" cy="25" rx="20" ry="12" fill="white" fillOpacity="0.3" />
                  <ellipse cx="40" cy="20" rx="25" ry="15" fill="white" fillOpacity="0.4" />
                  <ellipse cx="60" cy="25" rx="18" ry="10" fill="white" fillOpacity="0.3" />
                </svg>
              </motion.div>
            ))}
          </>
        );

      case 'starlight':
        return (
          <>
            {/* Twinkling stars */}
            {[...Array(20)].map((_, i) => (
              <motion.div
                key={`star-${i}`}
                className="absolute"
                style={{
                  left: `${Math.random() * 100}%`,
                  top: `${Math.random() * 100}%`,
                  width: 2,
                  height: 2,
                  backgroundColor: 'white',
                  borderRadius: '50%',
                }}
                animate={{
                  opacity: [0.2, 1, 0.2],
                  scale: [1, 1.5, 1],
                }}
                transition={{
                  duration: 1 + Math.random() * 2,
                  repeat: Infinity,
                  delay: Math.random() * 3,
                }}
              />
            ))}
            {/* Shooting star */}
            <motion.div
              className="absolute w-20 h-0.5 bg-gradient-to-r from-transparent via-white to-transparent"
              style={{ top: '20%', left: '-20%' }}
              animate={{
                left: ['-20%', '120%'],
                opacity: [0, 1, 0],
              }}
              transition={{
                duration: 2,
                repeat: Infinity,
                repeatDelay: 8,
                ease: "easeIn",
              }}
            />
          </>
        );

      default:
        return null;
    }
  };

  return (
    <div
      className={`absolute inset-0 overflow-hidden ${className}`}
      style={{
        background: colors.background,
      }}
    >
      {/* Base gradient overlay */}
      <div 
        className="absolute inset-0 opacity-50"
        style={{
          background: `radial-gradient(circle at 50% 50%, transparent 0%, rgba(0,0,0,0.3) 100%)`,
        }}
      />

      {/* Theme decorations */}
      {renderDecorations()}

      {/* Floating particles */}
      {renderParticles()}

      {/* Vignette effect */}
      <div 
        className="absolute inset-0 pointer-events-none"
        style={{
          background: `radial-gradient(circle at 50% 50%, transparent 40%, rgba(0,0,0,0.4) 100%)`,
        }}
      />

      {/* Subtle border glow */}
      <div 
        className="absolute inset-0 pointer-events-none"
        style={{
          boxShadow: `inset 0 0 60px ${colors.borderColor}`,
        }}
      />
    </div>
  );
};

export default MagicalBackdrop;
