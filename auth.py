import hashlib
import hmac
import logging
import re
import secrets
import smtplib
import sqlite3
import ssl
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path


AUTH_DB_PATH = Path(__file__).resolve().parent / "accounts.db"
PBKDF2_ITERATIONS = 310_000
PASSWORD_RESET_TTL_SECONDS = 600
PASSWORD_RESET_RESEND_SECONDS = 60
PASSWORD_RESET_MAX_ATTEMPTS = 5
_LOGGER = logging.getLogger(__name__)
_PASSWORD_RESET_CONFIG_ERROR = (
    "Password reset email is not configured. The app owner must add "
    "SMTP_HOST, SMTP_PORT, SMTP_USERNAME, and SMTP_PASSWORD to Streamlit Secrets."
)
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS password_reset_codes (
                email TEXT PRIMARY KEY,
                code_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0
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


def _validate_email_settings(email_settings):
    if not isinstance(email_settings, dict):
        raise AuthError(_PASSWORD_RESET_CONFIG_ERROR)

    host = email_settings.get("host")
    username = email_settings.get("username")
    password = email_settings.get("password")
    sender = email_settings.get("sender") or username
    try:
        port = int(email_settings.get("port"))
    except (TypeError, ValueError) as exc:
        raise AuthError(_PASSWORD_RESET_CONFIG_ERROR) from exc

    use_ssl = email_settings.get("use_ssl", False)
    use_tls = email_settings.get("use_tls", not use_ssl)
    if (
        not isinstance(host, str)
        or not host.strip()
        or not isinstance(username, str)
        or not username.strip()
        or not isinstance(password, str)
        or not password
        or not isinstance(sender, str)
        or not sender.strip()
        or not 1 <= port <= 65535
        or not isinstance(use_ssl, bool)
        or not isinstance(use_tls, bool)
    ):
        raise AuthError(_PASSWORD_RESET_CONFIG_ERROR)

    return {
        "host": host.strip(),
        "port": port,
        "username": username.strip(),
        "password": password,
        "sender": sender.strip(),
        "use_ssl": use_ssl,
        "use_tls": use_tls,
    }


def _send_password_reset_code(email, code, email_settings):
    message = EmailMessage()
    message["Subject"] = "Your AI Interviewer password reset code"
    message["From"] = email_settings["sender"]
    message["To"] = email
    message.set_content(
        f"Your password reset code is {code}.\n\n"
        "It expires in 10 minutes and can be used only once. "
        "If you did not request this code, you can ignore this email."
    )

    if email_settings["use_ssl"]:
        with smtplib.SMTP_SSL(
            email_settings["host"],
            email_settings["port"],
            timeout=10,
            context=ssl.create_default_context(),
        ) as server:
            server.login(email_settings["username"], email_settings["password"])
            server.send_message(message)
    else:
        with smtplib.SMTP(
            email_settings["host"],
            email_settings["port"],
            timeout=10,
        ) as server:
            if email_settings["use_tls"]:
                server.starttls(context=ssl.create_default_context())
            server.login(email_settings["username"], email_settings["password"])
            server.send_message(message)


def request_password_reset(email, email_settings):
    normalized_email = _validate_email(email)
    settings = _validate_email_settings(email_settings)
    now = time.time()

    with _database_connection() as connection:
        account = connection.execute(
            "SELECT 1 FROM user_accounts WHERE email = ?",
            (normalized_email,),
        ).fetchone()
        if not account:
            return

        previous_request = connection.execute(
            "SELECT created_at FROM password_reset_codes WHERE email = ?",
            (normalized_email,),
        ).fetchone()
        if (
            previous_request
            and now - previous_request[0] < PASSWORD_RESET_RESEND_SECONDS
        ):
            return

    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_bytes(16)
    code_hash = hashlib.pbkdf2_hmac(
        "sha256",
        code.encode("ascii"),
        salt,
        PBKDF2_ITERATIONS,
    ).hex()
    with _database_connection() as connection:
        connection.execute(
            """
            INSERT INTO password_reset_codes
                (email, code_hash, salt, created_at, expires_at, attempts)
            VALUES (?, ?, ?, ?, ?, 0)
            ON CONFLICT(email) DO UPDATE SET
                code_hash = excluded.code_hash,
                salt = excluded.salt,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at,
                attempts = 0
            """,
            (
                normalized_email,
                code_hash,
                salt.hex(),
                now,
                now + PASSWORD_RESET_TTL_SECONDS,
            ),
        )

    try:
        _send_password_reset_code(normalized_email, code, settings)
    except (OSError, smtplib.SMTPException):
        with _database_connection() as connection:
            connection.execute(
                "DELETE FROM password_reset_codes "
                "WHERE email = ? AND code_hash = ?",
                (normalized_email, code_hash),
            )
        _LOGGER.exception("Password reset email delivery failed")


def reset_password(email, code, new_password):
    normalized_email = _validate_email(email)
    if not isinstance(code, str) or not re.fullmatch(r"\d{6}", code):
        return False

    now = time.time()
    with _database_connection() as connection:
        row = connection.execute(
            """
            SELECT code_hash, salt, expires_at, attempts
            FROM password_reset_codes
            WHERE email = ?
            """,
            (normalized_email,),
        ).fetchone()
        if not row:
            return False

        code_hash, salt_hex, expires_at, attempts = row
        if now >= expires_at or attempts >= PASSWORD_RESET_MAX_ATTEMPTS:
            connection.execute(
                "DELETE FROM password_reset_codes WHERE email = ?",
                (normalized_email,),
            )
            return False

        calculated_hash = hashlib.pbkdf2_hmac(
            "sha256",
            code.encode("ascii"),
            bytes.fromhex(salt_hex),
            PBKDF2_ITERATIONS,
        ).hex()
        if not hmac.compare_digest(calculated_hash, code_hash):
            connection.execute(
                "UPDATE password_reset_codes SET attempts = attempts + 1 "
                "WHERE email = ?",
                (normalized_email,),
            )
            return False

        password_hash = hash_password(new_password)
        updated = connection.execute(
            "UPDATE user_accounts SET password_hash = ? WHERE email = ?",
            (password_hash, normalized_email),
        )
        if updated.rowcount != 1:
            connection.execute(
                "DELETE FROM password_reset_codes WHERE email = ?",
                (normalized_email,),
            )
            return False
        connection.execute(
            "DELETE FROM password_reset_codes WHERE email = ?",
            (normalized_email,),
        )
        return True
