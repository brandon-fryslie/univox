# Practical TTS Guide: Zero-Shot, Training, and Embeddings

## 1. How to Use Zero-Shot Voice Cloning (With Current Client)

### Step 1: Record Your Voice
```bash
# Use arecord (Linux) or any recording tool
arecord -f cd -d 10 my_voice.wav
# Speak this: "The quick brown fox jumps over the lazy dog"
```

### Step 2: Copy to Container
```bash
# Copy your voice sample to the TTS container
docker cp my_voice.wav univox-tts-cosyvoice:/app/my_voice.wav
```

### Step 3: Update Client to Use Zero-Shot Mode

Edit [`src/custom_services/tts_cosyvoice.py`](src/custom_services/tts_cosyvoice.py):

```python
async def _generate_audio_http(self, text: str, direction):
    """Generate audio using HTTP POST with ZERO-SHOT mode."""
    timeout_seconds = 300 if self.is_f5 else TTS_TIMEOUT
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    
    try: 
        async with self.session.post(
            self.api_url, 
            json={
                "text": text,
                "inference_mode": "zero_shot",  # <-- ADD THIS
                "prompt_text": "The quick brown fox jumps over the lazy dog",  # <-- ADD THIS (must match what you spoke)
                "prompt_wav": "/app/my_voice.wav"  # <-- ADD THIS (path in container)
            },
            timeout=timeout 
        ) as response:
            # ... rest of code
```

### Alternative: Environment Variable Approach (Better)

Create a configurable version:

```python
# At top of file
TTS_MODE = os.getenv("TTS_MODE", "sft")  # sft, zero_shot, cross_lingual
TTS_PROMPT_WAV = os.getenv("TTS_PROMPT_WAV", "")
TTS_PROMPT_TEXT = os.getenv("TTS_PROMPT_TEXT", "")

async def _generate_audio_http(self, text: str, direction):
    payload = {
        "text": text,
        "inference_mode": TTS_MODE,
        "speaker_id": os.getenv("TTS_SPEAKER", "英文女")
    }
    
    if TTS_MODE == "zero_shot":
        payload["prompt_wav"] = TTS_PROMPT_WAV
        payload["prompt_text"] = TTS_PROMPT_TEXT
    
    async with self.session.post(self.api_url, json=payload, timeout=timeout) as response:
        # ...
```

Then in your `.env` file:
```bash
TTS_MODE=zero_shot
TTS_PROMPT_WAV=/app/my_voice.wav
TTS_PROMPT_TEXT=The quick brown fox jumps over the lazy dog
```

---

## 2. Why 50 Hours for Training? (And Minimum Requirements)

### The Math Behind Training Data

**Why 50 hours?**
- CosyVoice3-0.5B has **500 million parameters**
- Each parameter needs many examples to learn properly
- General rule: **1 hour of audio per 10M parameters** (minimum)
- 500M params ÷ 10M = **50 hours minimum**

**What happens with less data?**

| Data Size | Result | Quality |
|-----------|--------|---------|
| 1-5 hours | Overfitting | ⭐ Robot voice, can't generalize |
| 10-20 hours | Undertrained | ⭐⭐⭐ Some coherence, artifacts |
| 50+ hours | Well-trained | ⭐⭐⭐⭐⭐ Natural, generalizes well |
| 100+ hours | Professional | ⭐⭐⭐⭐⭐⭐ Broadcast quality |

### Buffer/Size Limitations

**GPU Memory (VRAM):**
- Training CosyVoice3-0.5B requires **24GB+ VRAM**
- Batch size limited by GPU memory
- Larger batches = faster training but need more VRAM

**Storage:**
- 50 hours of 44.1kHz WAV = **~30GB** raw audio
- After preprocessing (mel-spectrograms) = **~100GB**
- Model checkpoints (every epoch) = **~5GB each**
- **Total recommended: 200GB+ free space**

**RAM:**
- Data loading requires **32GB+ RAM**
- Less RAM = slower training (disk swapping)

---

## 3. How to Train CosyVoice3-0.5B (Full Process)

### Prerequisites
```bash
# Hardware requirements
- GPU: NVIDIA A100 (40GB) or V100 (32GB) or RTX 4090 (24GB)
- RAM: 64GB+
- Storage: 500GB SSD
- Time: 3-7 days
```

### Step 1: Prepare Dataset

Your dataset should be structured as:
```
dataset/
├── metadata.csv          # Text transcripts
├── wavs/
│   ├── audio_001.wav     # 44.1kHz, mono, 16-bit
│   ├── audio_002.wav
│   └── ...
```

**metadata.csv format:**
```csv
file_name,text
audio_001.wav,"Hello world this is sample one"
audio_002.wav,"The quick brown fox jumps over the lazy dog"
...
```

### Step 2: Preprocess Audio

```python
# preprocess_dataset.py
import librosa
import soundfile as sf
import pandas as pd
from pathlib import Path

def preprocess_audio(input_path: str, output_path: str):
    """Standardize audio format for training."""
    # Load audio
    audio, sr = librosa.load(input_path, sr=22050, mono=True)
    
    # Normalize
    audio = audio / max(abs(audio)) * 0.95
    
    # Save
    sf.write(output_path, audio, 22050)

# Process all files
metadata = pd.read_csv('dataset/metadata.csv')
for _, row in metadata.iterrows():
    preprocess_audio(
        f"dataset/wavs/{row['file_name']}",
        f"dataset/processed/{row['file_name']}"
    )
```

### Step 3: Training Script

```python
# train_cosyvoice.py
import os
import torch
import torch.nn as nn
from torch.utils.data import DataLoader
from cosyvoice.cli.cosyvoice import CosyVoice

def train_cosyvoice(
    model_path: str,
    data_path: str,
    output_path: str,
    epochs: int = 10,
    batch_size: int = 8,
    learning_rate: float = 1e-4
):
    """Fine-tune CosyVoice3-0.5B on custom dataset."""
    
    # Load pretrained model
    model = CosyVoice(model_path)
    
    # Move to GPU
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    model = model.to(device)
    
    # Create dataset
    dataset = CosyVoiceDataset(data_path)
    dataloader = DataLoader(dataset, batch_size=batch_size, shuffle=True)
    
    # Optimizer
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)
    
    # Training loop
    for epoch in range(epochs):
        model.train()
        total_loss = 0
        
        for batch in dataloader:
            # Forward pass
            loss = model.training_step(batch)
            
            # Backward pass
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            
            total_loss += loss.item()
        
        avg_loss = total_loss / len(dataloader)
        print(f"Epoch {epoch+1}/{epochs}, Loss: {avg_loss:.4f}")
        
        # Save checkpoint
        torch.save(model.state_dict(), f"{output_path}/checkpoint_epoch_{epoch+1}.pt")
    
    # Save final model
    torch.save(model.state_dict(), f"{output_path}/final_model.pt")

if __name__ == "__main__":
    train_cosyvoice(
        model_path="/models/CosyVoice3-0.5B",
        data_path="/datasets/processed",
        output_path="/models/CosyVoice3-0.5B-finetuned",
        epochs=10,
        batch_size=8
    )
```

### Step 4: Run Training

```bash
# Docker command for training
docker run --gpus all -it \
    -v /path/to/dataset:/datasets \
    -v /path/to/models:/models \
    univox-tts-cosyvoice \
    python train_cosyvoice.py
```

---

## 4. How to Extract Real Embeddings (Step-by-Step)

### What You Need
1. High-quality voice recordings (5-10 seconds each)
2. CosyVoice model loaded
3. Access to model's speaker encoder

### Process

```python
# extract_embeddings.py
import torch
import torchaudio
import numpy as np
from cosyvoice.cli.cosyvoice import CosyVoice

def extract_speaker_embedding(model, audio_path: str) -> torch.Tensor:
    """
    Extract speaker embedding from audio file.
    
    Args:
        model: Loaded CosyVoice model
        audio_path: Path to WAV file (5-10 seconds)
    
    Returns:
        192-dimensional speaker embedding tensor
    """
    # Load and preprocess audio
    waveform, sample_rate = torchaudio.load(audio_path)
    
    # Convert to mono if stereo
    if waveform.shape[0] > 1:
        waveform = torch.mean(waveform, dim=0, keepdim=True)
    
    # Resample to 16kHz (model requirement)
    if sample_rate != 16000:
        resampler = torchaudio.transforms.Resample(sample_rate, 16000)
        waveform = resampler(waveform)
    
    # Normalize
    waveform = waveform / torch.max(torch.abs(waveform))
    
    # Extract embedding using model's frontend
    with torch.no_grad():
        # The model has a speaker encoder in the frontend
        embedding = model.frontend.extract_spk_embedding(waveform)
    
    return embedding.squeeze()  # Shape: [192]


def create_quality_spk2info(
    model_path: str,
    reference_audios: dict,
    output_path: str
):
    """
    Create spk2info.pt from real voice recordings.
    
    Args:
        model_path: Path to CosyVoice model
        reference_audios: Dict mapping speaker_id to audio path
            e.g., {'英文女': '/path/to/english_female.wav', ...}
        output_path: Where to save spk2info.pt
    """
    print("Loading CosyVoice model...")
    model = CosyVoice(model_path)
    model.eval()
    
    spk2info = {}
    
    for speaker_id, audio_path in reference_audios.items():
        print(f"Processing {speaker_id}...")
        
        try:
            # Extract embedding
            embedding = extract_speaker_embedding(model, audio_path)
            
            # Store in spk2info format
            spk2info[speaker_id] = {
                'embedding': embedding,
                'speaker_type': speaker_id,
            }
            
            print(f"  ✓ Extracted embedding shape: {embedding.shape}")
            
        except Exception as e:
            print(f"  ✗ Error: {e}")
    
    # Save
    torch.save(spk2info, output_path)
    print(f"\n✓ Saved spk2info.pt with {len(spk2info)} speakers to {output_path}")
    
    return spk2info


# Example usage
if __name__ == "__main__":
    reference_audios = {
        '英文女': '/datasets/voices/english_female.wav',
        '英文男': '/datasets/voices/english_male.wav',
        '中文女': '/datasets/voices/chinese_female.wav',
        '中文男': '/datasets/voices/chinese_male.wav',
        '日语女': '/datasets/voices/japanese_female.wav',
        '日语男': '/datasets/voices/japanese_male.wav',
        '粤语女': '/datasets/voices/cantonese_female.wav',
        '韩语女': '/datasets/voices/korean_female.wav',
    }
    
    create_quality_spk2info(
        model_path="/models/CosyVoice3-0.5B",
        reference_audios=reference_audios,
        output_path="/models/CosyVoice3-0.5B/spk2info_real.pt"
    )
```

### Recording Guidelines for Quality Embeddings

**Do:**
- ✅ Use a good microphone (USB condenser or better)
- ✅ Record in a quiet room (no echo, no background noise)
- ✅ Speak naturally at normal volume
- ✅ Record 5-10 seconds per speaker
- ✅ Use 44.1kHz or 48kHz sample rate
- ✅ Save as WAV (uncompressed)

**Don't:**
- ❌ Use phone recordings (too noisy)
- ❌ Record in echoey rooms
- ❌ Whisper or shout
- ❌ Use compressed formats (MP3, AAC)
- ❌ Include background music

---

## 5. Quick Start: Easiest Path to Better Quality

If you want better quality **without training**:

### Option A: Use Zero-Shot (5 minutes setup)
1. Record yourself saying "The quick brown fox jumps over the lazy dog"
2. Copy to container
3. Update client to use `inference_mode: zero_shot`

### Option B: Extract Embeddings (30 minutes setup)
1. Find 8 high-quality voice samples (from podcasts, audiobooks)
2. Run `extract_embeddings.py`
3. Replace `spk2info.pt` with the new one
4. Use SFT mode normally

### Option C: Use Pre-trained Better Model
Instead of CosyVoice3-0.5B, use:
- **CosyVoice-300M-SFT** (better quality, but Chinese-focused)
- **F5-TTS** (already in your stack, different architecture)
- **ChatTTS** (already in your stack, good for English)

---

## Summary Table

| Method | Setup Time | Quality | Hardware Needed | Skill Level |
|--------|------------|---------|-----------------|-------------|
| Synthetic spk2info.pt | 0 min | ⭐⭐ Basic | None | Beginner |
| Zero-shot cloning | 5 min | ⭐⭐⭐⭐ Good | None | Beginner |
| Extract real embeddings | 30 min | ⭐⭐⭐⭐⭐ Excellent | None | Intermediate |
| Fine-tune model | 3-7 days | ⭐⭐⭐⭐⭐⭐ Perfect | A100 GPU | Advanced |

**Recommendation:** Start with zero-shot using your own voice. It's the best quality-to-effort ratio.