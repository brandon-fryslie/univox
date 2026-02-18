import React from 'react';
import { motion } from 'framer-motion';

type VideoFeedProps = {
  stream: MediaStream | null;
  isSpeaking?: boolean;
  className?: string;
};

export const VideoFeed: React.FC<VideoFeedProps> = ({
  stream,
  isSpeaking = false,
  className = '',
}) => {
  const videoRef = React.useRef<HTMLVideoElement>(null);

  React.useEffect(() => {
    if (videoRef.current && stream) {
      videoRef.current.srcObject = stream;
    }
  }, [stream]);

  return (
    <motion.div
      className={`relative ${className}`}
      animate={{
        boxShadow: isSpeaking
          ? '0 0 0 3px rgba(132, 204, 22, 0.5)' // lime-500 with opacity
          : 'none',
      }}
      transition={{ duration: 0.2 }}
    >
      <video
        ref={videoRef}
        autoPlay
        playsInline
        muted
        className="w-full h-full object-cover rounded-3xl"
      />
      {!stream && (
        <div className="absolute inset-0 bg-blueberry-100 rounded-3xl flex items-center justify-center">
          <div className="w-16 h-16 bg-blueberry-300 rounded-full flex items-center justify-center">
            <span className="text-blueberry-800 text-xl font-bold">?</span>
          </div>
        </div>
      )}
    </motion.div>
  );
};