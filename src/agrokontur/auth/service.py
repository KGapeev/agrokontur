"""Пароль хранится как хеш argon2. Пустой запуск создаёт администратора из окружения один раз."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from agrokontur.journal.log import write_event

ROLES = ("analyst", "methodologist", "steward", "product_owner", "access_admin")
_HASHER = PasswordHasher()


@dataclass
class User:
    login: str
    role: str


def bootstrap(conn: sqlite3.Connection) -> None:
    existing = conn.execute("SELECT COUNT(*) AS n FROM app_user").fetchone()["n"]
    if existing:
        # Пароль из окружения больше не действует, пока базу не удалят.
        return
    login = os.environ.get("AGRO_BOOTSTRAP_LOGIN", "").strip()
    password = os.environ.get("AGRO_BOOTSTRAP_PASSWORD", "")
    if not login or not password:
        return
    create_user(conn, login, password, "access_admin")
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


def authenticate(conn: sqlite3.Connection, login: str, password: str) -> User | None:
    row = conn.execute("SELECT * FROM app_user WHERE login=?", (login.strip(),)).fetchone()
    if row is None or row["disabled_at"]:
        write_event(conn, login.strip(), "login_failed", result="отказ")
        conn.commit()
        return None
    try:
        _HASHER.verify(row["password_hash"], password)
    except VerifyMismatchError:
        write_event(conn, login.strip(), "login_failed", result="отказ")
        conn.commit()
        return None
    return User(login=row["login"], role=row["role"])


def list_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT login, role, disabled_at FROM app_user ORDER BY login"))
