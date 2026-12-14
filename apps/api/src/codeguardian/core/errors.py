"""Domain errors that map to RFC 9457 problem+json responses (doc 06 §1)."""

from __future__ import annotations

PROBLEM_BASE = "https://codeguardian.dev/problems/"


class ProblemError(Exception):
    status = 400
    slug = "bad-request"
    title = "Bad request"

    def __init__(self, detail: str, *, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.headers = headers or {}

    @property
    def type_uri(self) -> str:
        return PROBLEM_BASE + self.slug


class InvalidInput(ProblemError):
    status, slug, title = 400, "invalid-input", "Invalid input"


class InputTooLarge(ProblemError):
    status, slug, title = 413, "input-too-large", "Input too large"


class UnsafeArchive(ProblemError):
    status, slug, title = 400, "unsafe-archive", "Unsafe archive"


class NotFound(ProblemError):
    status, slug, title = 404, "not-found", "Not found"


class Gone(ProblemError):
    status, slug, title = 410, "gone", "Content purged"


class Unauthorized(ProblemError):
    status, slug, title = 401, "unauthorized", "Unauthorized"


class QuotaExceeded(ProblemError):
    status, slug, title = 429, "quota-exceeded", "Quota exceeded"


class RateLimited(ProblemError):
    status, slug, title = 429, "rate-limited", "Too many requests"


class Conflict(ProblemError):
    status, slug, title = 409, "conflict", "Conflict"


class UpstreamError(ProblemError):
    status, slug, title = 502, "upstream-error", "Upstream error"
