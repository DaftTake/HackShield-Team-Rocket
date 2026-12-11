"""Prepare the multilingual Whisper weights for offline desk use."""

import hashlib
import sys
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

MODEL_NAME = "ggml-large-v3-turbo-q5_0.bin"
MODEL_SHA256 = (
    "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"
)
MODEL_PATH = Path(sys.prefix) / "share" / "vericlaim" / MODEL_NAME
MODEL_URL = ("https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"
             + MODEL_NAME)


def verified(path: Path) -> bool:
    """Check the downloaded weights before exposing them to the decoder."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == MODEL_SHA256


def prepare() -> None:
    """Install verified weights atomically, preserving any prior download."""
    if MODEL_PATH.is_file() and verified(MODEL_PATH):
        return
    print("Downloading the English/French dictation model (548 MiB)…",
          flush=True)
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=MODEL_PATH.parent, delete=False) as target:
        pending = Path(target.name)
    try:
        with urlopen(MODEL_URL, timeout=60) as source, pending.open("wb") as f:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                f.write(chunk)
        if not verified(pending):
            raise ValueError("Downloaded model failed its checksum.")
        pending.replace(MODEL_PATH)
    finally:
        pending.unlink(missing_ok=True)


def main() -> int:
    """Prepare dictation and report actionable setup failures."""
    try:
        prepare()
    except (OSError, HTTPException, ValueError) as exc:
        print(f"Could not prepare dictation: {exc}. Retry make speech-model.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
