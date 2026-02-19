"use client";

import React, { useState, useCallback } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Rnd } from 'react-rnd';
import { X, Maximize2, Minimize2, Move } from 'lucide-react';
import { ConferenceRoomLayout } from './ConferenceRoomLayout';
import type { MagicalConferenceRoomProps } from '@/types/genie';

/**
 * MagicalConferenceRoom - Draggable, resizable container for the conference experience
 * 
 * Features:
 * - Wraps content in react-rnd for drag/resize
 * - Shares layoutId with GenieLamp for morphing
 * - Three size modes: Compact, Expanded, Fullscreen
 * - Magical Lab backdrop theme
 * - Expand handle for manual resizing
 */
export const MagicalConferenceRoom: React.FC<MagicalConferenceRoomProps> = ({
  isOpen,
  onClose,
  layoutId = "genie-conference",
  defaultPosition,
  defaultSize = { width: 600, height: 400 },
  minSize = { width: 320, height: 240 },
  maxSize = { width: 1200, height: 800 },
  participants,
  localParticipant,
  roomTheme = 'magical-lab',
  className = "",
}) => {
  const [isExpanded, setIsExpanded] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [size, setSize] = useState<{ width: number | string; height: number | string }>(defaultSize);
  const [position, setPosition] = useState<{ x: number; y: number }>(
    defaultPosition || { x: window.innerWidth - 650, y: window.innerHeight - 450 }
  );

  // Calculate current dimensions
  const getCurrentDimensions = () => {
    if (isFullscreen) {
      return {
        width: window.innerWidth - 40,
        height: window.innerHeight - 40,
        x: 20,
        y: 20,
      };
    }
    if (isExpanded) {
      return {
        width: Math.min(900, window.innerWidth - 100),
        height: Math.min(600, window.innerHeight - 100),
        x: 50,
        y: 50,
      };
    }
    return {
      width: size.width,
      height: size.height,
      x: position.x,
      y: position.y,
    };
  };

  const dims = getCurrentDimensions();

  // Toggle fullscreen
  const toggleFullscreen = useCallback(() => {
    setIsFullscreen(!isFullscreen);
    if (!isFullscreen) {
      // Save current position before going fullscreen
      setPosition({ x: dims.x, y: dims.y });
    }
  }, [isFullscreen, dims.x, dims.y]);

  // Toggle expanded
  const toggleExpanded = useCallback(() => {
    setIsExpanded(!isExpanded);
    setIsFullscreen(false);
  }, [isExpanded]);

  // Handle resize
  const handleResize = useCallback((_: any, __: any, ref: any, ___: any, position: any) => {
    setSize({
      width: parseInt(ref.style.width),
      height: parseInt(ref.style.height),
    });
    setPosition({ x: position.x, y: position.y });
  }, []);

  // Handle drag
  const handleDrag = useCallback((_: any, data: any) => {
    setPosition({ x: data.x, y: data.y });
  }, []);

  if (!isOpen) return null;

  return (
    <AnimatePresence>
      {isOpen && (
        <Rnd
          default={{
            x: typeof dims.x === 'number' ? dims.x : 100,
            y: typeof dims.y === 'number' ? dims.y : 100,
            width: dims.width,
            height: dims.height,
          }}
          size={{
            width: dims.width,
            height: dims.height,
          }}
          position={isFullscreen ? { x: 20, y: 20 } : { x: dims.x, y: dims.y }}
          minWidth={minSize.width}
          minHeight={minSize.height}
          maxWidth={isFullscreen ? window.innerWidth - 40 : maxSize.width}
          maxHeight={isFullscreen ? window.innerHeight - 40 : maxSize.height}
          bounds="window"
          dragHandleClassName="conference-header"
          onResize={handleResize}
          onDrag={handleDrag}
          disableDragging={isFullscreen}
          enableResizing={!isFullscreen}
          className="z-50"
        >
          <motion.div
            layoutId={layoutId}
            initial={{ opacity: 0, scale: 0.8 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.8 }}
            transition={{ type: "spring", stiffness: 300, damping: 30 }}
            className={`w-full h-full rounded-3xl overflow-hidden shadow-2xl border-4 border-white/20 ${className}`}
          >
            {/* Header / Drag handle */}
            <div className="conference-header absolute top-0 left-0 right-0 z-30 flex items-center justify-between px-4 py-3 bg-black/40 backdrop-blur-md cursor-move">
              <div className="flex items-center gap-2">
                <Move className="w-4 h-4 text-white/60" />
                <span className="text-white font-medium text-sm">Magical Conference</span>
              </div>

              <div className="flex items-center gap-2">
                {/* Expand/Compact button */}
                <motion.button
                  whileHover={{ scale: 1.1 }}
                  whileTap={{ scale: 0.9 }}
                  onClick={toggleExpanded}
                  className="p-2 rounded-full bg-white/10 hover:bg-white/20 transition-colors"
                  title={isExpanded ? "Compact view" : "Expanded view"}
                >
                  {isExpanded ? (
                    <Minimize2 className="w-4 h-4 text-white" />
                  ) : (
                    <Maximize2 className="w-4 h-4 text-white" />
                  )}
                </motion.button>

                {/* Fullscreen button */}
                <motion.button
                  whileHover={{ scale: 1.1 }}
                  whileTap={{ scale: 0.9 }}
                  onClick={toggleFullscreen}
                  className="p-2 rounded-full bg-white/10 hover:bg-white/20 transition-colors"
                  title={isFullscreen ? "Exit fullscreen" : "Fullscreen"}
                >
                  {isFullscreen ? (
                    <Minimize2 className="w-4 h-4 text-white" />
                  ) : (
                    <Maximize2 className="w-4 h-4 text-white" />
                  )}
                </motion.button>

                {/* Close button */}
                <motion.button
                  whileHover={{ scale: 1.1 }}
                  whileTap={{ scale: 0.9 }}
                  onClick={onClose}
                  className="p-2 rounded-full bg-red-500/80 hover:bg-red-500 transition-colors"
                  title="Close conference"
                >
                  <X className="w-4 h-4 text-white" />
                </motion.button>
              </div>
            </div>

            {/* Conference content */}
            <div className="w-full h-full pt-14">
              <ConferenceRoomLayout
                participants={participants}
                localParticipant={localParticipant}
                roomTheme={roomTheme}
              />
            </div>

            {/* Resize handle indicator (bottom-right) */}
            {!isFullscreen && (
              <div className="absolute bottom-2 right-2 w-6 h-6 cursor-se-resize flex items-center justify-center z-30">
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  className="w-4 h-4 text-white/40"
                >
                  <path
                    d="M21 15v6h-6M21 8V3h-6M3 15v6h6M3 8V3h6"
                    strokeWidth="2"
                    strokeLinecap="round"
                  />
                </svg>
              </div>
            )}
          </motion.div>
        </Rnd>
      )}
    </AnimatePresence>
  );
};

export default MagicalConferenceRoom;
