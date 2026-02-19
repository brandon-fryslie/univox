"use client";

import React from 'react';
import { motion, type Variants } from 'framer-motion';
import { Sparkles } from 'lucide-react';
import type { GenieLampProps } from '@/types/genie';

/**
 * GenieLamp - Floating magical lamp trigger icon
 * 
 * Features:
 * - Gentle floating animation (y: [0, -10, 0])
 * - Glowing drop-shadow pulse effect
 * - Notification badge support
 * - Click to expand into Conference Room (uses layoutId)
 */
export const GenieLamp: React.FC<GenieLampProps> = ({
  isOpen,
  onToggle,
  layoutId = "genie-conference",
  hasNotifications = 0,
  className = "",
}) => {
  // Floating animation variants
  const floatVariants: Variants = {
    animate: {
      y: [0, -10, 0],
      transition: {
        duration: 2,
        repeat: Infinity,
        ease: "easeInOut" as const,
      },
    },
  };

  // Glow pulse animation variants
  const glowVariants: Variants = {
    animate: {
      filter: [
        "drop-shadow(0 0 8px rgba(249, 115, 22, 0.6))",
        "drop-shadow(0 0 20px rgba(249, 115, 22, 0.9))",
        "drop-shadow(0 0 8px rgba(249, 115, 22, 0.6))",
      ],
      transition: {
        duration: 1.5,
        repeat: Infinity,
        ease: "easeInOut" as const,
      },
    },
  };

  // Sparkle animation
  const sparkleVariants: Variants = {
    animate: {
      opacity: [0, 1, 0],
      scale: [0.5, 1.3, 0.5],
      rotate: [0, 180, 360],
      transition: {
        duration: 2,
        repeat: Infinity,
        delay: 1.5,
      },
    },
  };

  // Lamp body gradient animation
  const lampGradientVariants: Variants = {
    animate: {
      background: [
        "linear-gradient(135deg, #D97706 0%, #F59E0B 50%, #FBBF24 100%)",
        "linear-gradient(135deg, #F59E0B 0%, #FBBF24 50%, #FCD34D 100%)",
        "linear-gradient(135deg, #D97706 0%, #F59E0B 50%, #FBBF24 100%)",
      ],
      transition: {
        duration: 3,
        repeat: Infinity,
        ease: "easeInOut" as const,
      },
    },
  };

  if (isOpen) return null;

  return (
    <motion.button
      layoutId={layoutId}
      onClick={onToggle}
      className={`fixed bottom-6 right-6 z-50 ${className}`}
      initial={{ opacity: 0, scale: 0.8 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.8 }}
      transition={{ type: "spring", stiffness: 300, damping: 25 }}
      whileHover={{ scale: 1.05 }}
      whileTap={{ scale: 0.95 }}
      aria-label="Open magical conference room"
    >
      {/* Floating container */}
      <motion.div
        variants={floatVariants}
        animate="animate"
        className="relative"
      >
        {/* Glow effect container */}
        <motion.div
          variants={glowVariants}
          animate="animate"
          className="relative"
        >
          {/* Lamp base */}
          <motion.div
            variants={lampGradientVariants}
            animate="animate"
            className="w-20 h-20 rounded-full flex items-center justify-center border-4 border-white shadow-lg"
            style={{
              boxShadow: "0 8px 32px rgba(217, 119, 6, 0.4)",
            }}
          >
            {/* Lamp icon */}
            <svg
              viewBox="0 0 48 48"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              className="w-10 h-10 text-white"
            >
              {/* Lamp body */}
              <path
                d="M24 8C24 8 16 14 16 22C16 28 20 32 24 32C28 32 32 28 32 22C32 14 24 8 24 8Z"
                fill="currentColor"
                fillOpacity="0.9"
              />
              {/* Lamp base */}
              <ellipse
                cx="24"
                cy="36"
                rx="10"
                ry="4"
                fill="currentColor"
                fillOpacity="0.7"
              />
              {/* Lamp spout */}
              <path
                d="M30 20C30 20 36 18 38 22C40 26 36 30 32 28"
                stroke="currentColor"
                strokeWidth="3"
                strokeLinecap="round"
                fill="none"
              />
              {/* Handle */}
              <path
                d="M18 20C18 20 12 18 10 22C8 26 12 30 16 28"
                stroke="currentColor"
                strokeWidth="3"
                strokeLinecap="round"
                fill="none"
              />
              {/* Magic sparkles on lamp */}
              <circle cx="20" cy="16" r="1.5" fill="white" fillOpacity="0.8" />
              <circle cx="28" cy="18" r="1" fill="white" fillOpacity="0.6" />
            </svg>
          </motion.div>

          {/* Outer glow ring */}
          <motion.div
            className="absolute inset-0 rounded-full border-2 border-yellow-300"
            animate={{
              scale: [1, 1.1, 1],
              opacity: [0.5, 0.2, 0.5],
            }}
            transition={{
              duration: 2,
              repeat: Infinity,
              ease: "easeInOut",
            }}
          />
        </motion.div>

        {/* Sparkle effect */}
        <motion.div
          variants={sparkleVariants}
          animate="animate"
          className="absolute -top-2 -right-2 text-yellow-300"
        >
          <Sparkles className="w-5 h-5" />
        </motion.div>

        {/* Secondary sparkle */}
        <motion.div
          animate={{
            opacity: [0, 1, 0],
            scale: [0.3, 1, 0.3],
            x: [0, -5, 0],
            y: [0, -5, 0],
          }}
          transition={{
            duration: 2.5,
            repeat: Infinity,
            delay: 0.5,
          }}
          className="absolute top-0 -left-3 text-yellow-200 text-lg"
        >
          ✨
        </motion.div>

        {/* Notification badge */}
        {hasNotifications > 0 && (
          <motion.div
            initial={{ scale: 0 }}
            animate={{ scale: 1 }}
            className="absolute -top-1 -right-1 w-6 h-6 bg-red-500 rounded-full border-2 border-white flex items-center justify-center shadow-md"
          >
            <span className="text-xs text-white font-bold">
              {hasNotifications > 9 ? "9+" : hasNotifications}
            </span>
          </motion.div>
        )}
      </motion.div>

      {/* Tooltip hint */}
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 2 }}
        className="absolute -top-10 left-1/2 transform -translate-x-1/2 whitespace-nowrap"
      >
        <div className="bg-gray-900 text-white text-xs px-3 py-1.5 rounded-full shadow-lg">
          Click to summon the genies! 🧞
        </div>
        {/* Tooltip arrow */}
        <div className="absolute -bottom-1 left-1/2 transform -translate-x-1/2 w-2 h-2 bg-gray-900 rotate-45" />
      </motion.div>
    </motion.button>
  );
};

export default GenieLamp;
