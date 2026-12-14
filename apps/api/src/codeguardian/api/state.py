"""Process-wide application state, built in the lifespan and stored on app.state."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from codeguardian.core.config import Settings
from codeguardian.db.session import Database
from codeguardian.llm.service import LLMService
from codeguardian.services.events import EventBus
from codeguardian.services.runner import ReviewRunner

TICKET_TTL_S = 60


@dataclass
class WsTickets:
    """Single-use, 60-second WebSocket tickets (doc 06 §3, option a). In-memory: Phase 1 runs
    one instance; move to the DB if the API ever scales out."""

    _tickets: dict[str, tuple[str, float]] = field(default_factory=dict)

    def issue(self, review_id: str) -> str:
        self._gc()
        t = secrets.token_urlsafe(24)
        self._tickets[t] = (review_id, time.monotonic() + TICKET_TTL_S)
        return t

    def redeem(self, ticket: str, review_id: str) -> bool:
        self._gc()
        entry = self._tickets.pop(ticket, None)
        return entry is not None and entry[0] == review_id and entry[1] > time.monotonic()

    def _gc(self) -> None:
        now = time.monotonic()
        for k in [k for k, (_, exp) in self._tickets.items() if exp < now]:
            self._tickets.pop(k, None)


@dataclass
class AppState:
    settings: Settings
    db: Database
    events: EventBus
    llm: LLMService | None
    runner: ReviewRunner
    checkpointer: Any | None
    tickets: WsTickets = field(default_factory=WsTickets)
