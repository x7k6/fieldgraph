"""Local Host/Origin enforcement and request budgets, before any body parsing."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Match the entire authority, including IPv6 brackets. Never resolve an incoming
# hostname or use X-Forwarded-Host to decide which browser origin to trust.
_LOCAL_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?", re.I | re.ASCII)
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
MULTIPART_OVERHEAD = 16 * 1024
JSON_BODY_LIMIT = 32 * 1024


def _authority(raw: str, scheme: str) -> tuple[str, int] | None:
    match = _LOCAL_HOST.fullmatch(raw)
    if match is None or scheme not in {"http", "https"}:
        return None
    port = int(match[2]) if match[2] else (443 if scheme == "https" else 80)
    return (match[1].lower(), port) if 1 <= port <= 65535 else None


def _write_allowed(headers: Headers, scheme: str, host: tuple[str, int]) -> bool:
    sites = headers.getlist("sec-fetch-site")
    if len(sites) > 1 or (sites and sites[0] not in {"same-origin", "none"}):
        return False
    evidence = False
    for key in ("origin", "referer"):
        values = headers.getlist(key)
        if not values:
            continue
        if len(values) != 1 or any(ord(c) <= 32 or c == "\\" for c in values[0]):
            return False
        try:
            url = urlsplit(values[0])
            if url.scheme != scheme or _authority(url.netloc, scheme) != host:
                return False
            if key == "origin" and (url.path or url.query or url.fragment):
                return False
        except ValueError:
            return False
        evidence = True
    if evidence or sites == ["same-origin"]:
        return True
    # Browsers with an opaque/stripped origin must not turn a simple form POST
    # into a write. Native local API clients need no browser-specific headers.
    return not (
        sites or "sec-fetch-mode" in headers or "sec-fetch-dest" in headers
        or headers.get("user-agent", "").lower().startswith("mozilla/")
    )


class LocalBoundary:
    def __init__(self, app: ASGIApp, *, max_file_bytes: int) -> None:
        self.app = app
        self.upload_limit = max_file_bytes + MULTIPART_OVERHEAD

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)

        async def send_safe(message: Message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out["X-Content-Type-Options"] = "nosniff"
                out["X-Frame-Options"] = "DENY"
                out["Cross-Origin-Resource-Policy"] = "same-origin"
                out["Referrer-Policy"] = "same-origin"
                out["Content-Security-Policy"] = (
                    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'; "
                    "frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
                )
                if scope["path"].startswith("/api/"):
                    out["Cache-Control"] = "no-store"
            await send(message)

        async def reject(status: int, detail: str) -> None:
            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send_safe)

        hosts = headers.getlist("host")
        scheme = scope["scheme"]
        host = _authority(hosts[0], scheme) if len(hosts) == 1 else None
        if host is None:
            await reject(400, "Use a loopback Host: localhost, 127.0.0.1, or [::1].")
            return
        if scope["method"] in _SAFE_METHODS:
            await self.app(scope, receive, send_safe)
            return
        if not _write_allowed(headers, scheme, host):
            await reject(403, "Browser writes must come from the same origin.")
            return

        path = scope["path"].rstrip("/")
        if path == "/api/scan" and scope["method"] == "POST":
            content_types = headers.getlist("content-type")
            if (len(content_types) != 1
                    or content_types[0].split(";", 1)[0].strip().lower() != "application/json"):
                await reject(415, "Send the scan folder as application/json.")
                return
        limit = self.upload_limit if path == "/api/upload" else JSON_BODY_LIMIT
        lengths = headers.getlist("content-length")
        too_large = f"Request body exceeds the {limit}-byte limit."
        if lengths:
            if (len(lengths) != 1 or "transfer-encoding" in headers
                    or not re.fullmatch(r"[0-9]+", lengths[0])):
                await reject(400, "Invalid request length.")
                return
            digits = lengths[0].lstrip("0") or "0"
            if len(digits) > len(str(limit)) or int(digits) > limit:
                await reject(413, too_large)
                return

        received = 0

        async def bounded_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, too_large)
            return message

        await self.app(scope, bounded_receive, send_safe)
