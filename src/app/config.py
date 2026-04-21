from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    api_key: str = Field(..., description="Static API key for X-API-Key header")
    debug: bool = False

    # Database
    database_url: str = Field(..., description="Async SQLAlchemy database URL")

    # RabbitMQ
    rabbitmq_url: str = Field(..., description="AMQP connection URL")

    # Outbox relay
    outbox_poll_interval: float = Field(default=2.0, gt=0)


settings = Settings()
