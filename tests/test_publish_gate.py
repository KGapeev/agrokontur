"""ПР-26, ПМ-15, ПМ-17."""

from pathlib import Path

import pandas as pd
import pytest

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.ingest.publish import (
    PublishError,
    create_draft,
    publish,
    publish_without_new_geocoding,
    rollback,
)
from agrokontur.ingest.reader import LoadOptions, read_table
from agrokontur.storage.db import connect, init_db, load_orgs, save_rows


def _draft(tmp_path: Path, orgs, financials=None, note="черновик"):
    conn = connect(tmp_path / "gate.sqlite")
    init_db(conn)
    version_id = create_draft(conn, note, 1, True, True, False)
    save_rows(conn, version_id, orgs, financials or [])
    conn.commit()
    return conn, version_id


def test_publish_blocked_until_every_row_has_an_outcome(tmp_path: Path):
    conn, version_id = _draft(tmp_path, example_orgs()[:1])
    with pytest.raises(PublishError) as caught:
        publish(conn, version_id, "steward")
    assert caught.value.pending


def test_without_geocoding_lists_names_and_does_not_invent_a_city_center(tmp_path: Path):
    orgs = example_orgs()[:3]
    for org in orgs:
        org.lat = None
        org.lon = None
        org.precision = ""
        org.status = "no_building"
    conn, version_id = _draft(tmp_path, orgs)
    named = publish_without_new_geocoding(conn, version_id, "steward")
    assert named == [org.name for org in orgs]
    stored, _cells = load_orgs(conn, version_id)
    assert all(org.lat is None and org.lon is None for org in stored)
    current = conn.execute("SELECT id FROM version WHERE is_current=1").fetchone()
    assert current["id"] == version_id


def test_failed_switch_keeps_the_previous_current_version(tmp_path: Path):
    conn, first_id = _draft(tmp_path, example_orgs()[:1], note="первая")
    publish_without_new_geocoding(conn, first_id, "steward")
    third = example_orgs()[2]
    third_id = create_draft(conn, "третья", 1, False, False, False)
    save_rows(conn, third_id, [third], [])
    conn.commit()
    from agrokontur.ingest.publish import set_decision

    set_decision(conn, third_id, third.row_id, "leave", login="steward")

    def boom():
        raise RuntimeError("сбой посередине")

    with pytest.raises(RuntimeError):
        publish(conn, third_id, "steward", before_switch=boom)
    current = conn.execute("SELECT id FROM version WHERE is_current=1").fetchone()
    assert current["id"] == first_id
    stored = conn.execute("SELECT state, is_current FROM version WHERE id=?", (third_id,)).fetchone()
    assert stored["is_current"] == 0
    assert stored["state"] == "draft"


def test_rollback_restores_previous_without_deleting(tmp_path: Path):
    conn, first_id = _draft(tmp_path, example_orgs()[:1])
    publish_without_new_geocoding(conn, first_id, "steward")
    second_id = create_draft(conn, "вторая", 1, True, True, False)
    save_rows(conn, second_id, example_orgs()[1:2], [])
    conn.commit()
    publish_without_new_geocoding(conn, second_id, "steward")
    rollback(conn, first_id, "product")
    current = conn.execute("SELECT id FROM version WHERE is_current=1").fetchone()
    assert current["id"] == first_id
    kept = conn.execute("SELECT state FROM version WHERE id=?", (second_id,)).fetchone()
    assert kept["state"] == "retired"
    assert conn.execute("SELECT COUNT(*) AS n FROM version").fetchone()["n"] == 2


def test_forbidden_person_column_rejects_the_file(tmp_path: Path):
    path = tmp_path / "bad.xlsx"
    pd.DataFrame(
        [{"Наименование": "А", "Адрес": "ул. Полевая, д. 1", "Субъект": "Край", "Директор, личный телефон": "скрыто"}]
    ).to_excel(path, index=False)
    result = read_table(
        path,
        LoadOptions(columns={"name": "Наименование", "address": "Адрес", "subject": "Субъект"}, constant_type="company"),
    )
    assert result.ok is False
    assert result.orgs == []
    assert "личного лица" in result.reason or "физического лица" in result.reason
