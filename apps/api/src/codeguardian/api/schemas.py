"""Public API shapes (doc 06 §2). The frontend's types are generated from this OpenAPI."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl


class PasteRequest(BaseModel):
    filename: str = Field(default="snippet.py", max_length=200)
    language: Literal["python", "javascript", "typescript"] | None = None
    content: str = Field(min_length=1)


class GithubRequest(BaseModel):
    url: HttpUrl
    ref: str | None = Field(default=None, max_length=200)


class SessionCreated(BaseModel):
    token: str
    expires_at: datetime


class ReviewCreated(BaseModel):
    review_id: uuid.UUID
    status: str
    ws_url: str
    limits_applied: dict[str, Any]


class Counts(BaseModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    uncertain: int = 0


class ReviewSummary(BaseModel):
    id: uuid.UUID
    status: str
    input_kind: str
    source_label: str | None
    is_demo: bool
    demo_slug: str | None
    degraded: bool
    created_at: datetime
    completed_at: datetime | None
    counts: Counts


class ReviewDetail(ReviewSummary):
    degraded_reason: str | None
    progress: dict[str, Any]
    total_cost_usd: str
    total_input_tokens: int
    total_output_tokens: int
    error: str | None
    limits_applied: dict[str, Any]
    config: dict[str, Any]
    purged: bool


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


class FileInfo(BaseModel):
    id: uuid.UUID
    path: str
    language: str
    line_count: int
    skipped: bool
    skip_reason: str | None
    finding_counts: dict[str, int]


class FileContent(BaseModel):
    path: str
    language: str
    content: str


class Source(BaseModel):
    type: str
    name: str
    rule_id: str | None = None
    prompt_version: str | None = None


class Evidence(BaseModel):
    kind: str
    start_line: int | None
    end_line: int | None
    content: str | None
    source_name: str | None


class FindingOut(BaseModel):
    id: uuid.UUID
    file_id: uuid.UUID
    path: str
    start_line: int
    end_line: int
    category: str
    severity: str
    title: str
    explanation: str
    why_it_matters: str | None
    recommended_fix: str | None
    suggested_code: str | None
    confidence: float | None
    verification_status: str
    likely_false_positive: bool
    conflict_note: str | None
    sources: list[Source]
    evidence: list[Evidence] = Field(default_factory=list)


class FindingsPage(BaseModel):
    items: list[FindingOut]
    next_cursor: str | None
    counts: Counts


class TelemetryRow(BaseModel):
    agent: str
    chunk_id: str | None
    model: str | None
    prompt_version: str | None
    status: str
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cost_usd: str
    latency_ms: int
    attempts: int
    findings_count: int
    error: str | None


class Event(BaseModel):
    seq: int
    type: str
    ts: str
    payload: dict[str, Any]


class EventsPage(BaseModel):
    events: list[Event]
    last_seq: int
    status: str


class Limits(BaseModel):
    max_files: int
    max_file_lines: int
    max_upload_mb: float
    max_zip_mb: float
    max_tokens_per_review: int
    live_reviews_per_day: int
    retention_hours: int
    llm_enabled: bool
    llm_provider_notice: str
