"""Speech-to-text using faster-whisper (open source, self-hosted, multilingual)."""
import os
import threading
from typing import Optional, Tuple

import numpy as np
from faster_whisper import WhisperModel

MODEL_NAME = os.getenv("WHISPER_MODEL", "base")
LANGUAGE = os.getenv("TRANSCRIBE_LANGUAGE", "auto")  # auto | hi | en | ...

# A Roman-script Hinglish prompt nudges Whisper to write Hindi words in Latin
# letters when the speaker mixes Hindi and English ("code-switching").
HINGLISH_PROMPT = (
    "Hinglish conversation mixing Hindi and English. "
    "Aaj main office ja raha hoon, meeting 10 baje hai, please send me the report."
)

_model: Optional[WhisperModel] = None
_lock = threading.Lock()  # CPU model: run one decode at a time


def get_model() -> WhisperModel:
    global _model
    if _model is None:
        _model = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8")
    return _model


def transcribe(pcm: np.ndarray, fast: bool = False) -> Tuple[str, Optional[str]]:
    """pcm: float32 mono audio at 16 kHz in [-1, 1]. Returns (text, detected_language)."""
    if pcm.size < 8000:  # < 0.5 s: nothing useful to decode
        return "", None
    lang = None if LANGUAGE == "auto" else LANGUAGE
    with _lock:
        segments, info = get_model().transcribe(
            pcm,
            language=lang,
            task="transcribe",
            beam_size=1 if fast else 5,
            vad_filter=True,
            condition_on_previous_text=False,
            initial_prompt=HINGLISH_PROMPT if lang in (None, "hi") else None,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
    return text, info.language
