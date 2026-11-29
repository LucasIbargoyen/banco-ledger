from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://bank:bank@localhost:5432/bank"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout_seconds: float = 10.0
    db_command_timeout_seconds: float = 5.0

    rate_limit_requests: int = 100
    rate_limit_window_seconds: int = 60

    api_key: str = "change-me-local-dev-key"
    log_level: str = "INFO"


settings = Settings()
