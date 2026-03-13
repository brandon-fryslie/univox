import os
import json
import redis
import librosa
import numpy as np
from loguru import logger
from prometheus_client import start_http_server, Gauge, Histogram

# Prometheus Metrics
PITCH_VARIANCE_GAUGE = Gauge('univox_audio_pitch_variance', 'Variance in pitch contour (ASPR proxy)')
AUDIO_PROCESSING_LATENCY = Histogram('univox_eval_processing_latency_seconds', 'Time spent evaluating audio')

class AudioEvaluationWorker:
    def __init__(self):
        redis_host = os.getenv("REDIS_HOST", "univox-redis")
        redis_port = int(os.getenv("REDIS_PORT", "6379"))
        self.queue_name = os.getenv("REDIS_EVAL_QUEUE", "audio_eval_queue")
        self.redis_client = redis.Redis(host=redis_host, port=redis_port, db=0)
        
        metrics_port = int(os.getenv("PROMETHEUS_PORT", "9090"))
        start_http_server(metrics_port)
        logger.info(f"Prometheus metrics exposed on port {metrics_port}")

    @AUDIO_PROCESSING_LATENCY.time()
    def evaluate_audio(self, raw_pcm_bytes: bytes, sample_rate: int = 24000):
        try:
            # Convert bytes to float32 numpy array for librosa
            audio_data = np.frombuffer(raw_pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            
            # Extract Pitch Contour (F0) using YIN algorithm
            f0, _, _ = librosa.pyin(audio_data, fmin=librosa.note_to_hz('C2'), fmax=librosa.note_to_hz('C7'), sr=sample_rate)
            valid_f0 = f0[~np.isnan(f0)]
            
            if len(valid_f0) > 0:
                pitch_variance = float(np.var(valid_f0))
                PITCH_VARIANCE_GAUGE.set(pitch_variance)
                logger.info(f"Evaluated Pitch Variance: {pitch_variance:.2f}")
                
        except Exception as e:
            logger.error(f"Audio evaluation failed: {e}")

    def run(self):
        logger.info("Listening for audio evaluation tasks...")
        while True:
            try:
                # Blocking pop from Redis
                _, message = self.redis_client.blpop(self.queue_name, timeout=0)
                payload = json.loads(message.decode('utf-8'))
                
                audio_bytes = bytes.fromhex(payload["audio_hex"])
                self.evaluate_audio(audio_bytes, payload.get("sample_rate", 24000))
                
            except Exception as e:
                logger.error(f"Worker loop error: {e}")

if __name__ == "__main__":
    worker = AudioEvaluationWorker()
    worker.run()
