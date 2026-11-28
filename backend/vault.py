"""Vault-confined POSIX reads and enumeration, including symlink-swap protection."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from .parsers import SUPPORTED_EXTENSIONS

SKIP_DIRECTORIES = frozenset({
    "node_modules", "bower_components", "vendor", "vendors", "venv", "env", "__pycache__",
    "site-packages", "dist-packages", "build", "dist", "target", "coverage", "__macosx",
})
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class UnsafePath(ValueError):
    pass


def relative_path(value: str, *, folder: bool = False) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > 4096 or "\\" in value
            or not value.isprintable()):
        raise UnsafePath("Expected a vault-relative POSIX path.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise UnsafePath("Path must be valid Unicode.") from exc
    path = PurePosixPath(value)
    if path.is_absolute() or PureWindowsPath(value).drive or ".." in path.parts:
        raise UnsafePath("Absolute paths and parent traversal are not allowed.")
    if any(len(part.encode("utf-8")) > 255 for part in path.parts):
        raise UnsafePath("A path component exceeds the filesystem name limit.")
    if any(part.startswith(".") or part.casefold() in SKIP_DIRECTORIES for part in path.parts):
        raise UnsafePath("Hidden and dependency paths are not indexed.")
    if not folder and (value.endswith("/") or path.suffix.lower() not in SUPPORTED_EXTENSIONS):
        raise UnsafePath("Unsupported file type.")
    return path.as_posix()


def _open_dir(name: str | Path, parent: int | None = None) -> int:
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise UnsafePath("Folder is not a real directory; symbolic links are not followed.") from exc
        raise


@dataclass(frozen=True, slots=True)
class FileRead:
    signature: str
    size: int | None
    mtime_ns: int | None
    data: bytes | None
    error: str | None = None


class Vault:
    def __init__(self, root: Path, max_file_bytes: int):
        if root.is_symlink():
            raise UnsafePath("Vault root must not be a symbolic link.")
        self.root = root.resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.max_file_bytes = max_file_bytes

    def spelling(self, path: str) -> str:
        """Resolve the spelling of explicit paths without following any link.

        POSIX paths in the DB are case-sensitive, but an APFS vault may not be.
        A scoped scan of `FIELD` must reconcile `field` if those are actually
        the same directory. On case-sensitive filesystems distinct entries stay
        distinct. Scans of `.` already obtain the exact names from scandir.
        """
        parts = PurePosixPath(path).parts
        if not parts:
            return "."
        result = []
        fd = _open_dir(self.root)
        try:
            for i, part in enumerate(parts):
                key = unicodedata.normalize("NFD", part).casefold()
                alternatives = []
                with os.scandir(fd) as entries:
                    for entry in entries:
                        if entry.name == part:
                            break
                        if unicodedata.normalize("NFD", entry.name).casefold() == key:
                            alternatives.append(entry.name)
                    else:
                        # Stat the *requested* name too: on Linux a case mismatch
                        # usually does not exist and must not resolve to a sibling.
                        info = os.stat(part, dir_fd=fd, follow_symlinks=False)
                        for alternative in sorted(alternatives):
                            candidate = os.stat(alternative, dir_fd=fd, follow_symlinks=False)
                            if os.path.samestat(info, candidate):
                                part = alternative
                                break
                        else:
                            raise FileNotFoundError("Directory entry changed while resolving its name.")
                result.append(part)
                if i < len(parts) - 1:
                    child = _open_dir(part, fd)
                    os.close(fd)
                    fd = child
        finally:
            os.close(fd)
        return "/".join(result)

    @contextmanager
    def directory(self, relative_folder: str) -> Iterator[int]:
        fd = _open_dir(self.root)
        try:
            for part in PurePosixPath(relative_folder).parts:
                child = _open_dir(part, fd)
                os.close(fd)
                fd = child
            yield fd
        finally:
            os.close(fd)

    def read(self, path: str) -> FileRead:
        item = PurePosixPath(path)
        with self.directory(item.parent.as_posix()) as parent:
            try:
                # Inspect first to avoid opening devices/FIFOs; check again on the
                # actual descriptor so replacement between stat and open is safe.
                info = os.stat(item.name, dir_fd=parent, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode):
                    raise UnsafePath("Only regular files may be indexed; symbolic links are refused.")
                fd = os.open(item.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise UnsafePath("Symbolic links are not followed.") from exc
                raise
            with os.fdopen(fd, "rb") as source:
                before = os.fstat(source.fileno())
                if not stat.S_ISREG(before.st_mode):
                    raise UnsafePath("Only regular files may be indexed.")
                size, mtime = before.st_size, before.st_mtime_ns
                if size > self.max_file_bytes:
                    return FileRead(f"large:{size}:{mtime}:{self.max_file_bytes}", size, mtime, None,
                                    f"File exceeds the {self.max_file_bytes:,}-byte size limit.")
                data = source.read(size + 1)
                after = os.fstat(source.fileno())
                if (len(data) != size or size != after.st_size or mtime != after.st_mtime_ns
                        or before.st_ctime_ns != after.st_ctime_ns):
                    return FileRead(f"changing:{after.st_size}:{after.st_mtime_ns}", after.st_size,
                                    after.st_mtime_ns, None, "File changed while reading; rescan to retry.")
                return FileRead(hashlib.sha256(data).hexdigest(), size, mtime, data)

    def walk(self, folder: str, stopped: Callable[[], bool] | None = None) -> Iterator[tuple[str, str | None]]:
        """Yield regular files, or a path/error for an incompletely inspected subtree.

        Reopen every directory from the root by descriptor. This keeps only one
        directory handle live while indexing a file and avoids following a link
        introduced between enumeration and descent.
        """
        pending = [folder]
        while pending:
            if stopped and stopped():
                return
            current = pending.pop()
            dirs = []
            files = []
            problems = []
            try:
                with self.directory(current) as fd, os.scandir(fd) as entries:
                    for entry in entries:
                        if stopped and stopped():
                            return
                        name = entry.name
                        if name.startswith(".") or name.casefold() in SKIP_DIRECTORIES:
                            continue
                        path = name if current == "." else f"{current}/{name}"
                        try:
                            relative_path(path, folder=True)
                            if entry.is_dir(follow_symlinks=False):
                                dirs.append(path)
                            elif (PurePosixPath(name).suffix.lower() in SUPPORTED_EXTENSIONS
                                  and entry.is_file(follow_symlinks=False)):
                                files.append(path)
                        except (UnsafePath, FileNotFoundError):
                            continue
                        except OSError as exc:
                            problems.append((path, exc.strerror or "Could not inspect directory entry."))
            except (FileNotFoundError, UnsafePath):
                if current == folder:
                    raise
                continue
            except OSError as exc:
                yield current, exc.strerror or "Could not inspect directory."
                continue
            for path in sorted(files):
                yield path, None
            yield from sorted(problems)
            pending.extend(sorted(dirs, reverse=True))
