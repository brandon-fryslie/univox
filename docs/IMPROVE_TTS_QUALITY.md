# Improving TTS Audio Quality to Sound More Natural

## Understanding the Problem

The **synthetic spk2info.pt** we created uses random embeddings. While this allows SFT mode to work, the voice quality may sound synthetic or robotic because:

1. **Random embeddings** don't capture real human voice characteristics
2. **No prosody modeling** - the voice may sound flat/monotone
3. **No emotional variation** - always sounds the same

## Solutions for More Natural Speech

### Option 1: Use Zero-Shot Voice Cloning (Recommended)

Instead of relying on synthetic embeddings, clone a real human voice:

```python
import requests

# Clone a real person's voice
response = requests.post("http://localhost:9001/v1/audio/speech", json={
    "text": "Hello, this sounds much more natural because it's based on a real voice!",
    "inference_mode": "zero_shot",
    "prompt_text": "The quick brown fox jumps over the lazy dog.",
    "prompt_wav": "/path/to/high_quality_voice_sample.wav"
})
```

**Requirements for best quality:**
- High-quality recording (44.1kHz or 48kHz)
- Clean audio (no background noise, music, or echo)
- 5-10 seconds of speech
- Prompt text must match spoken content exactly

### Option 2: Extract Real Embeddings from Quality Audio

Create better spk2info.pt by extracting embeddings from high-quality reference audio:

```python
# docker/tts/extract_real_embeddings.py
import torch
import torchaudio
import numpy as np

def extract_speaker_embedding(audio_path: str, model) -> torch.Tensor:
    """
    Extract speaker embedding from high-quality reference audio.
    This creates a more natural-sounding voice than random embeddings.
    """
    # Load audio
    waveform, sample_rate = torchaudio.load(audio_path)
    
    # Resample to 16kHz if needed (model expects this)
    if sample_rate != 16000:
        resampler = torchaudio.transforms.Resample(sample_rate, 16000)
        waveform = resampler(waveform)
    
    # Extract embedding using model's speaker encoder
    # This is a simplified version - actual implementation depends on CosyVoice internals
    with torch.no_grad():
        embedding = model.frontend.extract_speaker_embedding(waveform)
    
    return embedding

# Create spk2info with real embeddings
def create_realistic_spk2info(model_path: str, reference_audios: dict):
    """
    reference_audios = {
        '英文女': '/path/to/english_female.wav',
        '英文男': '/path/to/english_male.wav',
        ...
    }
    """
    spk2info = {}
    
    for speaker_id, audio_path in reference_audios.items():
        embedding = extract_speaker_embedding(audio_path, model)
        spk2info[speaker_id] = {
            'embedding': embedding,
            'speaker_type': speaker_id,
        }
    
    torch.save(spk2info, f"{model_path}/spk2info_real.pt")
```

### Option 3: Fine-Tune the Model (Advanced)

For production-quality results, fine-tune CosyVoice3-0.5B on high-quality datasets:

```bash
# Requires significant GPU resources and training data
python train.py \
    --model_dir CosyVoice3-0.5B \
    --train_data high_quality_speech_dataset \
    --epochs 10 \
    --batch_size 32
```

**Pros:**
- Best possible quality
- Custom voice characteristics
- Natural prosody

**Cons:**
- Requires 100+ hours of quality audio
- Needs powerful GPUs (A100/V100)
- Takes days to train

### Option 4: Post-Processing Audio Enhancement

Apply audio processing to improve naturalness:

```python
# docker/tts/audio_enhancement.py
import numpy as np
import librosa
import soundfile as sf

def enhance_naturalness(audio_np: np.ndarray, sample_rate: int = 22050) -> np.ndarray:
    """
    Apply audio enhancements to make TTS sound more natural.
    """
    # 1. Add subtle pitch variation (avoids robotic monotone)
    pitch_variation = np.random.normal(0, 0.02, len(audio_np))
    audio_np = audio_np * (1 + pitch_variation)
    
    # 2. Add subtle noise floor (human recordings always have some noise)
    noise_floor = np.random.normal(0, 0.001, len(audio_np))
    audio_np = audio_np + noise_floor
    
    # 3. Apply gentle compression (evens out volume)
    audio_np = np.tanh(audio_np / 32768) * 32768
    
    # 4. Subtle reverb (simulates room acoustics)
    # Simple reverb using delay
    delay_samples = int(0.03 * sample_rate)  # 30ms delay
    reverb = np.zeros_like(audio_np)
    reverb[delay_samples:] = audio_np[:-delay_samples] * 0.1
    audio_np = audio_np + reverb
    
    # 5. Clip to prevent distortion
    audio_np = np.clip(audio_np, -32768, 32767)
    
    return audio_np.astype(np.int16)
```

### Option 5: Use Better Reference Audio for Cross-Lingual

When using cross-lingual mode, the quality depends on the reference audio:

```python
# Use high-quality professional voice recordings
response = requests.post("http://localhost:9001/v1/audio/speech", json={
    "text": "This will sound like the reference voice",
    "inference_mode": "cross_lingual",
    "prompt_wav": "/path/to/professional_voice_actor.wav"
})
```

## Recommended Approach for Your Use Case

### For Immediate Improvement (No Training)

1. **Record 5-10 seconds of your own voice** (or a voice actor)
   - Use a good microphone
   - Quiet environment
   - Speak naturally

2. **Use Zero-Shot mode** with that recording:
   ```python
   {
       "inference_mode": "zero_shot",
       "prompt_wav": "/path/to/your_voice.wav",
       "prompt_text": "The quick brown fox jumps over the lazy dog"
   }
   ```

### For Production Quality

1. **Collect 50+ hours of high-quality speech** from professional voice actors
2. **Fine-tune CosyVoice3-0.5B** on this data
3. **Extract real embeddings** from the fine-tuned model
4. **Use SFT mode** with these quality embeddings

## Quick Implementation

Let me add an endpoint that uses high-quality zero-shot by default:

```python
# Add to server.py
@app.post("/v1/audio/speech/natural")
async def generate_natural_speech(request: TTSRequest):
    """
    Generate more natural-sounding speech using zero-shot with 
    a high-quality reference voice.
    """
    # Use a high-quality reference voice (included in container)
    default_voice = os.path.join(os.path.dirname(__file__), 'assets', 'natural_voice.wav')
    
    if os.path.exists(default_voice):
        # Use zero-shot with quality reference
        output = cosy.inference_zero_shot(
            request.text,
            "This is a natural sounding reference voice for high quality text to speech synthesis.",
            default_voice,
            stream=False
        )
    else:
        # Fall back to SFT mode
        output = cosy.inference_sft(request.text, request.speaker_id, stream=False)
    
    # ... process and return audio
```

## Summary

| Method | Quality | Effort | Best For |
|--------|---------|--------|----------|
| Synthetic spk2info.pt | ⭐⭐ Basic | None | Testing/Development |
| Zero-shot cloning | ⭐⭐⭐⭐ Good | Low | Personalization |
| Real embeddings | ⭐⭐⭐⭐⭐ Excellent | Medium | Production |
| Fine-tuning | ⭐⭐⭐⭐⭐⭐ Perfect | High | Enterprise |
| Audio enhancement | ⭐⭐⭐ Fair | Low | Quick improvement |

**My recommendation:** Start with zero-shot mode using a good quality voice recording. This gives you 80% of the quality with minimal effort.