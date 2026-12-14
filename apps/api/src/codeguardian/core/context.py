"""Request/review correlation IDs carried through async code via contextvars."""

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
review_id_var: ContextVar[str | None] = ContextVar("review_id", default=None)
node_var: ContextVar[str | None] = ContextVar("node", default=None)
agent_var: ContextVar[str | None] = ContextVar("agent", default=None)
