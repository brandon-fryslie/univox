import { motion } from 'framer-motion';
import { useState } from 'react';

type ParticipantDisplayProps = {
  name: string;
  isSpeaking: boolean;
  hasCamera: boolean;
};

export default function ParticipantDisplay({ 
  name, 
  isSpeaking, 
  hasCamera 
}: ParticipantDisplayProps) {
  const [showVideo, setShowVideo] = useState(hasCamera);
  
  return (
    <motion.div 
      className={`relative rounded-3xl overflow-hidden ${isSpeaking ? 'ring-4 ring-lime-500' : ''}`}
      whileHover={{ scale: 1.05 }}
    >
      {showVideo ? (
        <div className="w-full h-full bg-blueberry-300 flex items-center justify-center">
          <div className="text-blueberry-800 font-fredoka text-xl">Video Feed: {name}</div>
        </div>
      ) : (
        <div className="w-full h-full bg-blueberry-200 flex flex-col items-center justify-center p-4">
          <div className="w-24 h-24 bg-blueberry-500 rounded-full flex items-center justify-center mb-2">
            <span className="text-white font-fredoka text-4xl">{name.charAt(0)}</span>
          </div>
          <div className="text-blueberry-800 font-fredoka text-lg">{name}</div>
        </div>
      )}
      
      {hasCamera && (
        <button 
          onClick={() => setShowVideo(!showVideo)}
          className="absolute bottom-2 right-2 bg-tangerine-500 text-white rounded-full p-2"
        >
          {showVideo ? 'Hide Video' : 'Show Video'}
        </button>
      )}
    </motion.div>
  );
}