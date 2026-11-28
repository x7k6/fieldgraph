"""Read-only source parsers. Every chunk is a contiguous slice of one source/page."""

from __future__ import annotations

import codecs
import csv
import io
import json
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .pdf_worker import MAX_EXTRACTED_CHARS, WALL_SECONDS

SUPPORTED_EXTENSIONS = frozenset({".md", ".txt", ".pdf", ".csv", ".py", ".js"})
MAX_CHUNK_CHARS = 900
MAX_CHUNKS = 32_768

# _csv's default 128 KiB field cap would reject a valid, chunkable long row.
csv.field_size_limit(max(csv.field_size_limit(), MAX_EXTRACTED_CHARS))


class ParseError(ValueError):
    """A single source cannot supply reliable text evidence."""


class ScanCancelled(Exception):
    """Internal cooperative cancellation, never a failed document."""


@dataclass(frozen=True, slots=True)
class Chunk:
    text: str
    line_start: int
    line_end: int
    page: int | None = None


@dataclass(frozen=True, slots=True)
class Parsed:
    title: str
    chunks: list[Chunk]
    page_count: int | None = None


HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+")
CODE_BREAK = {
    "py": re.compile(r"^(?:async\s+def|def|class)\s+"),
    "js": re.compile(r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function|class|const|let|var)\s+"),
}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")


def fallback_title(path: str) -> str:
    return PurePosixPath(path).stem[:160]


def _decode(data: bytes) -> str:
    encoding = "utf-16" if data.startswith((codecs.BOM_UTF16_BE, codecs.BOM_UTF16_LE)) else "utf-8-sig"
    try:
        text = data.decode(encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise ParseError("Not readable text: expected UTF-8 or BOM-marked UTF-16.") from exc
    if _CONTROL.search(text):
        raise ParseError("Non-text control bytes in source.")
    return text


class _Block:
    """Line-preserving accumulation, with a hard limit even for a single line."""

    def __init__(self, page: int | None):
        self.page = page
        self.text = ""
        self.first = self.last = 1

    def flush(self) -> Iterator[Chunk]:
        text = self.text.rstrip("\r\n")
        endings = self.text[len(text):]
        self.text = ""
        if text.strip():
            # A fenced code block or quoted CSV field may end with otherwise
            # blank lines. Do not claim them after trimming their terminators.
            dropped = len(re.findall(r"\r\n|[\r\n]", endings))
            yield Chunk(text, self.first, self.last - max(0, dropped - 1), self.page)

    def line(self, number: int, line: str) -> Iterator[Chunk]:
        if self.text and len(self.text) + len(line) > MAX_CHUNK_CHARS:
            yield from self.flush()
        start = 0
        while len(line) - start > MAX_CHUNK_CHARS:
            end = start + MAX_CHUNK_CHARS
            # Keep a word together near the boundary when possible.
            space = line.rfind(" ", end - 120, end)
            if space >= end - 120:
                end = space + 1
            part = line[start:end]
            if part.strip():
                yield Chunk(part, number, number, self.page)
            start = end
        if not self.text:
            self.first = number
        self.last = number
        self.text += line[start:]


def _text_chunks(text: str, kind: str, page: int | None = None) -> Iterator[Chunk]:
    block = _Block(page)
    fence = ""
    for number, line in enumerate(io.StringIO(text, newline=""), 1):
        stripped = line.lstrip(" \t")
        is_fence = kind == "md" and stripped.startswith(("```", "~~~"))
        if not fence and (not line.strip() or (kind == "md" and HEADING.match(line))
                          or (kind in CODE_BREAK and CODE_BREAK[kind].match(line))):
            yield from block.flush()
            if not line.strip():
                continue
        yield from block.line(number, line)
        if is_fence:
            if not fence:
                fence = stripped[:3]
            elif stripped.startswith(fence):
                fence = ""
    yield from block.flush()


def _csv_chunks(text: str) -> Iterator[Chunk]:
    # csv.reader consumes one *logical* record, including quoted newlines. Use
    # its physical line count and the stream offsets, never a reserialized row.
    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream, strict=True)
    try:
        while True:
            offset, first = stream.tell(), reader.line_num + 1
            try:
                next(reader)
            except StopIteration:
                break
            raw = text[offset:stream.tell()]
            block = _Block(None)
            for number, line in enumerate(io.StringIO(raw, newline=""), first):
                yield from block.line(number, line)
            yield from block.flush()
    except csv.Error as exc:
        raise ParseError(f"Invalid CSV near physical line {max(1, reader.line_num)}: {exc}.") from exc


def _collect(target: list[Chunk], chunks: Iterable[Chunk], stopped: Callable[[], bool] | None) -> None:
    for chunk in chunks:
        if stopped and stopped():
            raise ScanCancelled
        if len(target) >= MAX_CHUNKS:
            raise ParseError(f"Source exceeds the {MAX_CHUNKS:,}-chunk extraction limit.")
        target.append(chunk)


def _pdf(data: bytes, title: str, stopped: Callable[[], bool] | None) -> Parsed:
    if b"%PDF-" not in data[:1024]:
        raise ParseError("Invalid PDF: missing PDF header.")
    try:
        # Anonymous file handles cannot block on a full pipe. -I prevents imports
        # from the vault or current working directory. Always reap the worker.
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:
            source.write(data)
            source.seek(0)
            with subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("pdf_worker.py"))],
                                  stdin=source, stdout=output, stderr=subprocess.DEVNULL) as child:
                deadline = time.monotonic() + WALL_SECONDS
                try:
                    while child.poll() is None:
                        if stopped and stopped():
                            raise ScanCancelled
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise ParseError(f"PDF extraction exceeded {WALL_SECONDS} seconds.")
                        try:
                            child.wait(timeout=min(0.25, remaining) if stopped else remaining)
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
            if child.returncode:
                raise ParseError("PDF extraction failed or exceeded its resource budget.")
            output.seek(0)
            reply = json.load(output)
        if "error" in reply:
            raise ParseError(reply["error"])
        chunks: list[Chunk] = []
        for number, text in enumerate(reply["pages"], 1):
            _collect(chunks, _text_chunks(text, "pdf", number), stopped)
        return Parsed(title, chunks, len(reply["pages"]))
    except (ParseError, ScanCancelled):
        raise
    except Exception as exc:
        # Worker startup, damaged output and I/O errors are scoped to one file.
        raise ParseError(f"Unreadable PDF ({type(exc).__name__}).") from exc


def parse_document(path: str, data: bytes, *, stopped: Callable[[], bool] | None = None) -> Parsed:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError("Unsupported file type.")
    title = fallback_title(path)
    if suffix == ".pdf":
        return _pdf(data, title, stopped)
    text = _decode(data)
    chunks: list[Chunk] = []
    _collect(chunks, _csv_chunks(text) if suffix == ".csv" else _text_chunks(text, suffix[1:]), stopped)
    if suffix == ".md":
        for chunk in chunks:
            if match := HEADING.match(chunk.text):
                heading = re.split(r"[\r\n]", chunk.text[match.end():], maxsplit=1)[0].strip().rstrip("#").rstrip()
                if heading:
                    title = heading[:160]
                    break
    return Parsed(title, chunks)
