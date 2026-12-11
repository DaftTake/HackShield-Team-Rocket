"""Transcribe one local English or French statement into a reviewable draft."""

from functools import lru_cache
from os import cpu_count
from threading import Lock
from typing import BinaryIO

from .speech_model import MODEL_PATH, verified

MAX_CLIP_BYTES = 30 * 16000 * 2
_decoder_lock = Lock()


@lru_cache(maxsize=1)
def _decoder():
    """Load the prepared model once for subsequent turns in this desk."""
    try:
        import numpy as np
        from pywhispercpp.model import Model
    except ImportError as exc:
        raise RuntimeError(
            "Dictation dependencies are not installed. "
            "Install vericlaim[speech] or use typed input."
        ) from exc

    if not MODEL_PATH.is_file() or not verified(MODEL_PATH):
        raise RuntimeError("Prepare the dictation model or use typed input.")
    return Model(str(MODEL_PATH), n_threads=min(6, cpu_count() or 1),
                 print_progress=False, print_realtime=False,
                 print_timestamps=False, no_context=True, translate=False)


def transcribe(stream: BinaryIO, size: int, language: str = "en") -> str:
    """Read signed 16 kHz mono PCM and return words in the chosen language."""
    if language not in {"en", "fr"}:
        raise ValueError("Choose English or French for dictation.")
    if size <= 0 or size > MAX_CLIP_BYTES or size % 2:
        raise ValueError("Send a microphone clip of up to 30 seconds.")
    samples = stream.read(size)
    if len(samples) != size:
        raise ValueError("The recording was interrupted. Try dictating again.")
    try:
        import numpy as np
    except ImportError as exc:
        raise RuntimeError(
            "Dictation dependencies are not installed. Use typed input."
        ) from exc

    audio = np.frombuffer(samples, dtype="<i2").astype(np.float32)
    audio /= np.float32(32768)
    if size < 3200 or np.ptp(audio) < 0.004:
        raise ValueError("No speech captured. Check your microphone input.")
    with _decoder_lock:
        segments = _decoder().transcribe(audio, language=language)
    words = " ".join(part.text.strip() for part in segments).strip()
    if not words:
        raise ValueError("No words recognized. Check the input and try again.")
    return words
