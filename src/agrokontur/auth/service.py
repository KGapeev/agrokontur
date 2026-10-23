"""Пароль хранится как хеш argon2. Пустой запуск создаёт администратора из окружения один раз."""

from __future__ import annotations

import os
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from agrokontur.journal.log import write_event

ROLES = ("analyst", "methodologist", "steward", "product_owner", "access_admin")
_HASHER = PasswordHasher()


@dataclass
class User:
    login: str
    role: str


def _account_password(env_key: str) -> tuple[str, bool]:
    """Пустое значение и заполнитель «замените» не становятся известным паролем."""

    value = os.environ.get(env_key, "").strip()
    if not value or value == "замените":
        return secrets.token_urlsafe(18), True
    return value, False


def _ensure_account(conn: sqlite3.Connection, login: str, password: str, role: str, generated: bool) -> None:
    if conn.execute("SELECT 1 FROM app_user WHERE login=?", (login,)).fetchone():
        return
    create_user(conn, login, password, role)
    if generated:
        print(
            f"АгроКонтур: учётная запись {login} создана, пароль (один раз): {password}",
            flush=True,
        )


def bootstrap(conn: sqlite3.Connection) -> None:
    """Администратор создаётся один раз. Существующая строка не перезаписывается."""

    login = os.environ.get("AGRO_BOOTSTRAP_LOGIN", "").strip() or "admin"
    password, generated = _account_password("AGRO_BOOTSTRAP_PASSWORD")
    _ensure_account(conn, login, password, "access_admin", generated)
    conn.commit()


def create_user(conn: sqlite3.Connection, login: str, password: str, role: str) -> None:
    if role not in ROLES:
        raise ValueError("неизвестная роль")
    conn.execute(
        "INSERT INTO app_user (login, password_hash, role) VALUES (?,?,?)",
        (login.strip(), _HASHER.hash(password), role),
    )


def disable_user(conn: sqlite3.Connection, login: str) -> None:
    from datetime import datetime, timezone

    conn.execute(
        "UPDATE app_user SET disabled_at=? WHERE login=?",
        (datetime.now(timezone.utc).isoformat(), login),
    )


def _locked(conn: sqlite3.Connection, login: str) -> bool:
    row = conn.execute("SELECT locked_until FROM auth_guard WHERE login=?", (login,)).fetchone()
    if row is None or not row["locked_until"]:
        return False
    until = datetime.fromisoformat(row["locked_until"])
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return until > datetime.now(timezone.utc)


def _register_failure(conn: sqlite3.Connection, login: str) -> None:
    row = conn.execute("SELECT failures FROM auth_guard WHERE login=?", (login,)).fetchone()
    failures = (int(row["failures"]) if row else 0) + 1
    locked_until = None
    if failures >= 5:
        locked_until = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    conn.execute(
        """
        INSERT INTO auth_guard (login, failures, locked_until) VALUES (?,?,?)
        ON CONFLICT(login) DO UPDATE SET failures=excluded.failures, locked_until=excluded.locked_until
        """,
        (login, failures, locked_until),
    )
    write_event(conn, login, "login_failed", result="отказ")


def _clear_failures(conn: sqlite3.Connection, login: str) -> None:
    conn.execute("DELETE FROM auth_guard WHERE login=?", (login,))


def authenticate(conn: sqlite3.Connection, login: str, password: str) -> User | None:
    login = login.strip()
    if _locked(conn, login):
        write_event(conn, login, "login_failed", result="отказ")
        conn.commit()
        return None
    row = conn.execute("SELECT * FROM app_user WHERE login=?", (login,)).fetchone()
    if row is None or row["disabled_at"]:
        _register_failure(conn, login)
        conn.commit()
        return None
    try:
        _HASHER.verify(row["password_hash"], password)
    except VerifyMismatchError:
        _register_failure(conn, login)
        conn.commit()
        return None
    _clear_failures(conn, login)
    conn.commit()
    return User(login=row["login"], role=row["role"])


def list_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT login, role, disabled_at FROM app_user ORDER BY login"))
