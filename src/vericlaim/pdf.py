"""Read selectable PDF text and preserve its page boundaries."""

import subprocess
from pathlib import Path


def read_pages(path: Path) -> list[str]:
    """Return page texts or raise ValueError for an unreadable PDF."""
    with path.open("rb") as source:
        if b"%PDF-" not in source.read(1024):
            raise ValueError("Attachment has no PDF header")
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(path.resolve()),
             "-"],
            capture_output=True, timeout=15, check=True,
        )
    except FileNotFoundError as exc:
        raise ValueError("PDF extraction requires Poppler pdftotext") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("PDF extraction timed out") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError("PDF could not be read; request an unlocked, "
                         "readable copy") from exc
    text = result.stdout.decode("utf-8")
    if not text.strip():
        raise ValueError("No selectable text; request a text-layer PDF")
    return text.removesuffix("\f").split("\f")
