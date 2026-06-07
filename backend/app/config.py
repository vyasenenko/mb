"""Pickup Operations Platform — Configuration."""

import os

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    app_name: str = "Pickup Operations API"
    app_version: str = "0.1.0"
    app_environment: str = "development"

    # PostgreSQL
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "agent_db"
    postgres_user: str = "agent"
    postgres_password: str = "changeme_in_production"

    # Backend
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    backend_cors_origins: str = "http://localhost:3000"

    # Development auth (non-production)
    dev_auth_enabled: bool = False
    dev_auth_token_prefix: str = "dev"

    # JWT / session
    jwt_secret: str = ""
    jwt_issuer: str = "pickup-platform"
    jwt_audience: str = "pickup-api"
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 604800
    refresh_reuse_grace_seconds: int = 30
    jwt_clock_skew_seconds: int = 30

    # Password hashing
    bcrypt_rounds: int = 12

    # Cookies
    auth_cookie_domain: str | None = None
    auth_cookie_secure: bool | None = None

    # Demo / dev flags
    demo_password_upgrade_enabled: bool = False
    invitation_token_disclosure_enabled: bool = False

    # Rate limiting
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_login_max: int = 20
    auth_rate_limit_login_window_seconds: int = 60
    auth_rate_limit_refresh_max: int = 60
    auth_rate_limit_refresh_window_seconds: int = 60
    trusted_proxy_enabled: bool = False
    trusted_proxy_cidrs: str = ""

    # S3 / MinIO (retained for compose compatibility)
    s3_endpoint_url: str = "http://minio:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "agent-content"
    s3_public_url: str = "http://localhost:9000/agent-content"

    @property
    def postgres_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]

    @property
    def cookie_secure(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return self.app_environment != "development"

    @property
    def trusted_proxy_cidr_list(self) -> list[str]:
        return [c.strip() for c in self.trusted_proxy_cidrs.split(",") if c.strip()]

    @field_validator("jwt_secret")
    @classmethod
    def _strip_jwt_secret(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def _validate_secrets_and_dev_defaults(self) -> "Settings":
        if self.app_environment != "production" and not self.jwt_secret:
            self.jwt_secret = "local-dev-jwt-secret-with-32-byte-minimum-length"
        if self.app_environment == "production":
            if not self.jwt_secret:
                raise ValueError("JWT_SECRET is required when APP_ENVIRONMENT=production")
            if len(self.jwt_secret.encode()) < 32:
                raise ValueError("JWT_SECRET must be at least 32 bytes in production")
        return self

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


# Re-read env after pytest may have set variables before import.
settings = Settings()
if os.environ.get("JWT_SECRET"):
    settings = Settings(_env_file=None)
