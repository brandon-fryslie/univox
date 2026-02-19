"use client";

import React from 'react';
import { motion } from 'framer-motion';
import { Video, VideoOff, Mic, MicOff } from 'lucide-react';
import { GenieAvatar } from './GenieAvatar';
import type { ParticipantTileProps, ConferenceParticipant, LocalParticipant, LayoutType } from '@/types/genie';

/**
 * ParticipantTile - Individual participant card in the conference
 * 
 * Shows either:
 * - GenieAvatar when camera is off
 * - Video feed when camera is on
 * - Speaking indicators
 * - Name and expertise labels
 */
export const ParticipantTile: React.FC<ParticipantTileProps> = ({
  participant,
  isLocal = false,
  layoutType,
  className = "",
}) => {
  // Determine tile sizing based on layout
  const getTileClasses = (): string => {
    switch (layoutType) {
      case 'single':
        return 'w-full h-full';
      case 'split':
        return 'w-full h-full';
      case 'grid-2x2':
        return 'w-full h-full';
      case 'masonry':
        return 'w-full h-48';
      default:
        return 'w-full h-full';
    }
  };

  // Check if participant has camera on
  const hasCameraOn = isLocal 
    ? (participant as LocalParticipant).hasCamera && (participant as LocalParticipant).isCameraOn
    : (participant as ConferenceParticipant).hasCamera && (participant as ConferenceParticipant).isCameraOn;

  const isSpeaking = participant.isSpeaking;

  return (
    <motion.div
      layout
      className={`relative rounded-2xl overflow-hidden bg-gray-900/50 backdrop-blur-sm ${getTileClasses()} ${className}`}
      initial={{ opacity: 0, scale: 0.8 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.8 }}
      transition={{ type: "spring", stiffness: 300, damping: 25 }}
    >
      {/* Speaking indicator ring */}
      {isSpeaking && (
        <motion.div
          className="absolute inset-0 rounded-2xl border-4 border-lime-400 z-10 pointer-events-none"
          animate={{
            opacity: [0.6, 1, 0.6],
            scale: [1, 1.02, 1],
          }}
          transition={{
            duration: 0.8,
            repeat: Infinity,
          }}
        />
      )}

      {/* Content - Video or Avatar */}
      <div className="relative w-full h-full flex items-center justify-center">
        {hasCameraOn && participant.stream ? (
          // Video feed
          <video
            autoPlay
            playsInline
            muted={isLocal}
            className="w-full h-full object-cover"
            ref={(el) => {
              if (el && participant.stream) {
                el.srcObject = participant.stream;
              }
            }}
          />
        ) : (
          // Genie Avatar
          <div className="flex flex-col items-center justify-center p-4">
            {isLocal ? (
              // Local user - simple avatar
              <div className="relative">
                <div className="w-24 h-24 rounded-full bg-gradient-to-br from-blue-500 to-purple-600 flex items-center justify-center text-white text-3xl font-bold">
                  {participant.name.charAt(0).toUpperCase()}
                </div>
                {isSpeaking && (
                  <motion.div
                    className="absolute inset-0 rounded-full border-4 border-lime-400"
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
            ) : (
              // Remote participant - Genie avatar
              <GenieAvatar
                isSpeaking={isSpeaking}
                name={participant.name}
                expertise={(participant as ConferenceParticipant).expertise}
                colorTheme={(participant as ConferenceParticipant).avatarColor}
                size="lg"
                avatarUrl={(participant as ConferenceParticipant).avatarUrl}
              />
            )}
          </div>
        )}
      </div>

      {/* Info overlay */}
      <div className="absolute bottom-0 left-0 right-0 p-3 bg-gradient-to-t from-black/70 to-transparent">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            {/* Name */}
            <span className="text-white font-medium text-sm truncate max-w-[120px]">
              {participant.name} {isLocal && '(You)'}
            </span>
            
            {/* Speaking indicator */}
            {isSpeaking && (
              <motion.div
                className="flex gap-0.5"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
              >
                {[...Array(3)].map((_, i) => (
                  <motion.div
                    key={i}
                    className="w-1 bg-lime-400 rounded-full"
                    animate={{
                      height: [4, 12, 4],
                    }}
                    transition={{
                      duration: 0.4,
                      repeat: Infinity,
                      delay: i * 0.1,
                    }}
                  />
                ))}
              </motion.div>
            )}
          </div>

          {/* Status icons */}
          <div className="flex items-center gap-1">
            {/* Camera status */}
            {hasCameraOn ? (
              <Video className="w-4 h-4 text-white/70" />
            ) : (
              <VideoOff className="w-4 h-4 text-red-400" />
            )}
            
            {/* Mic status - only show for local */}
            {isLocal && (
              participant.isSpeaking ? (
                <Mic className="w-4 h-4 text-lime-400" />
              ) : (
                <MicOff className="w-4 h-4 text-red-400" />
              )
            )}
          </div>
        </div>
      </div>

      {/* Corner decorations for magical effect */}
      <div className="absolute top-2 left-2 w-3 h-3 border-t-2 border-l-2 border-white/30 rounded-tl" />
      <div className="absolute top-2 right-2 w-3 h-3 border-t-2 border-r-2 border-white/30 rounded-tr" />
      <div className="absolute bottom-2 left-2 w-3 h-3 border-b-2 border-l-2 border-white/30 rounded-bl" />
      <div className="absolute bottom-2 right-2 w-3 h-3 border-b-2 border-r-2 border-white/30 rounded-br" />
    </motion.div>
  );
};

export default ParticipantTile;
