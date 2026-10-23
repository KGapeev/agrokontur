"""Пароль хранится как хеш argon2. Пустой запуск создаёт администратора из окружения один раз."""

from __future__ import annotations

import os
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from agrokontur.journal.log import write_event

ROLES = ("analyst", "methodologist", "steward", "product_owner", "access_admin")
LOGIN_MAX = 64
LOCK_AFTER = 5
LOCK_MINUTES = 10
WINDOW_MINUTES = 15
_HASHER = PasswordHasher()
# Фиктивный хеш считается и для несуществующего логина, чтобы время ответа его не выдавало.
_DUMMY_HASH = _HASHER.hash("agrokontur-dummy-timing")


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
    login = login.strip()
    if not login or len(login) > LOGIN_MAX:
        raise ValueError("учётная запись слишком длинная")
    conn.execute(
        "INSERT INTO app_user (login, password_hash, role) VALUES (?,?,?)",
        (login, _HASHER.hash(password), role),
    )
    write_event(conn, login, "user_created", result=role)


def disable_user(conn: sqlite3.Connection, login: str, actor: str | None = None) -> None:
    login = login.strip()[:LOGIN_MAX]
    conn.execute(
        "UPDATE app_user SET disabled_at=? WHERE login=?",
        (datetime.now(timezone.utc).isoformat(), login),
    )
    write_event(conn, (actor or login)[:LOGIN_MAX], "user_disabled", result=login)


def set_password(conn: sqlite3.Connection, login: str, password: str, actor: str | None = None) -> None:
    """Меняет хеш существующей учётки. Пароль в журнал не пишется. Блокировка входа снимается."""

    login = login.strip()
    if not login or len(login) > LOGIN_MAX:
        raise ValueError("учётная запись не найдена")
    secret = password if isinstance(password, str) else ""
    if not secret.strip() or secret.strip() == "замените":
        raise ValueError("пароль пустой")
    row = conn.execute("SELECT 1 FROM app_user WHERE login=?", (login,)).fetchone()
    if row is None:
        raise ValueError("учётная запись не найдена")
    conn.execute(
        "UPDATE app_user SET password_hash=? WHERE login=?",
        (_HASHER.hash(secret), login),
    )
    conn.execute("DELETE FROM auth_guard WHERE login=?", (login,))
    write_event(conn, (actor or login)[:LOGIN_MAX], "password_changed", result=login)


def clear_lock(conn: sqlite3.Connection, login: str, actor: str | None = None) -> None:
    """Снимает блокировку и окно неудач. Учётную запись не удаляет."""

    login = login.strip()[:LOGIN_MAX]
    conn.execute("DELETE FROM auth_guard WHERE login=?", (login,))
    write_event(conn, (actor or login)[:LOGIN_MAX], "login_unlocked", result=login)


def list_locks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT login, failures, locked_until FROM auth_guard ORDER BY login"))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _verify(stored: str, password: str) -> bool:
    try:
        _HASHER.verify(stored, password)
    except VerificationError:
        return False
    return True


def _reset_if_stale(conn: sqlite3.Connection, login: str, now: datetime) -> None:
    """Просроченный замок и окно старше 15 минут обнуляют счётчик до новой попытки."""

    row = conn.execute(
        "SELECT failures, locked_until, window_start FROM auth_guard WHERE login=?",
        (login,),
    ).fetchone()
    if row is None:
        return
    until = _parse(row["locked_until"])
    started = _parse(row["window_start"])
    if until is not None and until > now:
        return
    window_over = started is None or now - started > timedelta(minutes=WINDOW_MINUTES)
    if until is not None or window_over:
        conn.execute("DELETE FROM auth_guard WHERE login=?", (login,))


def _locked(conn: sqlite3.Connection, login: str, now: datetime) -> bool:
    row = conn.execute("SELECT locked_until FROM auth_guard WHERE login=?", (login,)).fetchone()
    until = _parse(row["locked_until"]) if row else None
    return until is not None and until > now


def _register_failure(conn: sqlite3.Connection, login: str, now: datetime) -> None:
    row = conn.execute(
        "SELECT failures, window_start FROM auth_guard WHERE login=?",
        (login,),
    ).fetchone()
    failures = (int(row["failures"]) if row else 0) + 1
    window_start = row["window_start"] if row and row["window_start"] else now.isoformat()
    locked_until = None
    event = "login_failed"
    result = "отказ"
    if failures >= LOCK_AFTER:
        locked_until = (now + timedelta(minutes=LOCK_MINUTES)).isoformat()
        event = "login_locked"
        result = "блокировка"
    conn.execute(
        """
        INSERT INTO auth_guard (login, failures, locked_until, window_start) VALUES (?,?,?,?)
        ON CONFLICT(login) DO UPDATE SET
            failures=excluded.failures,
            locked_until=excluded.locked_until,
            window_start=excluded.window_start
        """,
        (login, failures, locked_until, window_start),
    )
    write_event(conn, login, event, result=result)


def _clear_failures(conn: sqlite3.Connection, login: str) -> None:
    conn.execute("DELETE FROM auth_guard WHERE login=?", (login,))


def authenticate(conn: sqlite3.Connection, login: str, password: str) -> User | None:
    login = (login or "").strip()
    now = _now()
    if not login or len(login) > LOGIN_MAX:
        _verify(_DUMMY_HASH, password)
        write_event(conn, login[:LOGIN_MAX], "login_failed", result="отказ")
        conn.commit()
        return None
    row = conn.execute("SELECT * FROM app_user WHERE login=?", (login,)).fetchone()
    stored = row["password_hash"] if row is not None else _DUMMY_HASH
    ok = _verify(stored, password)
    if row is not None and not row["disabled_at"]:
        _reset_if_stale(conn, login, now)
        if _locked(conn, login, now):
            write_event(conn, login, "login_failed", result="блокировка")
            conn.commit()
            return None
    if row is None or row["disabled_at"] or not ok:
        if row is not None and not row["disabled_at"]:
            _register_failure(conn, login, now)
        else:
            write_event(conn, login, "login_failed", result="отказ")
        conn.commit()
        return None
    _clear_failures(conn, login)
    write_event(conn, login, "login_ok", result="вход")
    conn.commit()
    return User(login=row["login"], role=row["role"])


def list_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT login, role, disabled_at FROM app_user ORDER BY login"))
