"""Пункт 5: журнал дописывается и не хранит суммы. Учётки стенда не используются."""

import sqlite3
from pathlib import Path

import pytest

from agrokontur.auth.service import authenticate, create_user, disable_user
from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.ingest.publish import create_draft, publish, rollback, set_decision
from agrokontur.journal.log import upload_rejection_result, write_event
from agrokontur.storage.db import connect, init_db, save_rows
from agrokontur.ui.view import moscow_clock, moscow_date


def _db(tmp_path):
    conn = connect(tmp_path / "journal.sqlite")
    init_db(conn)
    return conn


def test_write_event_row_shape(tmp_path):
    conn = _db(tmp_path)
    write_event(conn, "qa_tmp", "publish", 1, "r1", "ok")
    conn.commit()
    row = conn.execute("SELECT * FROM journal").fetchone()
    assert row["login"] == "qa_tmp"
    assert row["event_type"] == "publish"
    assert row["version_id"] == 1
    assert row["row_id"] == "r1"
    assert row["result"] == "ok"
    assert row["at_utc"].endswith("+00:00") or row["at_utc"].endswith("Z") or "+" in row["at_utc"]


def test_login_failed_for_wrong_password_unknown_and_disabled(tmp_path):
    conn = _db(tmp_path)
    create_user(conn, "qa_tmp", "secret-qa", "analyst")
    create_user(conn, "qa_off", "secret-qa", "analyst")
    conn.commit()
    disable_user(conn, "qa_off")
    conn.commit()
    assert authenticate(conn, "qa_tmp", "wrong") is None
    assert authenticate(conn, "qa_missing", "secret-qa") is None
    assert authenticate(conn, "qa_off", "secret-qa") is None
    user = authenticate(conn, "qa_tmp", "secret-qa")
    assert user is not None and user.login == "qa_tmp"
    rows = conn.execute(
        "SELECT login, event_type, result FROM journal WHERE event_type LIKE 'login_%' ORDER BY id"
    ).fetchall()
    assert [row["login"] for row in rows] == ["qa_tmp", "qa_missing", "qa_off", "qa_tmp"]
    assert [row["event_type"] for row in rows] == ["login_failed", "login_failed", "login_failed", "login_ok"]
    assert [row["result"] for row in rows] == ["отказ", "отказ", "отказ", "вход"]
    assert all("secret" not in (row["result"] or "") for row in rows)
    assert conn.execute("SELECT 1 FROM auth_guard WHERE login='qa_missing'").fetchone() is None
    assert authenticate(conn, "a" * 100_000, "secret-qa") is None
    assert conn.execute("SELECT login FROM journal WHERE length(login) > 64").fetchall() == []
    assert conn.execute("SELECT 1 FROM auth_guard WHERE length(login) > 64").fetchone() is None


def test_publish_and_rollback_write_events(tmp_path):
    conn = _db(tmp_path)
    first = create_draft(conn, "первая", 1, True, False, False)
    save_rows(conn, first, example_orgs()[:1], [])
    conn.commit()
    set_decision(conn, first, example_orgs()[0].row_id, "leave", login="qa_tmp")
    publish(conn, first, "qa_tmp")
    second = create_draft(conn, "вторая", 1, True, False, False)
    save_rows(conn, second, example_orgs()[1:2], [])
    conn.commit()
    set_decision(conn, second, example_orgs()[1].row_id, "leave", login="qa_tmp")
    publish(conn, second, "qa_tmp")
    rollback(conn, first, "qa_tmp")
    kinds = [row["event_type"] for row in conn.execute("SELECT event_type FROM journal ORDER BY id")]
    assert "publish" in kinds
    assert "rollback" in kinds
    rollback_row = conn.execute("SELECT * FROM journal WHERE event_type='rollback'").fetchone()
    assert rollback_row["login"] == "qa_tmp"
    assert rollback_row["version_id"] == first


def test_exclude_decision_writes_event_with_row(tmp_path):
    conn = _db(tmp_path)
    version = create_draft(conn, "черновик", 1, True, False, False)
    org = example_orgs()[0]
    save_rows(conn, version, [org], [])
    conn.commit()
    set_decision(conn, version, org.row_id, "exclude", reason="не та организация", login="qa_tmp")
    row = conn.execute("SELECT * FROM journal WHERE event_type='exclude'").fetchone()
    assert row["row_id"] == org.row_id
    assert row["login"] == "qa_tmp"
    assert row["version_id"] == version


def test_failed_publish_writes_no_publish_event(tmp_path):
    conn = _db(tmp_path)
    version = create_draft(conn, "черновик", 1, True, False, False)
    org = example_orgs()[0]
    save_rows(conn, version, [org], [])
    conn.commit()
    set_decision(conn, version, org.row_id, "leave", login="qa_tmp")

    def boom():
        raise RuntimeError("сбой посередине")

    with pytest.raises(RuntimeError):
        publish(conn, version, "qa_tmp", before_switch=boom)
    rows = conn.execute("SELECT * FROM journal WHERE event_type='publish'").fetchall()
    assert rows == []


def test_journal_has_no_money_or_file_text(tmp_path):
    conn = _db(tmp_path)
    version = create_draft(conn, "эталон", 1, True, True, False)
    save_rows(conn, version, example_orgs(), example_financials())
    conn.commit()
    for org in example_orgs():
        set_decision(conn, version, org.row_id, "ready" if org.status == "on_map" else "leave", login="qa_tmp")
    publish(conn, version, "qa_tmp")
    text = "\n".join(
        " ".join(str(value or "") for value in row)
        for row in conn.execute("SELECT login, event_type, result, row_id FROM journal")
    )
    assert "100000000" not in text
    assert "210,0" not in text
    assert "Тестов Тест Тестович" not in text


def test_journal_is_append_only():
    root = Path(__file__).resolve().parents[1] / "src" / "agrokontur"
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8").lower()
        assert "update journal" not in text
        assert "delete from journal" not in text


def test_journal_time_shown_in_moscow():
    assert moscow_date("2026-10-23T21:30:00+00:00") == "24.10.2026"
    assert moscow_clock("2026-10-23T21:30:00+00:00") == "24.10.2026 00:30"


def test_journal_rows_cannot_be_rewritten(tmp_path):
    conn = _db(tmp_path)
    write_event(conn, "qa_tmp", "login_ok", result="вход")
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE journal SET result=?", ("другое",))
    conn.rollback()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM journal")
    conn.rollback()
    kept = conn.execute("SELECT result FROM journal").fetchone()
    assert kept["result"] == "вход"


def test_journal_screen_shows_moscow_time_and_logs_rejection():
    screen = (Path(__file__).resolve().parents[1] / "src" / "agrokontur" / "ui" / "screen.py").read_text(encoding="utf-8")
    assert "Время МСК" in screen
    assert "moscow_clock" in screen
    assert "upload_rejected" in screen
    assert "Время UTC" not in screen


def test_leadership_rejection_is_a_fixed_journal_result():
    reason = "файл отклонён: столбец с данными физического лица: Руководство, личный телефон"
    result = upload_rejection_result(reason)
    assert result == "столбец руководства"
    assert "Руководство" not in result
    assert "телефон" not in result
    assert upload_rejection_result("не сопоставлены обязательные столбцы") == ""
