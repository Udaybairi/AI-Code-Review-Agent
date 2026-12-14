"""Application settings, loaded from environment variables (doc 03 §6)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_ANALYZER_CONFIGS = REPO_ROOT / "packages" / "analyzer-configs"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"

    # --- database ---------------------------------------------------------------
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/codeguardian"
    # LangGraph checkpoint tables live in their own schema, owned by the library (ADR-0003).
    checkpoint_schema: str = "langgraph"
    use_postgres_checkpointer: bool = True

    # --- http -------------------------------------------------------------------
    # Comma-separated in env (NoDecode: parsed by _split_csv, not as JSON).
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    public_base_url: str = "http://localhost:8000"
    rate_limit_per_minute: int = 60
    trust_proxy_headers: bool = False  # True behind Render's proxy: use X-Forwarded-For
    session_ttl_days: int = 30

    # --- llm --------------------------------------------------------------------
    llm_provider: Literal["gemini", "fake", "none"] = "none"
    gemini_api_key: str | None = None
    model_specialist: str = "gemini-3.5-flash-lite"
    model_reasoner: str = "gemini-3.6-flash"
    model_embedding: str = "gemini-embedding-001"
    llm_timeout_s: float = 60.0
    llm_max_concurrency: int = 4
    # Unofficial free-tier limits (doc 09 §1.2); verify in AI Studio and override via env.
    rpm_limits: dict[str, int] = Field(
        default_factory=lambda: {"gemini-3.5-flash-lite": 15, "gemini-3.6-flash": 5}
    )
    rpd_limits: dict[str, int] = Field(
        default_factory=lambda: {"gemini-3.5-flash-lite": 500, "gemini-3.6-flash": 20}
    )
    max_daily_llm_usd: float = 0.50
    llm_cache_enabled: bool = True
    llm_cache_ttl_days: int = 30
    agents_enabled: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["security", "bug", "quality", "performance", "testing"]
    )
    conflict_resolution_enabled: bool = True

    # --- limits (doc 09 §4) -----------------------------------------------------------
    max_upload_mb: float = 5
    max_uncompressed_mb: float = 20
    max_files_per_review: int = 50
    max_lines_per_file: int = 2000
    max_tokens_per_review: int = 150_000
    max_repo_size_kb: int = 10_000
    live_reviews_per_user_per_day: int = 3
    max_concurrent_reviews: int = 2
    chunk_target_tokens: int = 7000
    retention_hours: int = 24

    # --- analyzers ----------------------------------------------------------------------
    analyzer_configs_dir: Path = DEFAULT_ANALYZER_CONFIGS
    analyzer_timeout_s: float = 60.0
    analyzer_memory_mb: int = 1024
    semgrep_enabled: bool = True
    semgrep_memory_mb: int = 4096  # address space (RLIMIT_AS); engine reserves a lot
    eslint_enabled: bool = True
    workspace_root: Path | None = None  # default: system temp dir

    # --- github -------------------------------------------------------------------
    github_token: str | None = None  # optional read-only token for rate-limit headroom
    github_api_url: str = "https://api.github.com"

    @field_validator("cors_origins", "agents_enabled", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip().startswith("["):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)

    @property
    def max_uncompressed_bytes(self) -> int:
        return int(self.max_uncompressed_mb * 1024 * 1024)

    @property
    def checkpoint_conninfo(self) -> str:
        """psycopg conninfo for the LangGraph saver, pinned to its own schema."""
        url = self.database_url.replace("postgresql+psycopg://", "postgresql://")
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}options=-csearch_path%3D{self.checkpoint_schema}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
