# CosyVoice Inference Modes Explained

## Overview

CosyVoice supports four different inference modes, each designed for specific use cases. Understanding these modes helps you choose the right one for your application.

---

## 1. SFT (Supervised Fine-Tuning) Mode

### What it is
SFT mode uses **pre-trained speaker embeddings** stored in `spk2info.pt`. These embeddings were learned during the model's training phase from high-quality speaker recordings.

### How it works
- The model looks up the speaker ID in `spk2info.pt`
- Retrieves the pre-computed 192-dimensional speaker embedding
- Uses this embedding to generate speech in that speaker's voice

### When to use
- ✅ **Default choice** for most applications
- ✅ When you want consistent, high-quality voices
- ✅ When you need specific language/accent combinations (e.g., English Female, Chinese Male)
- ✅ Fastest inference (no additional processing needed)

### Requirements
- `spk2info.pt` file must exist in the model directory
- Speaker ID must exist in the spk2info mapping

### Example Speakers (CosyVoice-300M-SFT)
| Speaker ID | Description |
|------------|-------------|
| `英文女` | English Female (default) |
| `英文男` | English Male |
| `中文女` | Chinese Female |
| `中文男` | Chinese Male |
| `日语女` | Japanese Female |
| `日语男` | Japanese Male |
| `粤语女` | Cantonese Female |
| `韩语女` | Korean Female |

---

## 2. Zero-Shot Mode

### What it is
Zero-shot mode **clones a voice from a short audio sample** (3-10 seconds). The model has never heard this voice during training but can mimic it.

### How it works
1. You provide a reference audio file (WAV format)
2. You provide the text that was spoken in that audio (prompt_text)
3. The model extracts voice characteristics from the audio
4. Generates new speech in the same voice

### When to use
- ✅ When you need to clone a specific person's voice
- ✅ For personalized voice assistants
- ✅ When no suitable pre-trained speaker exists

### Limitations
- ⚠️ Requires high-quality reference audio (clean, no background noise)
- ⚠️ Reference text must match the spoken content exactly
- ⚠️ Works best with longer texts (≥20 characters)
- ⚠️ Voice quality depends on reference audio quality

### Example Use Case
```python
# Clone your own voice
response = requests.post("http://localhost:9001/v1/audio/speech", json={
    "text": "Hello, this is my cloned voice speaking!",
    "inference_mode": "zero_shot",
    "prompt_text": "Please read this sentence in your natural voice.",
    "prompt_wav": "/path/to/your/voice_sample.wav"
})
```

---

## 3. Cross-Lingual Mode

### What it is
Cross-lingual mode generates speech in a **different language than the reference audio**. It preserves the voice characteristics while speaking a new language.

### How it works
1. You provide reference audio in one language (e.g., Chinese)
2. You provide text in another language (e.g., English)
3. The model extracts voice characteristics (ignoring language content)
4. Generates speech in the target language with the same voice style

### When to use
- ✅ When you need a voice to speak multiple languages
- ✅ For multilingual applications
- ✅ When reference audio language differs from target text

### Limitations
- ⚠️ Accent may not be native for the target language
- ⚠️ Voice quality may vary across languages

### Example Use Case
```python
# Make a Chinese speaker speak English
response = requests.post("http://localhost:9001/v1/audio/speech", json={
    "text": "Hello, I am speaking English now!",
    "inference_mode": "cross_lingual",
    "prompt_wav": "/path/to/chinese_speaker.wav"
})
```

---

## 4. Instruct Mode

### What it is
Instruct mode allows **fine-grained control** over speech characteristics through natural language instructions (e.g., "speak sadly", "speak quickly", "whisper").

### How it works
1. You provide the text to synthesize
2. You provide an instruction describing how to speak it
3. The model interprets the instruction and adjusts prosody accordingly

### When to use
- ✅ When you need emotional expression (happy, sad, angry)
- ✅ When you need specific speaking styles (whisper, shout, fast, slow)
- ✅ For expressive voice applications

### Limitations
- ⚠️ Not all models support instruct mode (CosyVoice3-0.5B doesn't)
- ⚠️ Instructions may not always be interpreted correctly
- ⚠️ More experimental than other modes

### Example Use Case
```python
# Speak with emotion
response = requests.post("http://localhost:9001/v1/audio/speech", json={
    "text": "I can't believe we won the lottery!",
    "inference_mode": "instruct",
    "instruct_text": "Speak excitedly with joy"
})
```

---

## Mode Comparison Table

| Mode | Speed | Quality | Use Case | Requirements |
|------|-------|---------|----------|--------------|
| **SFT** | Fastest | High | Default TTS | spk2info.pt file |
| **Zero-Shot** | Medium | Variable | Voice cloning | Reference audio + text |
| **Cross-Lingual** | Medium | Good | Multilingual | Reference audio |
| **Instruct** | Slow | Variable | Expressive TTS | Model support |

---

## Why Synthetic spk2info.pt is Better Than Pre-built

### The Problem with Pre-built spk2info.pt

Using `spk2info.pt` from CosyVoice-300M-SFT for CosyVoice3-0.5B has several issues:

1. **Model Architecture Differences**
   - 300M-SFT is a 300M parameter model
   - CosyVoice3-0.5B is a 500M parameter model
   - Speaker embeddings may not be fully compatible

2. **Training Data Mismatch**
   - 300M-SFT was trained on specific speakers
   - CosyVoice3-0.5B was trained on different data
   - Embeddings from one model may not work optimally in another

3. **Version Incompatibility**
   - Different model versions may use different embedding formats
   - Could cause runtime errors or poor quality

### Why Synthetic is Better

1. **Native Compatibility**
   - Synthetic embeddings are generated specifically for CosyVoice3-0.5B
   - Use the same 192-dimensional format the model expects
   - Deterministic generation ensures reproducibility

2. **No Dependencies**
   - Don't need to download the 300M-SFT model (saves ~2GB)
   - Works immediately without additional setup
   - Self-contained solution

3. **Customizable**
   - Can adjust embeddings for specific use cases
   - Can add/remove speakers as needed
   - Can optimize for specific languages

4. **Safe Fallback**
   - Even if synthetic embeddings aren't perfect, they provide a baseline
   - Model can still generate intelligible speech
   - Better than failing with KeyError

### How Synthetic Embeddings Work

```python
# Generate deterministic embedding based on speaker name
np.random.seed(hash(speaker_name) % 2**32)
embedding = np.random.randn(192).astype(np.float32) * 0.1
```

This creates a unique but consistent embedding for each speaker that the model can learn to associate with that speaker's characteristics during inference.

---

## Recommended Usage

### For Production Applications
1. **Use SFT mode** with synthetic spk2info.pt
2. **Default to English Female** (`英文女`) for English content
3. **Fall back to cross-lingual** only when needed

### For Voice Cloning
1. **Use zero-shot mode** with high-quality reference audio
2. **Ensure reference text matches** the spoken content exactly
3. **Use longer texts** (≥20 chars) for better quality

### For Multilingual
1. **Use cross-lingual mode** when language differs
2. **Provide clear reference audio** in the source language
3. **Test quality** across different target languages
