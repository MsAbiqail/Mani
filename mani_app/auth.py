import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from jwt import InvalidTokenError
from argon2 import PasswordHasher

from mani_app.config import get_settings

settings = get_settings()
argon2_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return "argon2id$" + argon2_hasher.hash(password)


def hash_password_pbkdf2(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(dk).decode("ascii")
    return f"pbkdf2_sha256${salt_b64}${dk_b64}"


def verify_password(password: str, password_hash: str) -> bool:
    if password_hash.startswith("argon2id$"):
        try:
            argon2_hasher.verify(password_hash[len("argon2id$"):], password)
            return True
        except Exception:
            return False
    try:
        algorithm, salt_b64, digest_b64 = password_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(digest_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
        return hmac.compare_digest(actual, expected)
    except ValueError:
        return False


def create_access_token(subject: str, token_version: int = 0) -> str:
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    expire = datetime.now(timezone.utc) + expires_delta
    to_encode = {"sub": subject, "exp": expire, "token_version": token_version}
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def decode_access_token(token: str) -> tuple[str | None, int | None]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        return payload.get("sub"), payload.get("token_version")
    except InvalidTokenError:
        return None, None
