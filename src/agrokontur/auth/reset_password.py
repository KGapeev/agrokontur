"""Смена пароля существующей учётки без удаления базы.

Пароль читается из переменной AGRO_NEW_PASSWORD, не из аргументов.
Запуск: AGRO_NEW_PASSWORD=… python -m agrokontur.auth.reset_password <login>
"""

from __future__ import annotations

import os
import sys

from agrokontur.auth.service import set_password
from agrokontur.storage.db import connect, init_db


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or not args[0].strip():
        print("Нужна учётная запись: python -m agrokontur.auth.reset_password <login>", file=sys.stderr)
        return 2
    password = os.environ.get("AGRO_NEW_PASSWORD", "")
    if not password.strip():
        print("Задайте новый пароль в переменной AGRO_NEW_PASSWORD", file=sys.stderr)
        return 2
    login = args[0].strip()
    conn = connect()
    init_db(conn)
    try:
        set_password(conn, login, password, actor=login)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    conn.commit()
    print(f"Пароль учётки {login} обновлён, блокировка входа снята.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
