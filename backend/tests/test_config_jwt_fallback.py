"""Development JWT secret fallback."""

import pytest

from app.config import Settings


def test_empty_jwt_secret_uses_development_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    settings = Settings(
        jwt_secret="",
        app_environment="development",
        _env_file=None,
    )
    assert settings.jwt_secret == "local-dev-jwt-secret-with-32-byte-minimum-length"


def test_production_rejects_empty_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValueError, match="JWT_SECRET is required"):
        Settings(jwt_secret="", app_environment="production", _env_file=None)


def test_production_accepts_explicit_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    secret = "production-jwt-secret-with-32-byte-minimum"
    settings = Settings(jwt_secret=secret, app_environment="production", _env_file=None)
    assert settings.jwt_secret == secret
