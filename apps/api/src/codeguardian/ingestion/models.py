from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from codeguardian.security.redaction import SecretHit


@dataclass
class IngestedFile:
    path: str
    language: str
    content_redacted: str | None
    content_sha256: str
    size_bytes: int
    line_count: int
    skipped: bool = False
    skip_reason: str | None = None
    secret_hits: list[SecretHit] = field(default_factory=list)


@dataclass
class IngestionResult:
    input_kind: str
    source_label: str
    files: list[IngestedFile]
    source_ref: str | None = None
    limits_applied: dict[str, object] = field(default_factory=dict)

    @property
    def reviewable(self) -> list[IngestedFile]:
        return [f for f in self.files if not f.skipped]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
