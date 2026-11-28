from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "MotorClaim AI POC"
    environment: str = "development"  # development | test | production
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'motorclaim.db'}"
    postgres_url: str = ""  # hosting-provided Postgres URL (Vercel/Supabase); used when DATABASE_URL is sqlite
    db_schema: str = ""  # Postgres only: keep every table in this schema (e.g. "motorclaim") so shared databases stay untouched
    upload_dir: str = str(BASE_DIR / "data" / "uploads")
    max_upload_bytes: int = 5 * 1024 * 1024

    jwt_secret: str = "dev-only-change-me-please-use-32+chars-secret"
    jwt_algorithm: str = "HS256"
    jwt_ttl_minutes: int = 480

    demo_password: str = "Demo@1234"
    seed_demo_data: bool = True
    cors_origins: str = "http://localhost:5173,http://localhost:8000"
    static_dir: str = ""  # built frontend directory served by the API when set

    # LLM is optional and only ever used for narrative summaries (never decisions).
    llm_provider: str = "stub"  # stub | anthropic
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"

    # Agentic layer: reasoning and document reading. With llm_provider="stub" it runs the offline heuristic provider, so no
    # data leaves the process. With "anthropic" it calls the model, still behind the same deterministic guardrails.
    agentic_enabled: bool = True
    agentic_timeout_s: float = 20.0

    login_rate_limit_per_minute: int = 10

    @property
    def effective_database_url(self) -> str:
        if self.postgres_url and self.database_url.startswith("sqlite"):
            return self.postgres_url
        return self.database_url

    def assert_safe_for_production(self) -> None:
        if self.environment == "production":
            if self.jwt_secret.startswith("dev-only") or len(self.jwt_secret) < 32:
                raise RuntimeError("JWT_SECRET must be set to a strong value in production")
            if self.seed_demo_data:
                raise RuntimeError("SEED_DEMO_DATA must be false in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
