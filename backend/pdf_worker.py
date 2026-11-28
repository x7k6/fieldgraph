"""Isolated PDF text extraction. Receives source bytes on stdin, never a vault path."""

from __future__ import annotations

import io
import json
import resource
import sys

MAX_PDF_PAGES = 2_000
MAX_EXTRACTED_CHARS = 16 * 1024 * 1024
WALL_SECONDS = 20


def _lower_limit(kind: int, budget: int) -> None:
    soft, hard = resource.getrlimit(kind)
    cap = min([budget] + [v for v in (soft, hard) if v != resource.RLIM_INFINITY])
    resource.setrlimit(kind, (cap, cap))


def extract(data: bytes) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted:
        return {"error": "Encrypted PDF: text is unavailable."}
    if len(reader.pages) > MAX_PDF_PAGES:
        return {"error": f"PDF exceeds the {MAX_PDF_PAGES:,}-page extraction limit."}
    pages = []
    chars = 0
    for page in reader.pages:
        text = page.extract_text() or ""
        chars += len(text)
        if chars > MAX_EXTRACTED_CHARS:
            return {"error": "PDF exceeds the extracted-text size limit."}
        pages.append(text)
    return {"pages": pages}


def main() -> None:
    try:
        _lower_limit(resource.RLIMIT_CPU, 15)
        _lower_limit(resource.RLIMIT_FSIZE, 128 * 1024**2)
        if sys.platform.startswith("linux"):
            _lower_limit(resource.RLIMIT_AS, 1024**3)
        reply = extract(sys.stdin.buffer.read())
        output = json.dumps(reply, ensure_ascii=False).encode("utf-8")
    except Exception as exc:
        output = json.dumps({"error": f"Unreadable PDF ({type(exc).__name__})."}).encode()
    sys.stdout.buffer.write(output)


if __name__ == "__main__":
    main()
