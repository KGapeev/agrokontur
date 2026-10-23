"""Учебный эталон и реестр из файлов с координатами. Повторный запуск ту же выгрузку не публикует ещё раз."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from datetime import datetime, timezone

from agrokontur.domain.fixture import SUBJECT, example_financials, example_orgs
from agrokontur.geo.contours import catalog
from agrokontur.ingest.publish import classify, create_draft, publish, set_decision
from agrokontur.ingest.registry_files import load_registry, registry_paths
from agrokontur.storage.db import current_version, save_rows

# Точки внутри учебного полигона Примерска, не центр чужого города.
_POINTS = {
    "edu-college": (40.35, -9.70),
    "edu-technikum": (40.45, -9.55),
    "co-alpha": (40.30, -9.65),
    "co-warehouse": (40.50, -9.50),
    "co-beta": (40.38, -9.62),
    "co-gamma": (40.42, -9.58),
    "co-delta": (40.33, -9.72),
    "co-epsilon": (40.48, -9.68),
}


def seed_fixture(conn: sqlite3.Connection) -> int | None:
    if current_version(conn) is not None:
        return None
    book = catalog()
    subject = book.by_code(SUBJECT)
    city = book.by_code("example-city")
    if subject is None or subject.geom is None or city is None:
        raise RuntimeError("в справочнике нет Примерского края")
    orgs = example_orgs()
    for org in orgs:
        point = _POINTS.get(org.row_id)
        if point and org.status == "on_map":
            org.lat, org.lon = point
            org.precision = "building"
            org.coord_source = "manual"
        org.status = classify(org, subject.geom, city.geom if org.settlement_code == "example-city" else None)
    version_id = create_draft(
        conn,
        "Учебный эталон «Примерский край», приложение В постановки АК-БП-001. Числа в рублях.",
        1,
        True,
        True,
        False,
    )
    save_rows(conn, version_id, orgs, example_financials())
    conn.commit()
    for org in orgs:
        set_decision(conn, version_id, org.row_id, "ready" if org.status == "on_map" else "leave", login="seed")
    publish(conn, version_id, "seed")
    return version_id


# Меняется вместе с правилом состава. Старый том с прежним штампом публикует новую версию.
REGISTRY_LOGIC = "sample-is-composition-2"


def _stamp(paths: tuple) -> str:
    digest = hashlib.sha256()
    digest.update(b"logic:")
    digest.update(REGISTRY_LOGIC.encode())
    digest.update(b"\0")
    for path in paths:
        digest.update(path.name.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def seed_real_registry(conn: sqlite3.Connection) -> int | None:
    """Публикует вузы, СУЗы и компании, если файлы с координатами лежат в data/raw."""

    from agrokontur.domain.status import company_map_gap
    from agrokontur.ingest.spark import require_sample

    paths = registry_paths()
    if paths is None:
        return None
    sample = require_sample(paths[1])
    stamp = _stamp(tuple(paths) + (sample,))
    saved = conn.execute("SELECT value FROM setting WHERE key='real_registry'").fetchone()
    if saved is not None and saved["value"] == stamp:
        return None
    loaded = load_registry(paths[0], paths[1], catalog())
    counts = loaded.counts()
    sample_name = sample.name
    protocol = next((item for item in loaded.notes if item.startswith("Выборка:")), "")
    gap = company_map_gap(loaded.orgs)
    note = (
        "Реестр аграрных вузов, СУЗов и компаний АПК. "
        f"Состав компаний задаёт только выборка {sample_name}. "
        "Прежний файл spark_kompanii_koordinaty.xlsx обогащает ИНН, координаты и показатели 2021–2025 по ОГРН "
        "и сам компании в реестр не добавляет. "
        f"{protocol} "
        "Координаты из прежнего файла: широта и долгота в одной ячейке, точность «здание». "
        "Столбцы с фамилиями в версию не входили. "
        "Суммы СПАРК переведены из млн рублей в рубли. Уставный капитал уже был в рублях. "
        "ИНН из кода налогоплательщика склеивает площадки одной организации. "
        "Строка без ИНН входит в показанную сумму отдельной величиной и с другими не склеивается. "
        "В число организаций N она не входит. "
        f"На карте: СУЗ {counts['suz']}, вузы {counts['vuz']}, компании {counts['company']}. "
        f"{gap} "
        f"Без номера дома {counts['no_house_number']}, конфликт контура {counts['contour_conflict']}, "
        f"без здания {counts['no_building']}, субъект не сопоставлен {counts['unmatched']}."
    )
    version_id = create_draft(conn, note, 1, True, True, True)
    save_rows(conn, version_id, loaded.orgs, loaded.financials, loaded.metrics, loaded.attrs)
    conn.commit()
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        """
        INSERT INTO queue_decision (version_id, row_id, decision, reason, login, decided_at)
        VALUES (?,?,?,?,?,?)
        """,
        [
            (version_id, org.row_id, "ready" if org.status == "on_map" else "leave", "", "seed", now)
            for org in loaded.orgs
        ],
    )
    conn.commit()
    publish(conn, version_id, "seed")
    conn.execute(
        """
        INSERT INTO setting (key, value) VALUES ('real_registry', ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """,
        (stamp,),
    )
    conn.commit()
    return version_id


def ensure_demo_users(conn: sqlite3.Connection) -> None:
    """Аналитик и распорядитель создаются один раз и больше не перезаписываются."""

    from agrokontur.auth.service import _account_password, _ensure_account

    pairs = (
        ("AGRO_DEMO_ANALYST_LOGIN", "AGRO_DEMO_ANALYST_PASSWORD", "analyst", "analyst"),
        ("AGRO_DEMO_STEWARD_LOGIN", "AGRO_DEMO_STEWARD_PASSWORD", "steward", "steward"),
    )
    for login_key, password_key, default_login, role in pairs:
        login = os.environ.get(login_key, "").strip() or default_login
        password, generated = _account_password(password_key)
        _ensure_account(conn, login, password, role, generated)
    conn.commit()
