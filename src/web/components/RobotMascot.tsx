import { motion } from 'framer-motion';
import { useState, useEffect } from 'react';

type MouthState = 'idle' | 'speaking' | 'happy';

export default function RobotMascot() {
  const [mouthState, setMouthState] = useState<MouthState>('idle');

  // Simulate speech animation
  useEffect(() => {
    const interval = setInterval(() => {
      if (mouthState === 'speaking') {
        setMouthState(Math.random() > 0.5 ? 'idle' : 'speaking');
      }
    }, 300);
    return () => clearInterval(interval);
  }, [mouthState]);

  const mouthVariants = {
    idle: { height: 4, y: 0 },
    speaking: { height: 8, y: 4 },
    happy: { height: 10, y: -4 }
  };

  return (
    <div className="fixed bottom-4 right-4 z-10">
      <motion.div 
        className="relative w-24 h-24 bg-blueberry-500 rounded-full flex items-center justify-center cursor-pointer"
        animate={{ scale: [1, 1.05, 1] }}
        transition={{ repeat: Infinity, duration: 3 }}
        onClick={() => setMouthState(mouthState === 'happy' ? 'idle' : 'happy')}
      >
        {/* Eyes */}
        <div className="absolute flex space-x-4 top-6">
          <div className="w-4 h-4 bg-white rounded-full"></div>
          <div className="w-4 h-4 bg-white rounded-full"></div>
        </div>
        
        {/* Mouth */}
        <motion.div 
          className="absolute w-12 bg-white rounded-b-full bottom-6"
          variants={mouthVariants}
          animate={mouthState}
          initial="idle"
        />
        
        {/* Antenna */}
        <div className="absolute w-1 h-6 bg-tangerine-500 top-0"></div>
      </motion.div>
    </div>
  );
}
