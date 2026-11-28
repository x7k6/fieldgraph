"""Receive exactly one bounded multipart file; publish it with an atomic rename."""

from __future__ import annotations

import errno
import os
import secrets
import stat
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager, suppress
from pathlib import Path
from typing import BinaryIO

import anyio
from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .api_security import MULTIPART_OVERHEAD


class _FileTooLarge(MultiPartException):
    pass


class _SingleFileParser(MultiPartParser):
    """Use Starlette's spooling/cleanup, additionally bounding *file* parts."""

    def __init__(self, request: Request, limit: int) -> None:
        self.limit = limit
        self.file_bytes = 0
        self.header_bytes = 0
        self.complete = False

        async def stream() -> AsyncIterator[bytes]:
            async for chunk in request.stream():
                yield chunk
            # python-multipart's finalize() does not reject truncated bodies.
            # Raise inside parse() so its error handler closes any partial spool.
            if not self.complete:
                raise MultiPartException("Incomplete multipart upload.")

        super().__init__(request.headers, stream(), max_files=1, max_fields=0)

    def on_end(self) -> None:
        self.complete = True

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.file_bytes += end - start
        if self.file_bytes > self.limit:
            raise _FileTooLarge(f"File exceeds the {self.limit}-byte limit.")
        super().on_part_data(data, start, end)

    def _count_header(self, size: int) -> None:
        self.header_bytes += size
        if self.header_bytes > MULTIPART_OVERHEAD:
            raise _FileTooLarge("Multipart headers are too large.")

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_field(data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_value(data, start, end)


@asynccontextmanager
async def uploaded_file(request: Request, limit: int) -> AsyncIterator[tuple[str, UploadFile]]:
    types = request.headers.getlist("content-type")
    if len(types) != 1 or types[0].split(";", 1)[0].lower().strip() != "multipart/form-data":
        raise HTTPException(415, "Send multipart/form-data with one file field named 'file'.")
    try:
        form = await _SingleFileParser(request, limit).parse()
    except _FileTooLarge as exc:
        raise HTTPException(413, exc.message) from exc
    except MultiPartException as exc:
        raise HTTPException(400, exc.message) from exc
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile) or len(form.multi_items()) != 1:
            raise HTTPException(422, "Expected one file field named 'file'.")
        # python-multipart strips certain legacy Windows paths. Reject those
        # instead of silently uploading a different name than the client sent.
        if "\\" in file.headers.get("content-disposition", ""):
            raise HTTPException(400, "Send a filename without a directory path.")
        yield file.filename or "", file
    finally:
        with anyio.CancelScope(shield=True):
            await form.close()


def store_file(vault: Path, name: str, source: BinaryIO, limit: int) -> bool:
    """Return whether this created a new name. No path is ever opened for overwrite.

    All potentially mutable vault entries are accessed relative to pinned directory
    descriptors. The rename replaces a directory entry, never a link's target.
    """
    from .parsers import SUPPORTED_EXTENSIONS

    if (not name or name != name.strip() or name.startswith(".") or not name.isprintable()
            or any(c in name for c in '/\\:"<>|?*') or len(name.encode("utf-8")) > 255):
        raise HTTPException(400, "Use a plain filename, without a path, hidden prefix, or control characters.")
    if Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS:
        kinds = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise HTTPException(415, f"Unsupported file type; supported extensions: {kinds}.")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise HTTPException(503, "Safe uploads require a filesystem with POSIX directory descriptors.")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        with ExitStack() as stack:
            root_fd = os.open(vault, directory_flags)
            stack.callback(os.close, root_fd)
            with suppress(FileExistsError):
                os.mkdir("uploads", mode=0o700, dir_fd=root_fd)
            dest_fd = os.open("uploads", directory_flags, dir_fd=root_fd)
            stack.callback(os.close, dest_fd)

            temp = ".fieldgraph-" + secrets.token_hex(16) + ".tmp"
            fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600, dir_fd=dest_fd)
            published = False
            try:
                with os.fdopen(fd, "wb") as out:
                    size = 0
                    while chunk := source.read(64 * 1024):
                        size += len(chunk)
                        if size > limit:
                            raise HTTPException(413, f"File exceeds the {limit}-byte limit.")
                        out.write(chunk)
                    out.flush()
                    os.fsync(out.fileno())

                try:
                    target = os.stat(name, dir_fd=dest_fd, follow_symlinks=False)
                    if not stat.S_ISREG(target.st_mode):
                        raise HTTPException(409, "An upload cannot replace a link, directory, or special file.")
                    created = False
                except FileNotFoundError:
                    created = True
                os.replace(temp, name, src_dir_fd=dest_fd, dst_dir_fd=dest_fd)
                published = True
                return created
            finally:
                if not published:
                    with suppress(FileNotFoundError):
                        os.unlink(temp, dir_fd=dest_fd)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR, errno.ENOENT, errno.EISDIR}:
            raise HTTPException(409, "The vault and uploads folder must be real directories; check the destination.") from exc
        if exc.errno in {errno.EPERM, errno.EACCES, errno.EROFS}:
            raise HTTPException(403, "The upload destination is not writable.") from exc
        if exc.errno in {errno.ENOSPC, errno.EDQUOT}:
            raise HTTPException(507, "Not enough space to store this upload.") from exc
        raise HTTPException(500, "Could not store the upload.") from exc
