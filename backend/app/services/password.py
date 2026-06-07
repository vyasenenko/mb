"""Password hashing and verification."""

import bcrypt

from app.config import settings

DEMO_PASSWORD = "DemoPass123!"


def hash_password(plain: str) -> str:
    salt = bcrypt.gensalt(rounds=settings.bcrypt_rounds)
    return bcrypt.hashpw(plain.encode(), salt).decode()


def verify_password(plain: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(plain.encode(), password_hash.encode())
    except ValueError:
        return False


def is_legacy_dev_hash(password_hash: str) -> bool:
    return password_hash == "dev"
