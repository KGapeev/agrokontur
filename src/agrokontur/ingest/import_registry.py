"""Разовый импорт выгрузки в SQLite. Экран этот модуль не вызывает.

Источник компаний — sqlite в data/raw, если он есть, иначе xlsx.

    PYTHONPATH=src python -m agrokontur.ingest.import_registry
"""

from __future__ import annotations

import sys

from agrokontur.seed import seed_real_registry
from agrokontur.storage.db import connect, init_db


def main() -> int:
    conn = connect()
    init_db(conn)
    version = seed_real_registry(conn)
    if version is None:
        print("Импорт не опубликовал новую версию: файлов нет, выгрузка пустая или штамп не изменился.")
        return 0
    print(f"Опубликована версия {version}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
