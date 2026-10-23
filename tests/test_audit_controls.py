"""Критичные проверки аудита: пароль, блокировка, формула, размер файла. База стенда не используется."""

from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from agrokontur.auth.service import authenticate, bootstrap, clear_lock, create_user
from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.models import Filters, Org, Selection
from agrokontur.domain.populations import populations
from agrokontur.export.book import NOTE, build_workbook, quote_formula
from agrokontur.ingest.reader import LoadOptions, read_table, save_upload
from agrokontur.seed import ensure_demo_users
from agrokontur.storage.db import connect, init_db

ROOT = Path(__file__).resolve().parents[1]


def _db(tmp_path):
    conn = connect(tmp_path / "audit.sqlite")
    init_db(conn)
    return conn


def test_unset_password_is_random_once_and_does_not_overwrite(tmp_path, monkeypatch, capsys):
    for key in (
        "AGRO_BOOTSTRAP_LOGIN",
        "AGRO_BOOTSTRAP_PASSWORD",
        "AGRO_DEMO_ANALYST_LOGIN",
        "AGRO_DEMO_ANALYST_PASSWORD",
        "AGRO_DEMO_STEWARD_LOGIN",
        "AGRO_DEMO_STEWARD_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AGRO_BOOTSTRAP_PASSWORD", "замените")
    conn = _db(tmp_path)
    bootstrap(conn)
    ensure_demo_users(conn)
    printed = capsys.readouterr().out
    assert printed.count("один раз") == 3
    logins = {row["login"] for row in conn.execute("SELECT login FROM app_user")}
    assert logins == {"admin", "analyst", "steward"}
    hashes = {
        row["login"]: row["password_hash"]
        for row in conn.execute("SELECT login, password_hash FROM app_user")
    }
    bootstrap(conn)
    ensure_demo_users(conn)
    assert capsys.readouterr().out == ""
    again = {
        row["login"]: row["password_hash"]
        for row in conn.execute("SELECT login, password_hash FROM app_user")
    }
    assert again == hashes
    admin_password = printed.split("admin создана, пароль (один раз): ", 1)[1].splitlines()[0]
    assert authenticate(conn, "admin", admin_password) is not None
    assert authenticate(conn, "admin", "замените") is None


def test_five_failures_lock_the_login_for_the_right_password(tmp_path):
    conn = _db(tmp_path)
    create_user(conn, "qa_tmp", "secret-qa", "analyst")
    conn.commit()
    for _ in range(4):
        assert authenticate(conn, "qa_tmp", "wrong") is None
    assert authenticate(conn, "qa_tmp", "secret-qa") is not None
    for _ in range(5):
        assert authenticate(conn, "qa_tmp", "wrong") is None
    assert authenticate(conn, "qa_tmp", "secret-qa") is None
    conn.execute(
        "UPDATE auth_guard SET locked_until=? WHERE login=?",
        ("2000-01-01T00:00:00+00:00", "qa_tmp"),
    )
    conn.commit()
    assert authenticate(conn, "qa_tmp", "secret-qa") is not None


def test_expired_lock_starts_a_new_window(tmp_path):
    conn = _db(tmp_path)
    create_user(conn, "qa_tmp", "secret-qa", "analyst")
    conn.commit()
    for _ in range(5):
        assert authenticate(conn, "qa_tmp", "wrong") is None
    assert authenticate(conn, "qa_tmp", "secret-qa") is None
    conn.execute(
        "UPDATE auth_guard SET locked_until=? WHERE login=?",
        ("2000-01-01T00:00:00+00:00", "qa_tmp"),
    )
    conn.commit()
    assert authenticate(conn, "qa_tmp", "wrong") is None
    guard = conn.execute("SELECT failures, locked_until FROM auth_guard WHERE login=?", ("qa_tmp",)).fetchone()
    assert int(guard["failures"]) == 1
    assert guard["locked_until"] is None
    assert authenticate(conn, "qa_tmp", "secret-qa") is not None
    clear_lock(conn, "qa_tmp", actor="admin")
    conn.commit()
    assert conn.execute("SELECT 1 FROM auth_guard WHERE login='qa_tmp'").fetchone() is None
    assert conn.execute("SELECT 1 FROM journal WHERE event_type='login_unlocked'").fetchone() is not None
    assert conn.execute("SELECT 1 FROM journal WHERE event_type='login_locked'").fetchone() is not None


def test_formula_prefix_is_text_and_totals_keys_stay():
    orgs = example_orgs()
    named = [
        Org(**{**org.__dict__, "name": "=1+1"}) if org.row_id == "co-alpha" else org
        for org in orgs
    ]
    cells = example_financials()
    pops = populations(named, Selection(subject_codes={"example-krai"}), Filters(), cells)
    payload = build_workbook(
        pops,
        cells,
        None,
        version_id=7,
        territory="Примерский край",
        login="analyst",
        show_revenue=True,
        show_profit=True,
    )
    book = load_workbook(BytesIO(payload))
    assert book["Компании"]["A2"].value == NOTE
    names = [row[0].value for row in book["Компании"].iter_rows(min_row=3, max_col=1)]
    assert "'=1+1" in names
    assert quote_formula("") == ""
    assert quote_formula("=1+1") == "'=1+1"
    assert quote_formula(None) is None
    from openpyxl import Workbook

    grid = Workbook().active
    from agrokontur.export.book import _append

    _append(grid, ["", "=1+1", None])
    assert grid["A1"].value in (None, "")
    assert grid["B1"].value == "'=1+1"
    assert grid["C1"].value is None
    totals = [row[0].value for row in book["Итоги"].iter_rows(max_col=1)]
    assert totals[:4] == ["Версия", "Территория", "Дата формирования", "Учётная запись"]
    assert "Сумма выручки, руб." in totals


def test_upload_uses_uuid_and_rejects_bad_csv_and_too_many_rows(tmp_path, monkeypatch):
    saved = save_upload(tmp_path, ".csv", b"name,address,subject\na,b,c\n")
    assert saved.name != "name.csv"
    assert saved.suffix == ".csv"
    assert saved.read_bytes().startswith(b"name")
    broken = tmp_path / "broken.csv"
    broken.write_bytes("имя,адрес,субъект\n".encode("cp1251"))
    result = read_table(broken, LoadOptions(columns={"name": "имя", "address": "адрес", "subject": "субъект"}))
    assert result.ok is False
    uneven = tmp_path / "uneven.csv"
    uneven.write_text("name,address,subject\na,b,c\nonly\n", encoding="utf-8")
    parsed = read_table(uneven, LoadOptions(columns={"name": "name", "address": "address", "subject": "subject"}))
    assert parsed.ok is False
    monkeypatch.setattr("agrokontur.ingest.reader.MAX_ROWS", 1)
    wide = tmp_path / "wide.csv"
    wide.write_text("name,address,subject\na,b,c\nd,e,f\n", encoding="utf-8")
    too_many = read_table(wide, LoadOptions(columns={"name": "name", "address": "address", "subject": "subject"}, constant_type="company"))
    assert too_many.ok is False
    assert "больше 1 строк" in too_many.reason


def test_compose_and_readme_do_not_publish_passwords():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    script = (ROOT / "tools" / "geocode_spark.py").read_text(encoding="utf-8")
    assert "Kontur-admin" not in compose
    assert "Analitik-210" not in compose
    assert "Rasporyaditel-55" not in compose
    assert "127.0.0.1:8741:8741" in compose
    assert "read_only: true" in compose
    assert "cap_drop:" in compose
    assert "Kontur-admin" not in readme
    assert ".env.example" in readme
    assert "down -v" in readme
    assert "D:\\" not in script
    assert "spark_geocode_output.xlsx" in script
    assert "не перезаписывается" in script
