"use client";

import React from 'react';
import { motion, type Variants, type Easing } from 'framer-motion';
import type { GenieAvatarProps, GenieTheme } from '@/types/genie';
import { GENIE_THEMES, GENIE_SIZES } from '@/types/genie';

/**
 * GenieAvatar - Disney-Genie-inspired cartoon avatar with lip-sync animation
 * 
 * Features:
 * - SVG-based cartoon genie character
 * - Lip-sync animation tied to `isSpeaking` prop
 * - Idle breathing/smiling state
 * - Color-coded by expertise domain
 * - Placeholder support for Lottie/GIF assets
 */
export const GenieAvatar: React.FC<GenieAvatarProps> = ({
  isSpeaking,
  name,
  expertise,
  colorTheme = 'blue',
  size = 'md',
  avatarUrl,
  isListening = false,
  className = "",
}) => {
  const theme = GENIE_THEMES[colorTheme];
  const dimensions = GENIE_SIZES[size];

  // Mouth animation variants for lip-sync
  const mouthVariants: Variants = {
    idle: {
      scaleY: 0.3,
      scaleX: 1,
      transition: { duration: 0.3 },
    },
    speaking: {
      scaleY: [0.3, 0.8, 0.4, 0.9, 0.3],
      scaleX: [1, 1.1, 1.05, 1.15, 1],
      transition: {
        duration: 0.5,
        repeat: Infinity,
        ease: "easeInOut" as Easing,
      },
    },
    listening: {
      scaleY: 0.5,
      scaleX: 1.05,
      transition: { duration: 0.3 },
    },
  };

  // Body animation variants
  const bodyVariants: Variants = {
    idle: {
      y: [0, -3, 0],
      transition: {
        duration: 2,
        repeat: Infinity,
        ease: "easeInOut" as Easing,
      },
    },
    speaking: {
      y: [0, -5, 0],
      scale: [1, 1.02, 1],
      transition: {
        duration: 0.4,
        repeat: Infinity,
        ease: "easeInOut" as Easing,
      },
    },
    listening: {
      y: 0,
      rotate: [0, -2, 2, 0],
      transition: {
        duration: 1,
        repeat: Infinity,
        ease: "easeInOut" as Easing,
      },
    },
  };

  // Glow animation
  const glowVariants: Variants = {
    idle: {
      filter: `drop-shadow(0 0 8px ${theme.glow})`,
      transition: { duration: 0.3 },
    },
    speaking: {
      filter: [
        `drop-shadow(0 0 8px ${theme.glow})`,
        `drop-shadow(0 0 20px ${theme.glow})`,
        `drop-shadow(0 0 8px ${theme.glow})`,
      ],
      transition: {
        duration: 0.5,
        repeat: Infinity,
        ease: "easeInOut" as Easing,
      },
    },
    listening: {
      filter: `drop-shadow(0 0 12px ${theme.glow})`,
      transition: { duration: 0.3 },
    },
  };

  // Eye animation
  const eyeVariants: Variants = {
    idle: {
      scaleY: 1,
      transition: { duration: 0.3 },
    },
    speaking: {
      scaleY: [1, 0.9, 1],
      transition: {
        duration: 0.5,
        repeat: Infinity,
        ease: "easeInOut" as Easing,
      },
    },
    listening: {
      scaleY: 1.1,
      transition: { duration: 0.3 },
    },
  };

  // Determine current state
  const getCurrentState = (): 'idle' | 'speaking' | 'listening' => {
    if (isSpeaking) return 'speaking';
    if (isListening) return 'listening';
    return 'idle';
  };

  const currentState = getCurrentState();

  // If custom avatar URL is provided, use it (placeholder for Lottie/GIF)
  if (avatarUrl) {
    return (
      <div
        className={`relative ${className}`}
        style={{ width: dimensions.width, height: dimensions.height }}
      >
        {/* Placeholder for custom avatar asset */}
        <motion.div
          className="w-full h-full rounded-full overflow-hidden"
          variants={bodyVariants}
          animate={currentState}
        >
          <img
            src={avatarUrl}
            alt={name}
            className="w-full h-full object-cover"
          />
        </motion.div>
        
        {/* Speaking indicator ring */}
        {isSpeaking && (
          <motion.div
            className="absolute inset-0 rounded-full border-4"
            style={{ borderColor: theme.primary }}
            animate={{
              scale: [1, 1.1, 1],
              opacity: [0.8, 0.4, 0.8],
            }}
            transition={{
              duration: 0.5,
              repeat: Infinity,
            }}
          />
        )}
      </div>
    );
  }

  return (
    <div
      className={`relative flex flex-col items-center ${className}`}
      style={{ width: dimensions.width }}
    >
      {/* Avatar container */}
      <motion.div
        className="relative"
        style={{ width: dimensions.width, height: dimensions.height }}
        variants={bodyVariants}
        animate={currentState}
      >
        {/* Glow effect */}
        <motion.div
          className="absolute inset-0"
          variants={glowVariants}
          animate={currentState}
        >
          {/* SVG Genie Avatar */}
          <svg
            viewBox="0 0 100 100"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            className="w-full h-full"
          >
            {/* Body/Cloud base */}
            <ellipse
              cx="50"
              cy="85"
              rx="35"
              ry="12"
              fill={theme.secondary}
              fillOpacity="0.5"
            />
            
            {/* Main body */}
            <path
              d="M30 85 Q30 40 50 35 Q70 40 70 85 Z"
              fill={theme.primary}
            />
            
            {/* Head */}
            <circle cx="50" cy="40" r="22" fill={theme.primary} />
            
            {/* Ears */}
            <ellipse cx="26" cy="40" rx="6" ry="8" fill={theme.primary} />
            <ellipse cx="74" cy="40" rx="6" ry="8" fill={theme.primary} />
            
            {/* Inner ears */}
            <ellipse cx="26" cy="40" rx="3" ry="5" fill={theme.secondary} />
            <ellipse cx="74" cy="40" rx="3" ry="5" fill={theme.secondary} />
            
            {/* Hair tuft */}
            <path
              d="M45 20 Q50 10 55 20 Q52 15 50 18 Q48 15 45 20"
              fill={theme.secondary}
            />
            
            {/* Eyes container */}
            <motion.g variants={eyeVariants} animate={currentState}>
              {/* Left eye */}
              <ellipse cx="42" cy="38" rx="6" ry="7" fill="white" />
              <circle cx="43" cy="38" r="3" fill="#1f2937" />
              <circle cx="44" cy="37" r="1" fill="white" />
              
              {/* Right eye */}
              <ellipse cx="58" cy="38" rx="6" ry="7" fill="white" />
              <circle cx="57" cy="38" r="3" fill="#1f2937" />
              <circle cx="58" cy="37" r="1" fill="white" />
            </motion.g>
            
            {/* Eyebrows */}
            <motion.path
              d="M36 30 Q42 28 48 30"
              stroke={theme.secondary}
              strokeWidth="2"
              strokeLinecap="round"
              fill="none"
              animate={{
                d: isSpeaking
                  ? ["M36 30 Q42 28 48 30", "M36 28 Q42 26 48 28", "M36 30 Q42 28 48 30"]
                  : isListening
                  ? "M36 28 Q42 26 48 28"
                  : "M36 30 Q42 28 48 30",
              }}
              transition={{ duration: 0.3 }}
            />
            <motion.path
              d="M52 30 Q58 28 64 30"
              stroke={theme.secondary}
              strokeWidth="2"
              strokeLinecap="round"
              fill="none"
              animate={{
                d: isSpeaking
                  ? ["M52 30 Q58 28 64 30", "M52 28 Q58 26 64 28", "M52 30 Q58 28 64 30"]
                  : isListening
                  ? "M52 28 Q58 26 64 28"
                  : "M52 30 Q58 28 64 30",
              }}
              transition={{ duration: 0.3 }}
            />
            
            {/* Nose */}
            <ellipse cx="50" cy="46" rx="3" ry="2" fill={theme.secondary} />
            
            {/* Mouth - animated for lip-sync */}
            <motion.ellipse
              cx="50"
              cy="54"
              rx="8"
              fill="white"
              variants={mouthVariants}
              animate={currentState}
              style={{ originY: 0.5 }}
            />
            
            {/* Tongue (visible when speaking) */}
            {isSpeaking && (
              <motion.ellipse
                cx="50"
                cy="56"
                rx="4"
                ry="2"
                fill="#f472b6"
                animate={{
                  scaleY: [1, 1.2, 1],
                }}
                transition={{
                  duration: 0.5,
                  repeat: Infinity,
                }}
              />
            )}
            
            {/* Magic sparkles */}
            <motion.circle
              cx="20"
              cy="30"
              r="2"
              fill={theme.secondary}
              animate={{
                opacity: [0, 1, 0],
                scale: [0.5, 1, 0.5],
              }}
              transition={{
                duration: 1.5,
                repeat: Infinity,
                delay: 0,
              }}
            />
            <motion.circle
              cx="80"
              cy="25"
              r="1.5"
              fill={theme.secondary}
              animate={{
                opacity: [0, 1, 0],
                scale: [0.5, 1, 0.5],
              }}
              transition={{
                duration: 1.5,
                repeat: Infinity,
                delay: 0.5,
              }}
            />
            <motion.circle
              cx="85"
              cy="50"
              r="1"
              fill={theme.secondary}
              animate={{
                opacity: [0, 1, 0],
                scale: [0.5, 1, 0.5],
              }}
              transition={{
                duration: 1.5,
                repeat: Infinity,
                delay: 1,
              }}
            />
          </svg>
        </motion.div>
        
        {/* Speaking indicator ring */}
        {isSpeaking && (
          <motion.div
            className="absolute inset-0 rounded-full border-4 pointer-events-none"
            style={{ borderColor: theme.primary }}
            animate={{
              scale: [1, 1.15, 1],
              opacity: [0.8, 0.3, 0.8],
            }}
            transition={{
              duration: 0.5,
              repeat: Infinity,
            }}
          />
        )}
        
        {/* Listening indicator */}
        {isListening && !isSpeaking && (
          <motion.div
            className="absolute -bottom-1 left-1/2 transform -translate-x-1/2 px-2 py-0.5 rounded-full text-xs font-bold text-white"
            style={{ backgroundColor: theme.primary }}
            animate={{
              scale: [1, 1.05, 1],
            }}
            transition={{
              duration: 1,
              repeat: Infinity,
            }}
          >
            👂
          </motion.div>
        )}
      </motion.div>
      
      {/* Name label */}
      <div className="mt-2 text-center">
        <p className="text-sm font-bold text-gray-800 truncate max-w-full">
          {name}
        </p>
        {expertise && (
          <p
            className="text-xs font-medium truncate max-w-full"
            style={{ color: theme.primary }}
          >
            {expertise}
          </p>
        )}
      </div>
    </div>
  );
};

export default GenieAvatar;
