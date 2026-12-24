import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


AUTH_DB_PATH = Path(__file__).resolve().parent / "accounts.db"
PBKDF2_ITERATIONS = 310_000
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DUMMY_SALT = bytes(16)
_DUMMY_HASH = hashlib.pbkdf2_hmac(
    "sha256",
    b"invalid-login-password",
    _DUMMY_SALT,
    PBKDF2_ITERATIONS,
).hex()
_DUMMY_PASSWORD_HASH = (
    f"pbkdf2_sha256${PBKDF2_ITERATIONS}${_DUMMY_SALT.hex()}${_DUMMY_HASH}"
)


@contextmanager
def _database_connection():
    connection = sqlite3.connect(AUTH_DB_PATH)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


class AuthError(ValueError):
    """An account form contains invalid or unavailable credentials."""


def initialize_auth_db():
    with _database_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS user_accounts (
                email TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )


def normalize_email(email):
    return email.strip().casefold()


def _validate_email(email):
    normalized = normalize_email(email)
    if len(normalized) > 254 or not EMAIL_PATTERN.fullmatch(normalized):
        raise AuthError("Enter a valid email address.")
    return normalized


def hash_password(password):
    if len(password) < 12:
        raise AuthError("Use a password with at least 12 characters.")
    if len(password) > 1024:
        raise AuthError("The password is too long.")

    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${password_hash.hex()}"


def _verify_password(password, encoded_hash):
    try:
        algorithm, iterations, salt_hex, expected_hash = encoded_hash.split("$", 3)
        if (
            algorithm != "pbkdf2_sha256"
            or not 100_000 <= int(iterations) <= 1_000_000
            or len(bytes.fromhex(salt_hex)) != 16
            or len(expected_hash) != 64
        ):
            return False
        calculated = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        ).hex()
        return hmac.compare_digest(calculated, expected_hash)
    except (ValueError, TypeError, OverflowError):
        return False


def create_account(email, password):
    normalized_email = _validate_email(email)
    password_hash = hash_password(password)
    created_at = datetime.now(timezone.utc).isoformat()
    try:
        with _database_connection() as connection:
            connection.execute(
                "INSERT INTO user_accounts (email, password_hash, created_at) "
                "VALUES (?, ?, ?)",
                (normalized_email, password_hash, created_at),
            )
    except sqlite3.IntegrityError as exc:
        raise AuthError(
            "An account with this email already exists. Please log in instead."
        ) from exc
    return normalized_email


def authenticate(email, password):
    normalized_email = normalize_email(email)
    if len(normalized_email) > 254 or len(password) > 1024:
        _verify_password("invalid", _DUMMY_PASSWORD_HASH)
        return False

    with _database_connection() as connection:
        row = connection.execute(
            "SELECT password_hash FROM user_accounts WHERE email = ?",
            (normalized_email,),
        ).fetchone()

    stored_hash = row[0] if row else _DUMMY_PASSWORD_HASH
    password_matches = _verify_password(password, stored_hash)
    return row is not None and password_matches
