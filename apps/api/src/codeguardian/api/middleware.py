"""Request ID propagation, access logging, body-size guard and per-IP rate limiting."""

from __future__ import annotations

import logging
import secrets
import time
from collections import defaultdict, deque

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from codeguardian.api.problems import problem
from codeguardian.core.config import Settings
from codeguardian.core.context import request_id_var

logger = logging.getLogger("codeguardian.access")


def client_ip(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RequestContextMiddleware:
    """Pure ASGI (works for WebSockets too): binds request_id, sets X-Request-ID."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        rid = secrets.token_hex(8)
        token = request_id_var.set(rid)
        t0 = time.monotonic()
        status = {"code": 0}

        async def send_wrapper(message: dict) -> None:  # type: ignore[type-arg]
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", rid.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            if scope["type"] == "http":
                logger.info(
                    "request",
                    extra={
                        "fields": {
                            "method": scope.get("method"),
                            "path": scope.get("path"),
                            "status": status["code"],
                            "ms": int((time.monotonic() - t0) * 1000),
                        }
                    },
                )
            request_id_var.reset(token)


class GuardMiddleware:
    """Content-Length guard + sliding-window per-IP rate limit for /api routes."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.s = settings
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        resp: Response | None = None
        length = request.headers.get("content-length")
        limit = self.s.max_upload_bytes + 64 * 1024  # multipart overhead
        if length and length.isdigit() and int(length) > limit:
            resp = problem(
                request,
                413,
                "input-too-large",
                "Input too large",
                f"Request body exceeds {self.s.max_upload_mb} MB.",
            )
        else:
            ip = client_ip(request, self.s.trust_proxy_headers)
            now = time.monotonic()
            window = self.hits[ip]
            while window and window[0] < now - 60:
                window.popleft()
            if len(window) >= self.s.rate_limit_per_minute:
                retry = max(1, int(60 - (now - window[0])))
                resp = problem(
                    request,
                    429,
                    "rate-limited",
                    "Too many requests",
                    "Slow down and retry shortly.",
                    {"Retry-After": str(retry)},
                )
            else:
                window.append(now)
                if len(self.hits) > 10_000:  # bound memory
                    self.hits.clear()
        if resp is not None:
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)
