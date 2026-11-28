"""Manage real loopback servers for integration checks, including failure cleanup."""

from __future__ import annotations

import os
from pathlib import Path
import signal
import socket
import subprocess
import time
from contextlib import contextmanager
from typing import Iterator
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def service(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    ready_url: str,
    log: Path,
    timeout: float = 30.0,
) -> Iterator[subprocess.Popen]:
    """Start one service, wait for HTTP readiness, reap it even on an assertion."""
    opener = build_opener(ProxyHandler({}))
    with log.open("wb") as output:
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            env={**os.environ, **env},
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=os.name == "posix",
        )
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and proc.poll() is None:
            try:
                with opener.open(ready_url, timeout=1) as response:
                    if response.status == 200:
                        break
            except (URLError, OSError):
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError(f"{ready_url} did not start:\n{log.read_text(errors='replace')[-6000:]}")
        yield proc
    finally:
        if proc.poll() is None:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
                proc.wait(timeout=10)
