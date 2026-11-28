"""Configuration for one local Fieldgraph process and one vault."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
DEFAULT_FILE_BYTES = 8 * 1024 * 1024
DEFAULT_WATCH_INTERVAL = 5.0


def _configured_path(value: str | Path, setting: str) -> Path:
    if not str(value).strip():
        raise ValueError(f"{setting} must be a filesystem path.")
    path = Path(value).expanduser()
    if path.is_symlink():
        raise ValueError(f"{setting} must not be a symbolic link.")
    return path.resolve()


@dataclass(frozen=True, slots=True)
class Settings:
    vault_root: Path
    db_path: Path
    watch_interval: float
    max_file_bytes: int

    @classmethod
    def load(
        cls,
        *,
        vault_root: str | Path | None = None,
        db_path: str | Path | None = None,
        watch_interval: float | None = None,
        max_file_bytes: int | None = None,
    ) -> Settings:
        vault = _configured_path(
            vault_root if vault_root is not None else os.environ.get(
                "KG_VAULT_ROOT", PROJECT_ROOT / "data" / "sample_vault"
            ),
            "KG_VAULT_ROOT",
        )
        db = _configured_path(
            db_path if db_path is not None else os.environ.get(
                "KG_DB_PATH", PROJECT_ROOT / "data" / "fieldgraph.sqlite3"
            ),
            "KG_DB_PATH",
        )
        if db.is_relative_to(vault):
            raise ValueError("KG_DB_PATH must be outside the vault.")
        if (vault.is_relative_to(FRONTEND_DIST) or FRONTEND_DIST.is_relative_to(vault)
                or db.is_relative_to(FRONTEND_DIST)):
            raise ValueError("Private vault/database paths must be separate from the public frontend build.")

        try:
            interval = float(watch_interval if watch_interval is not None else os.environ.get(
                "KG_WATCH_INTERVAL", DEFAULT_WATCH_INTERVAL
            ))
            if not math.isfinite(interval) or not 0 <= interval <= 31_536_000:
                raise ValueError
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("KG_WATCH_INTERVAL must be between 0 and 31536000 seconds (0 disables polling).") from exc

        raw_size = max_file_bytes if max_file_bytes is not None else os.environ.get(
            "KG_MAX_FILE_BYTES", DEFAULT_FILE_BYTES
        )
        try:
            if not isinstance(raw_size, (int, str)) or isinstance(raw_size, bool):
                raise ValueError
            size = int(raw_size)
            if not 1 <= size <= 1_073_741_824:
                raise ValueError
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("KG_MAX_FILE_BYTES must be an integer between 1 byte and 1 GiB.") from exc
        return cls(vault, db, interval, size)

    def prepare(self) -> None:
        """Create storage at startup, never on module import or during app construction."""
        if self.vault_root.is_symlink() or self.db_path.is_symlink():
            raise ValueError("The configured vault/database must not be a symbolic link.")
        self.vault_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
