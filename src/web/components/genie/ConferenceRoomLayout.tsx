"use client";

import React from 'react';
import { motion } from 'framer-motion';
import { ParticipantTile } from './ParticipantTile';
import { MagicalBackdrop } from './MagicalBackdrop';
import type { ConferenceRoomLayoutProps, LayoutType } from '@/types/genie';
import { getLayoutConfig } from '@/types/genie';

/**
 * ConferenceRoomLayout - Dynamic grid layout for conference participants
 * 
 * Features:
 * - Auto-switch layouts based on participant count
 * - Side-by-side for 2 participants
 * - 2x2 grid for 3-4 participants
 * - Masonry-style for 5+ participants
 * - Expertise labels for each agent
 */
export const ConferenceRoomLayout: React.FC<ConferenceRoomLayoutProps> = ({
  participants,
  localParticipant,
  roomTheme = 'magical-lab',
  className = "",
}) => {
  // Calculate total participants and layout
  const totalParticipants = 1 + participants.length; // Local + remote
  const layoutConfig = getLayoutConfig(totalParticipants);
  const layoutType: LayoutType = layoutConfig.layout;

  // Get grid column classes based on layout
  const getGridClasses = (): string => {
    switch (layoutType) {
      case 'single':
        return 'grid-cols-1';
      case 'split':
        return 'grid-cols-2';
      case 'grid-2x2':
        return 'grid-cols-2';
      case 'masonry':
        return 'grid-cols-3';
      default:
        return 'grid-cols-2';
    }
  };

  // Get grid gap based on layout
  const getGridGap = (): string => {
    switch (layoutType) {
      case 'single':
        return 'gap-0';
      case 'split':
        return 'gap-4';
      case 'grid-2x2':
        return 'gap-3';
      case 'masonry':
        return 'gap-2';
      default:
        return 'gap-3';
    }
  };

  // Get container padding based on layout
  const getContainerPadding = (): string => {
    switch (layoutType) {
      case 'single':
        return 'p-0';
      case 'split':
        return 'p-4';
      case 'grid-2x2':
        return 'p-3';
      case 'masonry':
        return 'p-2';
      default:
        return 'p-3';
    }
  };

  return (
    <div className={`relative w-full h-full overflow-hidden rounded-2xl ${className}`}>
      {/* Magical backdrop */}
      <MagicalBackdrop theme={roomTheme} showParticles={true} />

      {/* Grid container */}
      <div className={`relative z-10 w-full h-full ${getContainerPadding()}`}>
        <motion.div
          layout
          className={`grid ${getGridClasses()} ${getGridGap()} w-full h-full`}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.3 }}
        >
          {/* Local participant tile */}
          <ParticipantTile
            participant={localParticipant}
            isLocal={true}
            layoutType={layoutType}
          />

          {/* Remote participant tiles */}
          {participants.map((participant, index) => (
            <motion.div
              key={participant.id}
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{
                delay: index * 0.1,
                type: "spring",
                stiffness: 300,
                damping: 25,
              }}
            >
              <ParticipantTile
                participant={participant}
                isLocal={false}
                layoutType={layoutType}
              />
            </motion.div>
          ))}
        </motion.div>
      </div>

      {/* Participant count indicator */}
      <div className="absolute top-4 left-4 z-20 bg-black/30 backdrop-blur-sm rounded-full px-3 py-1">
        <span className="text-white text-sm font-medium">
          {totalParticipants} participant{totalParticipants !== 1 ? 's' : ''}
        </span>
      </div>

      {/* Room theme indicator */}
      <div className="absolute top-4 right-4 z-20 bg-black/30 backdrop-blur-sm rounded-full px-3 py-1">
        <span className="text-white/80 text-xs capitalize">
          {roomTheme.replace('-', ' ')}
        </span>
      </div>
    </div>
  );
};

export default ConferenceRoomLayout;
