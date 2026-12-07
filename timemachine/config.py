from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./timemachine.db"
    redis_url: str = "redis://localhost:6379/0"
    celery_eager: bool = False  # True => replay runs inline (tests, demo without Redis)

    ingest_token: str = "dev-ingest-token"  # recorder middleware must send this
    replay_timeout_seconds: float = 10.0
    replay_concurrency: int = 8

    # latency is flagged only if new > old * factor AND the increase is > min_ms
    latency_factor: float = 2.0
    latency_min_ms: float = 50.0

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"


@lru_cache
def get_settings() -> Settings:
    return Settings()
