import { motion } from 'framer-motion';
import { Participant } from '../hooks/useConferenceStore';
import { VideoFeed } from './VideoFeed';
import { Maximize2, Minimize2, Users } from 'lucide-react';

type ConferenceState = 'collapsed' | 'default' | 'expanded' | 'fullscreen';

interface ConferenceAreaProps {
  state: ConferenceState;
  participants: Participant[];
  localStream: MediaStream | null;
  onStateChange: (state: ConferenceState) => void;
}

export default function ConferenceArea({
  state,
  participants,
  localStream,
  onStateChange,
}: ConferenceAreaProps) {
  const conferenceVariants = {
    collapsed: { 
      width: '35%',
      transition: { type: 'spring' as const, stiffness: 300, damping: 30 }
    },
    default: { 
      width: '45%',
      transition: { type: 'spring' as const, stiffness: 300, damping: 30 }
    },
    expanded: { 
      width: '65%',
      transition: { type: 'spring' as const, stiffness: 300, damping: 30 }
    },
    fullscreen: { 
      width: '100%',
      transition: { type: 'spring' as const, stiffness: 300, damping: 30 }
    },
  };

  const toggleFullscreen = () => {
    if (state === 'fullscreen') {
      onStateChange('default');
    } else {
      onStateChange('fullscreen');
    }
  };

  // Calculate grid columns based on participant count
  const totalParticipants = 1 + participants.length; // Local + remote
  const getGridCols = () => {
    if (totalParticipants <= 1) return 'grid-cols-1';
    if (totalParticipants <= 4) return 'grid-cols-2';
    return 'grid-cols-3';
  };

  return (
    <motion.div
      className="flex flex-col gap-3 h-full bg-gradient-to-br from-blueberry-50 to-cloud-50 rounded-4xl p-4 shadow-inner overflow-hidden"
      animate={state}
      variants={conferenceVariants}
      initial="default"
    >
      {/* Header with Controls */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Users className="w-5 h-5 text-blueberry-600" />
          <span className="text-sm font-medium text-blueberry-700">
            {totalParticipants} participant{totalParticipants !== 1 ? 's' : ''}
          </span>
        </div>
        
        <motion.button
          onClick={toggleFullscreen}
          whileHover={{ scale: 1.1 }}
          whileTap={{ scale: 0.9 }}
          className="p-2 bg-white rounded-full shadow-md hover:shadow-lg transition-shadow"
          title={state === 'fullscreen' ? 'Exit Fullscreen' : 'Fullscreen'}
        >
          {state === 'fullscreen' ? (
            <Minimize2 className="w-5 h-5 text-blueberry-600" />
          ) : (
            <Maximize2 className="w-5 h-5 text-blueberry-600" />
          )}
        </motion.button>
      </div>

      {/* Video Grid */}
      <div className={`grid ${getGridCols()} gap-3 flex-1 overflow-y-auto`}>
        {/* Local Video */}
        <motion.div
          layout
          className="relative aspect-video"
          initial={{ opacity: 0, scale: 0.8 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ type: 'spring', stiffness: 300, damping: 25 }}
        >
          <VideoFeed 
            stream={localStream} 
            isSpeaking={false} 
            className="w-full h-full min-h-[120px]" 
          />
          <div className="absolute bottom-2 left-2 px-2 py-1 bg-black/50 text-white text-xs rounded-full">
            You
          </div>
        </motion.div>

        {/* Remote Participants */}
        {participants.map((participant, index) => (
          <motion.div
            key={participant.id}
            layout
            className="relative aspect-video"
            initial={{ opacity: 0, scale: 0.8 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ 
              type: 'spring', 
              stiffness: 300, 
              damping: 25,
              delay: index * 0.1 
            }}
          >
            <VideoFeed
              stream={participant.stream || null}
              isSpeaking={participant.isSpeaking}
              className="w-full h-full min-h-[120px]"
            />
            <div className="absolute bottom-2 left-2 px-2 py-1 bg-black/50 text-white text-xs rounded-full">
              {participant.name}
            </div>
            {participant.isSpeaking && (
              <motion.div
                className="absolute inset-0 rounded-3xl ring-4 ring-lime-400"
                animate={{ opacity: [0.5, 1, 0.5] }}
                transition={{ repeat: Infinity, duration: 1.5 }}
              />
            )}
          </motion.div>
        ))}
      </div>
    </motion.div>
  );
}
