"""Экраны ролей. Аналитик публикует файл не может: загрузка только у распорядителя."""

from __future__ import annotations

import base64
import html
import sqlite3
import uuid
from functools import lru_cache
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from agrokontur.auth.service import (
    ROLES,
    authenticate,
    clear_lock,
    create_user,
    disable_user,
    list_locks,
    list_users,
    set_password,
)
from agrokontur.config import basemap_mode, data_dir, db_path, tile_port
from agrokontur.domain.forecast import forecast_annual
from agrokontur.domain.analysis import (
    describe_filters,
    filters_are_plain,
    format_density,
    format_km2,
    format_people,
    selected_indicators,
    territory_facts,
)
from agrokontur.domain.metrics import top_companies
from agrokontur.domain.populations import populations, subject_heading
from agrokontur.domain.status import marker_label
from agrokontur.domain.territory import coordinate_ok
from agrokontur.export.book import build_workbook, moscow_stamp, quote_formula
from agrokontur.export.pdf import build_pdf, decode_map_image, pdf_file_name
from agrokontur.export.report import (
    SliceScope,
    assemble_report,
    offered_pdf_is_stale,
    parse_camera,
    pdf_control,
    report_signature,
)
from agrokontur.geo.contours import UNAPPROVED, catalog
from agrokontur.domain.schools import card_lines
from agrokontur.geo.municipal import map_areas, match_population
from agrokontur.geo.population_filter import (
    BANDS,
    EDGE_LABELS,
    PopulationCut,
    apply_population_filter,
    areas_in_scope,
    bands_covering,
    edge_pair,
    filter_active,
    show_population_fill,
    span_of,
    subjects_without_mo,
    values_of,
)
from agrokontur.geo.population_scale import POPULATION_SCALE, population_style
from agrokontur.ingest.population import load_population
from agrokontur.ingest.schools import load_school_bundle, school_count, school_import_warning
from agrokontur.ingest.place import attach_contours, refresh_status
from agrokontur.ingest.publish import (
    PublishError,
    create_draft,
    delete_draft,
    publish,
    publish_known_points,
    rollback,
    set_decision,
)
from agrokontur.ingest.reader import LoadOptions, read_frame, read_table, save_upload
from agrokontur.journal.log import list_events, upload_rejection_result, write_event
from agrokontur.storage.db import current_version, load_orgs, save_rows, version_stamp
from agrokontur.ui.cache import cached_attr_index, cached_company_columns
from agrokontur.domain.indicators import series
from agrokontur.ui.charts import chart_years, forecast_figure, render_yearly_charts
from agrokontur.ui.map_component import agrokontur_map
from agrokontur.ui.state import DEFAULTS, apply_marker
from agrokontur.ui.view import (
    attrs_for_rows,
    build_org_card,
    build_slice,
    company_chart_bars,
    filters_from,
    focus_population,
    territory_table_rows,
    money_bound,
    moscow_clock,
    moscow_date,
    org_table_records,
    parse_bound,
    resolve_territory,
    slice_company_records,
    unit_label,
)

ROLE_LABEL = {
    "analyst": "аналитик",
    "methodologist": "методолог",
    "steward": "распорядитель",
    "product_owner": "владелец продукта",
    "access_admin": "администратор доступа",
}
TYPE_LABEL = {"suz": "СУЗ", "vuz": "вуз", "company": "компания", "school": "школа"}
VERSION_ROLES = {"methodologist", "steward", "product_owner"}
FIELDS = (
    ("name", "Наименование", True),
    ("address", "Адрес", True),
    ("subject", "Субъект", True),
    ("type", "Тип", False),
    ("inn", "ИНН", False),
    ("settlement", "Населённый пункт", False),
    ("lat", "Широта", False),
    ("lon", "Долгота", False),
    ("revenue", "Выручка", False),
    ("profit", "Чистая прибыль", False),
    ("headcount", "Численность", False),
    ("year", "Год", False),
    ("short_name", "Краткое наименование", False),
    ("kind", "Вид", False),
    ("founder", "Учредитель", False),
    ("ownership", "Форма собственности", False),
    ("org_status", "Статус организации", False),
    ("website", "Сайт", False),
    ("phone", "Телефон", False),
    ("segment", "Сегмент", False),
    ("okved", "ОКВЭД", False),
    ("ogrn", "ОГРН", False),
)


@lru_cache(maxsize=1)
def _icons() -> dict[str, str]:
    root = Path(__file__).resolve().parent / "assets" / "markers"
    icons = {}
    for name in ("suz", "vuz", "company", "school"):
        raw = (root / f"{name}.png").read_bytes()
        icons[name] = "data:image/png;base64," + base64.b64encode(raw).decode()
    return icons


@lru_cache(maxsize=1)
def _logo() -> str:
    raw = (Path(__file__).resolve().parent / "assets" / "logo-sk.png").read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def _ensure_defaults() -> None:
    if "layer_epoch" not in st.session_state:
        st.session_state.layer_epoch = 0
    if "pop_epoch" not in st.session_state:
        st.session_state.pop_epoch = 0
    if "slider_epoch" not in st.session_state:
        st.session_state.slider_epoch = 0
    for key, value in DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = list(value) if isinstance(value, list) else value


def _pop_epoch() -> int:
    return int(st.session_state.get("pop_epoch") or 0)


def _slider_epoch() -> int:
    return int(st.session_state.get("slider_epoch") or 0)


def _pop_slider_key() -> str:
    return f"pop_range-{_pop_epoch()}-{_slider_epoch()}"


def _pop_bands_key() -> str:
    return f"pop_bands-{_pop_epoch()}"


def _consume_reset() -> None:
    if not st.session_state.pop("_reset", False):
        return
    for key, value in DEFAULTS.items():
        st.session_state[key] = list(value) if isinstance(value, list) else value
    # Ключи виджетов не задаём заранее: иначе Streamlit предупреждает о двойном значении.
    # Фильтр читает pop_bounds. Браузер держит ползунок, пока key тот же, поэтому новая
    # эпоха рисует новый ползунок и новый список классов на «0 — и выше».
    epoch = _pop_epoch()
    for name in (
        f"pop_range-{epoch}-{_slider_epoch()}",
        f"pop_bands-{epoch}",
        "pop_range",
        "pop_bands",
        "pop_bounds",
    ):
        st.session_state.pop(name, None)
    st.session_state.pop_epoch = epoch + 1
    st.session_state.slider_epoch = 0
    # Новый ключ слоя, чтобы браузер не вернул прежнее «выключено».
    st.session_state.layer_epoch += 1
    st.session_state.selected = ""


def _layer_key(name: str) -> str:
    return f"{name}-{st.session_state.layer_epoch}"


def _checkbox(label: str, name: str, default: bool) -> None:
    key = _layer_key(name)
    if key not in st.session_state:
        st.checkbox(label, value=default, key=key)
    else:
        st.checkbox(label, key=key)


def _status_text(org) -> str:
    if org.status == "on_map":
        return "На карте"
    if org.type == "school" and org.precision == "вне границ РФ":
        return "вне границ РФ"
    return f"метки нет: {marker_label(org)}"


def _clamp(key: str, options: list[str]) -> None:
    current = st.session_state.get(key) or []
    st.session_state[key] = [item for item in current if item in options]


def _picked(event) -> list[int]:
    selection = getattr(event, "selection", None)
    if selection is None and isinstance(event, dict):
        selection = event.get("selection")
    if selection is None:
        return []
    rows = getattr(selection, "rows", None)
    if rows is None and isinstance(selection, dict):
        rows = selection.get("rows")
    return list(rows or [])


def _card(title: str, value: str, sub: str, kind: str, *, money: bool = False) -> str:
    extra = f" ak-card--money ak-{kind}" if money else ""
    return (
        f'<div class="ak-card{extra}">'
        f'<div class="ak-kicker">{html.escape(title)}</div>'
        f'<div class="ak-value">{value}</div>'
        f'<div class="ak-sub">{sub}</div>'
        f'<div class="ak-track"><i class="ak-{kind}"></i></div></div>'
    )


def _empty(title: str, text: str) -> None:
    st.markdown(
        f'<div class="ak-empty"><h3>{html.escape(title)}</h3><p>{html.escape(text)}</p></div>',
        unsafe_allow_html=True,
    )


def _money_card(title: str, result, message: str, sites: int, kind: str, *, millions: bool = True) -> str:
    years = ", ".join(f"{year}: {count}" for year, count in result.years.items())
    if message == "нет компаний в расчёте":
        return _card(title, message, "показатель не заменяется нулём", kind, money=True)
    if message:
        return _card(title, html.escape(message), "сумма не заменяется нулём", kind, money=True)
    if millions:
        value = result.total_text
        unit = f"млн руб. · медиана {html.escape(result.median_text)}"
    else:
        value = "не определено" if result.total is None else f"{int(result.total)}"
        median = "не определено" if result.median is None else f"{int(result.median)}"
        unit = f"человек · медиана {html.escape(median)}"
    sub = f"{unit}<br>{html.escape(result.caption)}"
    if years:
        sub += f"<br>{html.escape(years)}"
    sub += f"<br>площадок в реестре: {sites}"
    return _card(title, html.escape(value), sub, kind, money=True)


def render(conn: sqlite3.Connection) -> None:
    _ensure_defaults()
    _consume_reset()
    if "version_id" not in st.session_state:
        current = current_version(conn)
        st.session_state.version_id = int(current["id"]) if current else None
    user = st.session_state.get("user")
    if user is None:
        _login(conn)
        return
    if user.role not in ROLES:
        st.error("Недостаточно прав")
        return
    if user.role == "access_admin":
        _admin(conn, user)
        return
    _shell(conn, user)


def _login(conn: sqlite3.Connection) -> None:
    st.markdown(
        f'<div class="ak-brand"><img src="{_logo()}" alt="Сколково">'
        '<div><div class="ak-sk">Сколково</div><div class="ak-name">АгроКонтур</div></div></div>',
        unsafe_allow_html=True,
    )
    st.caption("Вход в закрытый контур. Содержимое реестра до входа не показывается.")
    login = st.text_input("Учётная запись", key="login_name")
    password = st.text_input("Пароль", type="password", key="login_password")
    if st.button("Войти", type="primary", key="enter"):
        user = authenticate(conn, login, password)
        if user is None or user.role not in ROLES:
            st.session_state.auth_error = True
        else:
            st.session_state.user = user
            st.session_state.auth_error = False
            st.rerun()
    if st.session_state.get("auth_error"):
        st.error("Недостаточно прав")
    if conn.execute("SELECT COUNT(*) AS n FROM app_user").fetchone()["n"] == 0:
        st.caption("Учётных записей ещё нет. Их создают переменные AGRO_BOOTSTRAP_LOGIN и AGRO_BOOTSTRAP_PASSWORD.")


def _school_refusal(conn: sqlite3.Connection, user) -> None:
    if user.role not in {"steward", "product_owner", "access_admin"}:
        return
    note = school_import_warning(conn)
    if note:
        st.warning(note)


def _admin(conn: sqlite3.Connection, user) -> None:
    _topbar(None, user, False, conn)
    _school_refusal(conn, user)
    st.subheader("Учётные записи")
    st.caption("Администратор доступа карту и реестр не открывает.")
    rows = list_users(conn)
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Учётная запись": row["login"],
                    "Роль": ROLE_LABEL.get(row["role"], row["role"]),
                    "Отключена": "да" if row["disabled_at"] else "нет",
                }
                for row in rows
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    with st.form("new-user"):
        login = st.text_input("Новая учётная запись")
        password = st.text_input("Пароль", type="password")
        role = st.selectbox("Роль", list(ROLES), format_func=lambda item: ROLE_LABEL.get(item, item))
        if st.form_submit_button("Создать", type="primary"):
            if not login.strip() or not password:
                st.error("Нужны учётная запись и пароль")
            else:
                try:
                    create_user(conn, login, password, role)
                    conn.commit()
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("Такая учётная запись уже есть")
                except ValueError as exc:
                    st.error(str(exc))
    st.subheader("Сменить пароль")
    st.caption("Том и журнал при этом не стираются. Блокировка входа выбранной учётки снимается.")
    with st.form("change-password"):
        target_login = st.selectbox("Учётная запись", [row["login"] for row in rows] or [user.login])
        new_password = st.text_input("Новый пароль", type="password")
        if st.form_submit_button("Сменить пароль", type="primary"):
            try:
                set_password(conn, target_login, new_password, actor=user.login)
                conn.commit()
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.rerun()
    active = [row["login"] for row in rows if not row["disabled_at"] and row["login"] != user.login]
    if active:
        target = st.selectbox("Отключить", active)
        if st.button("Отключить"):
            disable_user(conn, target, actor=user.login)
            conn.commit()
            st.rerun()
    locks = list_locks(conn)
    st.subheader("Блокировки входа")
    if locks:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Учётная запись": row["login"],
                        "Неудачи в окне": row["failures"],
                        "Заперта до": row["locked_until"] or "",
                    }
                    for row in locks
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        target_lock = st.selectbox("Снять блокировку", [row["login"] for row in locks])
        if st.button("Снять блокировку"):
            clear_lock(conn, target_lock, actor=user.login)
            conn.commit()
            st.rerun()
    else:
        st.caption("Сейчас ни одна учётная запись не в окне неудач.")
    st.subheader("Журнал")
    events = list_events(conn)
    if events:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Время МСК": moscow_clock(row["at_utc"]),
                        "Учётная запись": row["login"],
                        "Событие": row["event_type"],
                        "Версия": "" if row["version_id"] is None else str(row["version_id"]),
                        "Строка": row["row_id"] or "",
                        "Результат": row["result"] or "",
                    }
                    for row in events
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("Журнал пуст.")


def _topbar(meta, user, show_reset: bool, conn) -> None:
    brand, actions = st.columns([2, 3])
    with brand:
        st.markdown(
            f'<div class="ak-brand"><img src="{_logo()}" alt="Сколково">'
            '<div><div class="ak-sk">Сколково</div><div class="ak-name">АгроКонтур</div></div></div>',
            unsafe_allow_html=True,
        )
    with actions:
        if meta is not None:
            opened = moscow_date(meta["published_at"]) or "черновик"
            st.markdown(
                f'<div class="ak-meta">версия {meta["id"]} · {opened} · {unit_label(meta["money_unit_factor"])}'
                f' · {html.escape(user.login)}, {ROLE_LABEL.get(user.role, user.role)}</div>',
                unsafe_allow_html=True,
            )
        buttons = st.columns(4)
        with buttons[0]:
            if meta is not None and st.button("Паспорт", key="passport"):
                _passport(meta, user)
        with buttons[1]:
            if show_reset and st.button("Сброс", key="reset"):
                st.session_state._reset = True
                st.rerun()
        with buttons[2]:
            if st.button("Выйти", key="logout"):
                write_event(conn, user.login, "logout", result="выход")
                conn.commit()
                st.session_state.user = None
                st.rerun()


@st.dialog("Паспорт версии")
def _passport(meta, user) -> None:
    st.write(f"Версия {meta['id']}, состояние: {meta['state']}")
    st.write(f"Дата публикации: {moscow_date(meta['published_at']) or 'ещё не опубликована'}")
    st.write(f"Единица файла: {unit_label(meta['money_unit_factor'])}")
    st.write(meta["source_note"] or "")
    st.write(f"Открыл: {user.login}, роль: {ROLE_LABEL.get(user.role, user.role)}")
    flags = []
    if meta["show_revenue"]:
        flags.append("выручка")
    if meta["show_profit"]:
        flags.append("прибыль")
    if meta["show_headcount"]:
        flags.append("численность")
    st.write("Показатели: " + (", ".join(flags) if flags else "скрыты, ноль вместо них не ставится"))
    st.write(UNAPPROVED)
    st.write("Соседство в одном контуре не означает договора.")


def _shell(conn: sqlite3.Connection, user) -> None:
    meta = None
    if st.session_state.version_id:
        meta = conn.execute("SELECT * FROM version WHERE id=?", (st.session_state.version_id,)).fetchone()
    _topbar(meta, user, True, conn)
    _version_banner(conn)
    choices = ["Карта", "Анализ"]
    if user.role in VERSION_ROLES:
        choices.append("Версия")
    page = st.radio("Раздел", choices, horizontal=True, key="section")
    if page == "Версия":
        _version_page(conn, user)
        return
    if meta is None:
        st.subheader("Версия не опубликована")
        st.write("На карте нет точек: рабочая версия ещё не опубликована.")
        return
    if page == "Анализ":
        _analysis_page(conn, user, meta)
        return
    _map_page(conn, user, meta)


def _version_banner(conn: sqlite3.Connection) -> None:
    current = current_version(conn)
    opened = st.session_state.get("version_id")
    if current is None or opened is None or int(current["id"]) == int(opened):
        return
    if int(current["id"]) > int(opened):
        st.warning("опубликована более новая версия")
    else:
        st.warning("рабочая версия сменилась, открытая сессия не переключена")
    if st.button("Открыть рабочую версию"):
        st.session_state.version_id = int(current["id"])
        st.rerun()


def _map_page(conn: sqlite3.Connection, user, meta) -> None:
    book = _book()
    if book is None:
        st.error("Справочник контуров не собран.")
        return
    orgs, financials = load_orgs(conn, int(meta["id"]))
    stamp = version_stamp(conn, int(meta["id"]))
    index = cached_attr_index(str(db_path()), int(meta["id"]), stamp)
    if any(org.subject_code == "example-krai" for org in orgs):
        st.caption("Учебный эталон: округ «Учебный округ», субъект «Примерский край».")
    district_code, subject_code, settlement_code, municipal_code = _territory_widgets(book)
    selection, geoms, fit_token, title, note = resolve_territory(
        book, district_code, subject_code, settlement_code, municipal_code
    )
    st.markdown(f"**{html.escape(title)}**")
    st.markdown(f'<div class="ak-warn">{html.escape(UNAPPROVED)}</div>', unsafe_allow_html=True)
    if note:
        st.caption(note)
    school_orgs, school_cards = load_school_bundle(conn)
    _school_refusal(conn, user)
    population_rows = load_population(conn)
    left, right = st.columns([1, 2.3], gap="medium")
    with left:
        _population_toggle(bool(population_rows))
        lo, hi = _population_range(bool(population_rows))
        with st.container(key="filters"):
            st.markdown("**Слои**")
            _checkbox("СУЗы", "type_suz", True)
            _checkbox("Вузы", "type_vuz", True)
            _checkbox("Компании", "type_company", True)
            if school_orgs:
                _checkbox("Школы", "type_school", True)
            else:
                st.checkbox(
                    "Школы",
                    value=False,
                    disabled=True,
                    help=(
                        "Реестр школ пуст. Положите xlsx, csv или sqlite в data/raw "
                        "(в имени файла — «schools» или «школ») и выполните "
                        "python -m agrokontur.ingest.schools."
                    ),
                )
            _checkbox("Скрыть чужой тип, если заполнен только свой фильтр", "hide_others", False)
            working = list(orgs)
            if school_orgs and st.session_state.get(_layer_key("type_school"), False):
                working.extend(school_orgs)
            cut = _population_cut(book, selection, working, population_rows, lo, hi)
            base = populations(working, selection, financials=financials)
            filters, filter_error = _filter_widgets(base, financials, meta)
            if filter_error:
                st.error(filter_error)
            if cut.active:
                st.caption(cut.caption)
    view = build_slice(
        working,
        financials,
        selection,
        filters,
        geoms=geoms,
        fit_token=fit_token,
        territory_name=title,
        contour_note=note,
        show_revenue=bool(meta["show_revenue"]),
        show_profit=bool(meta["show_profit"]),
        show_headcount=bool(meta["show_headcount"]),
    )
    if cut.active:
        focus_population(view, {org.row_id for org in cut.orgs}, financials)
    _attach_areas(view, book, selection, population_rows, cut)
    scope = _report_scope(selection, lo, hi, cut, population_rows, schools_present=bool(school_orgs))
    with right:
        _draw_map(view, _snapshot_token())
    sig = report_signature(view, scope, int(meta["id"]))
    if offered_pdf_is_stale(str(st.session_state.get("pdf_sig") or ""), sig):
        _clear_pdf_request()
    _org_dialog_if_selected(view, working, financials, index, school_cards)
    _metrics(view, financials, int(meta["id"]))
    _signals(view)
    _tables(view, financials, index, conn, user, meta, stamp, school_cards)
    _exports(conn, user, meta, view, financials, scope, sig, book, selection, geoms, population_rows)


def _book():
    try:
        return catalog()
    except Exception:
        return None


def _territory_widgets(book):
    district_names = ["Россия"] + [name for _code, name in sorted(book.districts.items(), key=lambda item: item[1])]
    code_by_name = {name: code for code, name in book.districts.items()}
    if st.session_state.dist not in district_names:
        st.session_state.dist = "Россия"
    st.selectbox("Округ", district_names, key="dist")
    district_code = code_by_name.get(st.session_state.dist)
    subject_code = None
    settlement_code = None
    municipal_code = None
    if not district_code:
        return None, None, None, None
    subjects = book.subjects_of(district_code)
    subject_names = ["весь округ"] + [item.name for item in subjects]
    if st.session_state.subject not in subject_names:
        st.session_state.subject = "весь округ"
    st.selectbox("Субъект", subject_names, key="subject")
    if st.session_state.subject == "весь округ":
        return district_code, None, None, None
    subject_code = next(item.code for item in subjects if item.name == st.session_state.subject)
    municipalities = book.municipalities_of(subject_code)
    municipal_names = ["весь субъект"] + [item.name for item in municipalities]
    if st.session_state.municipal not in municipal_names:
        st.session_state.municipal = "весь субъект"
    if municipalities:
        st.selectbox("Муниципальный округ", municipal_names, key="municipal")
        if st.session_state.municipal != "весь субъект":
            municipal_code = next(item.code for item in municipalities if item.name == st.session_state.municipal)
    settlements = book.settlements_of(subject_code)
    settlement_names = ["весь субъект"] + [item.name for item in settlements]
    if st.session_state.settlement not in settlement_names:
        st.session_state.settlement = "весь субъект"
    if settlements:
        st.selectbox("Населённый пункт", settlement_names, key="settlement")
        if st.session_state.settlement != "весь субъект":
            settlement_code = next(item.code for item in settlements if item.name == st.session_state.settlement)
    return district_code, subject_code, settlement_code, municipal_code


def _pair(value) -> tuple[str, str] | None:
    if isinstance(value, (tuple, list)) and len(value) == 2 and all(item in EDGE_LABELS for item in value):
        return (value[0], value[1])
    return None


def _sync_pop_from_slider() -> None:
    pair = _pair(st.session_state.get(_pop_slider_key()))
    if pair is None:
        return
    st.session_state.pop_bounds = pair
    lo, hi = values_of(pair[0], pair[1])
    st.session_state[_pop_bands_key()] = bands_covering(lo, hi)


def _sync_pop_from_bands() -> None:
    valid = {band.label for band in BANDS}
    bands_key = _pop_bands_key()
    chosen = [item for item in (st.session_state.get(bands_key) or []) if item in valid]
    if not chosen:
        st.session_state[bands_key] = [band.label for band in BANDS]
        st.session_state.pop_bounds = ("0", "и выше")
    else:
        lo, hi = span_of(chosen)
        st.session_state[bands_key] = bands_covering(lo, hi)
        st.session_state.pop_bounds = edge_pair(lo, hi)
    # Новый ключ, а не запись в старый: браузер иначе оставляет прежний бегунок.
    # value у нового ключа не задаём здесь — его подставит следующий прогон из pop_bounds.
    old_slider = _pop_slider_key()
    st.session_state.slider_epoch = _slider_epoch() + 1
    st.session_state.pop(old_slider, None)


def _population_range(has_rows: bool) -> tuple[int, int | None]:
    if not has_rows:
        st.caption("Фильтр численности выключен: нет таблицы населения.")
        return 0, None
    if _pair(st.session_state.get("pop_bounds")) is None:
        st.session_state.pop_bounds = ("0", "и выше")
    slider_key = _pop_slider_key()
    bands_key = _pop_bands_key()
    # Одно значение остаётся от прежнего одиночного ползунка — его убираем до виджета.
    if _pair(st.session_state.get(slider_key)) is None and slider_key in st.session_state:
        del st.session_state[slider_key]
    if bands_key in st.session_state:
        valid_bands = {band.label for band in BANDS}
        current = list(st.session_state.get(bands_key) or [])
        cleaned = [item for item in current if item in valid_bands]
        if cleaned != current:
            st.session_state[bands_key] = cleaned
    # value из двух подписей держит режим диапазона. Если ключ уже есть, это значение
    # самого виджета, а не запись через Session State API, поэтому предупреждения нет.
    shown = _pair(st.session_state.get(slider_key)) or _pair(st.session_state.pop_bounds)
    st.select_slider(
        "Население, от и до",
        options=list(EDGE_LABELS),
        value=shown,
        key=slider_key,
        on_change=_sync_pop_from_slider,
        help="Правая граница не входит в диапазон. Отметка «50 тыс.» значит «до 50 тыс.». Ноль жителей — класс «0 — не живут», «до 1 тыс.» начинается с 1.",
    )
    band_args = {
        "key": bands_key,
        "on_change": _sync_pop_from_bands,
        "help": "Классы и ползунок держат один непрерывный диапазон. Пустой выбор снимает фильтр. Территория без численности в фильтр не входит.",
    }
    if bands_key not in st.session_state:
        band_args["default"] = [band.label for band in BANDS]
    st.multiselect("Классы населения", [band.label for band in BANDS], **band_args)
    # Фильтр читает pop_bounds: его пишут оба колбэка, ползунок только показывает.
    pair = _pair(st.session_state.get("pop_bounds"))
    if pair is None:
        return 0, None
    return values_of(pair[0], pair[1])


def _population_cut(book, selection, orgs, population_rows, lo: int, hi: int | None) -> PopulationCut:
    active = bool(population_rows) and filter_active(lo, hi)
    if not active:
        return PopulationCut(False, list(orgs), [], 0, 0, 0, len(orgs), len(orgs), 0)
    areas = areas_in_scope(
        _areas_for(book, selection),
        [item for item in book.municipalities if item.geom is not None and not item.geom.is_empty],
        active=True,
        russia=selection.is_russia,
    )
    matched = match_population(areas, population_rows, book)
    pre = populations(orgs, selection).territorial
    return apply_population_filter(
        pre,
        areas,
        matched,
        lo,
        hi,
        subjects_without_mo(book, selection.subject_codes),
    )


def _population_toggle(has_rows: bool) -> None:
    if has_rows:
        st.toggle("Население", key="population", help=POPULATION_SCALE.toggle_help)
        return
    st.session_state.population = False
    st.toggle(
        "Население",
        key="population_off",
        value=False,
        disabled=True,
        help="Нет данных о населении. Положите в data/raw таблицу с кодом ОКТМО или названием округа и регионом и запустите импорт.",
    )


def _attach_areas(view, book, selection, population_rows, cut: PopulationCut | None = None) -> None:
    narrowed = cut is not None and cut.active
    if narrowed:
        areas = cut.areas
        enabled = show_population_fill(bool(st.session_state.get("population")), True) and bool(population_rows) and bool(areas)
        matched = match_population(areas, population_rows, book) if enabled else {}
        fills, lines, legend = map_areas(areas, matched, enabled)
        view.areas = fills
        view.area_lines = lines
        view.population_legend = legend
        view.population_style = population_style() if legend else {}
        return
    areas = _areas_for(book, selection)
    enabled = bool(st.session_state.get("population")) and bool(population_rows) and bool(areas)
    matched = match_population(areas, population_rows, book) if enabled else {}
    fills, lines, legend = map_areas(areas, matched, enabled)
    view.areas = fills
    view.area_lines = lines
    view.population_legend = legend
    view.population_style = population_style() if legend else {}
    if st.session_state.get("population") and not population_rows:
        view.note = (view.note + " " if view.note else "") + "Нет данных о населении."
    elif st.session_state.get("population") and population_rows and not areas:
        view.note = (view.note + " " if view.note else "") + "Заливка появляется, когда выбран округ, регион или муниципальный округ."


def _areas_for(book, selection):
    if selection.municipal_code:
        area = book.by_code(selection.municipal_code)
        return [area] if area is not None and area.geom is not None else []
    if selection.subject_codes is not None and len(selection.subject_codes) == 1:
        return book.municipalities_of(next(iter(selection.subject_codes)))
    if selection.subject_codes:
        areas = []
        for code in selection.subject_codes:
            areas.extend(book.municipalities_of(code))
        return areas
    return []


def _filter_widgets(base, financials, meta):
    st.text_input("Поиск", key="search", placeholder="Название, адрес или ИНН")
    education = [org for org in base.territorial if org.type in {"suz", "vuz"}]
    with st.expander("Образование"):
        for key, attr, title in (
            ("kinds", "kind", "Вид"),
            ("founders", "founder", "Учредитель"),
            ("ownerships", "ownership", "Форма собственности"),
            ("org_statuses", "org_status", "Статус организации"),
        ):
            options = sorted({getattr(org, attr) for org in education if getattr(org, attr)})
            _clamp(key, options)
            st.multiselect(title, options, key=key)
        if st.session_state.branch not in {"все", "головная", "филиал"}:
            st.session_state.branch = "все"
        st.radio("Головная или филиал", ["все", "головная", "филиал"], key="branch", horizontal=True)
    money_on = bool(meta["show_revenue"] or meta["show_profit"] or meta["show_headcount"])
    if money_on:
        years = sorted({cell.year for cell in financials if cell.year})
        choices = ["последний год"] + [str(item) for item in years]
        if st.session_state.year_choice not in choices:
            st.session_state.year_choice = "последний год"
        st.segmented_control("Год показателя", choices, key="year_choice", width="stretch")
    else:
        st.caption("Год показателя скрыт: в версии выключены выручка, прибыль и численность.")
    if money_on:
        with st.expander("Компании"):
            if meta["show_revenue"]:
                st.text_input("Выручка от, млн руб.", key="rev_min")
                st.text_input("Выручка до, млн руб.", key="rev_max")
            if meta["show_profit"]:
                st.text_input("Прибыль от, млн руб.", key="profit_min")
                st.text_input("Прибыль до, млн руб.", key="profit_max")
                st.checkbox("Только отрицательная прибыль", key="profit_negative")
                st.checkbox("Только заполненная прибыль", key="profit_filled")
            if meta["show_headcount"]:
                st.text_input("Численность от", key="head_min")
                st.text_input("Численность до", key="head_max")
    return _filters_from_session(meta, financials)


def _filters_from_session(meta, financials):
    """Те же границы, что у виджетов карты. Страница «Анализ» виджеты не рисует заново."""

    epoch = int(st.session_state.get("layer_epoch") or 0)

    def flag(name: str, default: bool) -> bool:
        return bool(st.session_state.get(f"{name}-{epoch}", default))

    values = {
        "type_suz": flag("type_suz", True),
        "type_vuz": flag("type_vuz", True),
        "type_company": flag("type_company", True),
        "type_school": flag("type_school", True),
        "search": st.session_state.get("search", ""),
        "hide_others": flag("hide_others", False),
        "kinds": st.session_state.get("kinds") or [],
        "founders": st.session_state.get("founders") or [],
        "ownerships": st.session_state.get("ownerships") or [],
        "org_statuses": st.session_state.get("org_statuses") or [],
        "branch": st.session_state.get("branch") or "все",
        "profit_only_negative": bool(st.session_state.get("profit_negative")),
        "profit_filled": bool(st.session_state.get("profit_filled")),
    }
    error = ""
    year = None
    money_on = bool(meta["show_revenue"] or meta["show_profit"] or meta["show_headcount"])
    choice = st.session_state.get("year_choice") or "последний год"
    if money_on and choice != "последний год":
        try:
            year = int(choice)
        except ValueError:
            error = "Год показателя не разобрали."
    if money_on:
        parsed = {}
        for source, target, as_millions in (
            ("rev_min", "revenue_min", True),
            ("rev_max", "revenue_max", True),
            ("profit_min", "profit_min", True),
            ("profit_max", "profit_max", True),
            ("head_min", "headcount_min", False),
            ("head_max", "headcount_max", False),
        ):
            try:
                reader = money_bound if as_millions else parse_bound
                parsed[target] = reader(st.session_state.get(source, ""))
            except Exception:
                parsed[target] = None
                error = "Границу показателя не разобрали. Пустое поле значит «без границы»."
        values.update(parsed)
    return filters_from(values, year), error


def _analysis_page(conn, user, meta) -> None:
    """Отдельный раздел: фильтры текущего среза и числа выбранной территории."""

    del user
    book = _book()
    if book is None:
        st.error("Справочник контуров не собран.")
        return
    orgs, financials = load_orgs(conn, int(meta["id"]))
    school_orgs, _school_cards = load_school_bundle(conn)
    population_rows = load_population(conn)
    district_code, subject_code, settlement_code, municipal_code = _territory_widgets(book)
    selection, geoms, fit_token, title, note = resolve_territory(
        book, district_code, subject_code, settlement_code, municipal_code
    )
    lo, hi = _population_range(bool(population_rows))
    filters, filter_error = _filters_from_session(meta, financials)
    working = list(orgs)
    if school_orgs and "school" in filters.types_on:
        working.extend(school_orgs)
    cut = _population_cut(book, selection, working, population_rows, lo, hi)
    view = build_slice(
        working,
        financials,
        selection,
        filters,
        geoms=geoms,
        fit_token=fit_token,
        territory_name=title,
        contour_note=note,
        show_revenue=bool(meta["show_revenue"]),
        show_profit=bool(meta["show_profit"]),
        show_headcount=bool(meta["show_headcount"]),
    )
    if cut.active:
        focus_population(view, {org.row_id for org in cut.orgs}, financials)
    facts = territory_facts(book, selection, geoms, population_rows)
    st.subheader("Анализ")
    st.markdown(f"**{html.escape(title)}**")
    if note:
        st.caption(note)
    st.markdown("**Фильтры среза**")
    st.caption("Это те же фильтры, что на странице «Карта». Территорию можно сменить здесь.")
    if filters_are_plain(filters):
        st.write("Дополнительных фильтров нет.")
    if filter_error:
        st.error(filter_error)
    for line in describe_filters(filters):
        st.write(line)
    header = view.header
    schools = sum(1 for org in view.pops.registry if org.type == "school")
    st.write(
        f"В срезе: СУЗ {header.suz_registry}, вузы {header.vuz_registry}, "
        f"школы {schools}, компании {header.company_registry}."
    )
    if cut.active:
        st.caption(cut.caption)
    st.markdown("**Территория**")
    density_note = facts.residents_note or "чел. на км² по контуру выбранной территории"
    cards = [
        _card("Площадь", html.escape(format_km2(facts.area_km2)), "контур выбранной территории", "ratio"),
        _card("Население", html.escape(format_people(facts.residents)), html.escape(facts.residents_note or "Росстат, муниципальные образования"), "ratio"),
        _card("Плотность населения", html.escape(format_density(facts.density)), html.escape(density_note), "ratio"),
    ]
    st.markdown('<div class="ak-grid">' + "".join(cards) + "</div>", unsafe_allow_html=True)
    st.markdown("**Показатели среза**")
    indicator_cards = [
        _card(title, html.escape(value), html.escape(note), "ratio")
        for title, value, note in selected_indicators(
            suz=header.suz_registry,
            vuz=header.vuz_registry,
            companies=header.company_registry,
            area_km2=facts.area_km2,
            residents=facts.residents,
            revenue=header.revenue.total,
            profit=header.profit.total,
            headcount=header.headcount.total,
            revenue_hidden=not header.show_revenue,
            profit_hidden=not header.show_profit,
            headcount_hidden=not header.show_headcount,
        )
    ]
    st.markdown('<div class="ak-grid">' + "".join(indicator_cards) + "</div>", unsafe_allow_html=True)
    _forecasts(view, financials, facts)


def _forecasts(view, financials, facts) -> None:
    """Три годовых ряда компаний и население. Прогноз только там, где ряд это позволяет."""

    st.markdown("**Прогноз**")
    st.caption(
        "Считается по инструкции: на каждый год вперёд метод входит, только если на том же горизонте "
        "обошёл наивный повтор последнего значения. Веса равные. Полоса — разброс этих методов, "
        "не вероятностный веер."
    )
    header = view.header
    confirmed = {org.inn for org in view.pops.registry if org.revenue_sign_confirmed and org.inn}
    rows = []
    if header.show_revenue:
        rows.append(("Выручка", "revenue", True))
    if header.show_profit:
        rows.append(("Прибыль", "profit", True))
    if header.show_headcount:
        rows.append(("Численность сотрудников", "headcount", False))
    if not rows:
        st.write("Выручка, прибыль и численность в этой версии скрыты.")
    for title, code, money in rows:
        _one_forecast(title, view.pops.registry, financials, code, confirmed, money)
    if facts.residents is None:
        population = forecast_annual([], [])
    else:
        population = forecast_annual([2024], [float(facts.residents)])
    st.markdown("**Население**")
    st.caption(_forecast_caption(population))
    if population.role != "unavailable":
        st.plotly_chart(forecast_figure(population, money=False), width="stretch", config={"displayModeBar": False})


def _one_forecast(title, orgs, financials, code, confirmed, money: bool) -> None:
    years = chart_years(orgs, financials)
    if not years:
        path = forecast_annual([], [])
    else:
        points = series(orgs, financials, code, years, confirmed or None)
        values = [None if point.total is None else float(point.total) for point in points]
        path = forecast_annual(years, values)
    st.markdown(f"**{html.escape(title)}**")
    st.caption(_forecast_caption(path))
    if path.actual and any(item is not None for item in path.actual):
        st.plotly_chart(forecast_figure(path, money=money), width="stretch", config={"displayModeBar": False})


def _forecast_caption(path) -> str:
    if path.role == "unavailable":
        return path.note
    return f"{path.method}. {path.note}"


def _draw_map(view, snapshot_token: str = "") -> None:
    mode = basemap_mode()
    if mode == "pmtiles":
        st.caption("Подложка: файл russia.pmtiles.")
    else:
        st.caption("Подложка: OpenFreeMap. Файл russia.pmtiles не найден.")
    spec = {
        "fit_token": view.fit_token,
        "data_token": view.data_token,
        "mask_token": view.mask_token,
        "center": [90, 62],
        "zoom": 2.5,
        "bounds": view.bounds,
        "basemap": mode,
        "style_url": "https://tiles.openfreemap.org/styles/positron",
        "tile_url": f"http://127.0.0.1:{tile_port()}/russia.pmtiles" if mode == "pmtiles" else "",
        "mask": view.mask,
        "outline": view.outline,
        "areas": view.areas,
        "area_lines": view.area_lines,
        "population_legend": view.population_legend,
        "population_style": view.population_style,
        "points": view.points,
        "icons": _icons(),
        "selected": st.session_state.get("selected") or "",
        "height": 640,
        "snapshot_token": snapshot_token,
    }
    event = agrokontur_map(spec, height=640, key="agromap")
    if isinstance(event, dict) and event.get("event") == "camera":
        remembered = parse_camera(event)
        if remembered is not None and remembered != st.session_state.get("map_camera"):
            st.session_state.map_camera = remembered
    if _take_snapshot(event if isinstance(event, dict) else None):
        # Второй прогон убирает жетон из карты, иначе сдвиг не доходит: spec всё ещё ждёт снимок.
        st.rerun()
    if apply_marker(st.session_state, event if isinstance(event, dict) else None):
        st.rerun()


def _dismiss_card() -> None:
    st.session_state.selected = ""
    st.session_state.table_token = ""


@st.dialog("Организация", width="large", on_dismiss=_dismiss_card)
def _org_dialog(card) -> None:
    st.markdown(f"**{html.escape(card.name)}**")
    for line in card.lines:
        st.text(f"{line.label}: {line.value}")
    if card.capital:
        st.text(f"Уставный капитал, руб.: {card.capital}")
    if card.grid is not None and card.grid.rows:
        st.markdown("**Показатели по годам**")
        st.caption("Прочерк — нет значения за этот год, не ноль.")
        frame = pd.DataFrame(
            [{"": title, **{str(year): values[index] for index, year in enumerate(card.grid.years)}} for title, values in card.grid.rows]
        )
        st.dataframe(frame, hide_index=True, width="stretch")
    st.markdown("**в том же контуре**")
    if card.neighbors:
        st.write(", ".join(card.neighbors))
    else:
        st.write("других строк среза в этом контуре нет")


@st.dialog("Школа", width="large", on_dismiss=_dismiss_card)
def _school_dialog(name: str, lines: list[tuple[str, str]]) -> None:
    st.markdown(f"**{html.escape(name)}**")
    for label, value in lines:
        st.text(f"{label}: {value}")


def _org_dialog_if_selected(view, orgs, financials, index, school_cards=None) -> None:
    selected = st.session_state.get("selected") or ""
    if not selected:
        return
    org = next((item for item in orgs if item.row_id == selected), None)
    if org is None:
        return
    if org.type == "school" and school_cards and org.row_id in school_cards:
        _school_dialog(org.name, card_lines(school_cards[org.row_id]))
        return
    neighbors = [
        item.name
        for item in view.pops.registry
        if item.subject_code == org.subject_code and item.row_id != org.row_id
    ]
    card = build_org_card(
        org,
        financials,
        attrs_for_rows(index, {org.row_id}),
        neighbors,
        registry=view.pops.registry,
        year=view.filters.year,
        show_revenue=view.header.show_revenue,
        show_profit=view.header.show_profit,
        show_headcount=view.header.show_headcount,
    )
    _org_dialog(card)


def _metrics(view, financials, version_id: int) -> None:
    header = view.header
    cards = [
        _card("СУЗы", str(header.suz_map), f"на карте · в реестре {header.suz_registry}", "suz"),
        _card("Вузы", str(header.vuz_map), f"на карте · в реестре {header.vuz_registry}", "vuz"),
        _card("Компании", str(header.company_map), f"на карте · в реестре {header.company_registry}", "company"),
    ]
    if "school" in view.filters.types_on:
        school_rows = view.registry_total or view.pops.registry
        school_registry = sum(1 for org in school_rows if org.type == "school")
        school_map = sum(1 for org in view.pops.on_map if org.type == "school")
        cards.insert(2, _card("Школы", str(school_map), f"на карте · в реестре {school_registry}", "school"))
    cards.extend([
        _card("Площадок на одну образовательную", header.ratio_text, "отношение компаний реестра к СУЗам и вузам", "ratio"),
        _card("Доля на карте", header.share_text, "строки с меткой от строк реестра", "ratio"),
    ])
    money = []
    sites = header.company_registry
    if header.show_revenue:
        money.append(_money_card("Выручка", header.revenue, header.revenue_message, sites, "rev"))
    if header.show_profit:
        money.append(_money_card("Прибыль", header.profit, header.profit_message, sites, "profit"))
    if header.show_headcount:
        money.append(_money_card("Численность", header.headcount, "", sites, "head", millions=False))
    st.markdown('<div class="ak-grid">' + "".join(cards) + "</div>", unsafe_allow_html=True)
    if money:
        st.markdown('<div class="ak-grid ak-grid--money">' + "".join(money) + "</div>", unsafe_allow_html=True)
    _company_chart(view)
    render_yearly_charts(
        view.pops.registry,
        financials,
        show_revenue=view.header.show_revenue,
        show_profit=view.header.show_profit,
        show_headcount=view.header.show_headcount,
        version_id=version_id,
    )


def _company_chart(view) -> None:
    """Один ряд столбцов из того же реестра, что и карточки. Сумма столбцов равна числу компаний реестра."""

    rows = [org for org in view.pops.registry if org.type == "company"]
    title, head = company_chart_bars(view.pops.registry, view.selection.subject_codes)
    if len(rows) < 2 or len(head) < 2:
        return
    names = [name for name, _count in reversed(head)]
    counts = [count for _name, count in reversed(head)]
    st.markdown(f"**{html.escape(title)}**")
    figure = go.Figure(
        go.Bar(
            x=counts,
            y=names,
            orientation="h",
            marker_color="#5858F8",
            text=counts,
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}: %{x} компаний<extra></extra>",
        )
    )
    figure.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Manrope, sans-serif", "color": "#4D5759", "size": 13},
        margin={"l": 8, "r": 36, "t": 4, "b": 4},
        height=max(220, 36 * len(names) + 24),
        showlegend=False,
        xaxis={"title": "компаний в реестре", "gridcolor": "#E4E4E4", "zeroline": False},
        yaxis={"showgrid": False},
    )
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})
    st.caption(
        f"Столбцы складываются в {len(rows)} — это компании реестра в текущем срезе. "
        f"На карте из них {view.header.company_map}. "
        "Цвет один, тот же, что у точек компаний. "
        "Координаты домов лежат в файле: прежние точки перенесены по ОГРН. "
        "Центр населённого пункта в файл не записывается."
    )


def _signals(view) -> None:
    st.markdown("**Сигналы для разбора**")
    if view.header.signal_note:
        st.caption(view.header.signal_note)
    if not view.header.signal_list:
        _empty("Сигналов нет", "По порогам этой территории разбирать нечего.")
        return
    for item in view.header.signal_list:
        st.markdown(f'<div class="ak-card ak-signal">{html.escape(item.text)}</div>', unsafe_allow_html=True)


def _tables(view, financials, index, conn, user, meta, stamp: str, school_cards=None) -> None:
    tabs = st.tabs(["СУЗы", "Вузы", "Школы", "Компании", "Территории", "Качество адресов"])
    with tabs[0]:
        _org_table([org for org in view.pops.registry if org.type == "suz"], "suz", False, view, financials, index, conn, user, meta, stamp)
    with tabs[1]:
        _org_table([org for org in view.pops.registry if org.type == "vuz"], "vuz", False, view, financials, index, conn, user, meta, stamp)
    with tabs[2]:
        _school_table(view, conn, school_cards or {})
    with tabs[3]:
        _org_table([org for org in view.pops.registry if org.type == "company"], "company", True, view, financials, index, conn, user, meta, stamp)
    with tabs[4]:
        _territory_table(view)
    with tabs[5]:
        if view.pops.unmatched:
            st.caption(f"Без субъекта, видно только по России: {len(view.pops.unmatched)}")
        _org_table(view.pops.quality, "quality", False, view, financials, index, conn, user, meta, stamp)


def _csv_bytes(frame: pd.DataFrame) -> bytes:
    copied = frame.copy()
    for name in copied.columns:
        copied[name] = [quote_formula(item) if isinstance(item, str) else item for item in copied[name].tolist()]
    return copied.to_csv(index=False).encode("utf-8-sig")


def _org_table(rows, key: str, company: bool, view, financials, index, conn, user, meta, stamp: str) -> None:
    if not rows:
        _empty("В срезе нет строк", "Смягчите фильтр или выберите другую территорию.")
        return
    if company:
        year_key = -1 if view.filters.year is None else int(view.filters.year)
        base = cached_company_columns(
            str(db_path()),
            int(meta["id"]),
            stamp,
            year_key,
            int(view.header.show_revenue),
            int(view.header.show_profit),
            int(view.header.show_headcount),
        )
        ordered, records = slice_company_records(
            rows,
            financials,
            base,
            year=view.filters.year,
            show_revenue=view.header.show_revenue,
        )
    else:
        ordered, records = org_table_records(
            rows,
            financials,
            attrs_for_rows(index, {org.row_id for org in rows}),
            year=view.filters.year,
            company=False,
            show_revenue=view.header.show_revenue,
            show_profit=view.header.show_profit,
            show_headcount=view.header.show_headcount,
        )
    frame = pd.DataFrame(records)
    columns = list(frame.columns)
    chosen = st.multiselect("Колонки", columns, default=columns, key=f"cols-{key}-{view.fit_token}")
    shown = frame[chosen] if chosen else frame
    if company:
        if view.filters.year is None:
            st.caption(
                "Числовые колонки — последний год каждой компании, тот же, что в шапке. "
                "Пустая ячейка значит «нет значения», не ноль. "
                "Компании отсортированы по выручке, пустые внизу."
            )
        else:
            st.caption(
                f"Числовые колонки — за {view.filters.year} год. Пустая ячейка значит «нет значения», не ноль. "
                "Компании отсортированы по выручке, пустые внизу."
            )
    event = st.dataframe(
        shown,
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        key=f"table-{key}-{view.fit_token}",
    )
    csv_name = "agrokontur-kompanii.csv" if company else f"agrokontur-{key}.csv"
    if st.download_button(
        "Таблица CSV",
        data=_csv_bytes(shown),
        file_name=csv_name,
        mime="text/csv",
        key=f"csv-{key}-{view.fit_token}",
    ):
        write_event(conn, user.login, "export_csv", int(meta["id"]), result="csv")
        conn.commit()
    picked = _picked(event)
    if not picked or picked[0] >= len(ordered):
        return
    token = f"{key}:{ordered[picked[0]].row_id}"
    if token != st.session_state.get("table_token"):
        st.session_state.table_token = token
        st.session_state.selected = ordered[picked[0]].row_id
        st.rerun()


def _school_table(view, conn, school_cards: dict) -> None:
    from agrokontur.ingest.schools import schools_source_missing

    rows = [org for org in view.pops.registry if org.type == "school"]
    if not rows:
        if schools_source_missing(conn) or school_count(conn) == 0:
            _empty(
                "Реестр школ не подключён",
                "Положите файл в data/raw и выполните python -m agrokontur.ingest.schools. Пока файла нет, слой выключен.",
            )
            return
        _empty("В срезе нет строк", "Смягчите фильтр или выберите другую территорию.")
        return
    records = []
    for org in rows:
        card = school_cards.get(org.row_id)
        records.append(
            {
                "Наименование": org.name,
                "Регистрационный номер": card.reg_number if card else "",
                "Адрес": org.address,
                "Регион": org.subject_name,
                "Сайт": org.website,
                "Вид деятельности": org.kind,
                "Форма собственности": org.ownership,
                "Координаты": "" if org.lat is None else f"{org.lat:.6f}, {org.lon:.6f}",
                "Статус": _status_text(org),
            }
        )
    st.dataframe(pd.DataFrame(records), hide_index=True, width="stretch")


def _territory_table(view) -> None:
    records = territory_table_rows(view)
    if not records:
        st.write("В контуре нет строк реестра")
        return
    st.dataframe(pd.DataFrame(records), hide_index=True, width="stretch")


def _report_scope(
    selection,
    lo: int,
    hi: int | None,
    cut: PopulationCut,
    population_rows,
    *,
    schools_present: bool,
) -> SliceScope:
    district = st.session_state.get("dist") or ""
    if district == "Россия":
        district = ""
    subject = st.session_state.get("subject") or ""
    if subject in {"", "весь округ"}:
        subject = ""
    municipal = st.session_state.get("municipal") or ""
    if municipal in {"", "весь субъект"}:
        municipal = ""
    settlement = st.session_state.get("settlement") or ""
    if settlement in {"", "весь субъект"}:
        settlement = ""
    active = bool(population_rows) and bool(cut.active)
    return SliceScope(
        district_name=district,
        subject_name=subject,
        municipal_name=municipal or (selection.municipal_name or ""),
        settlement_name=settlement or (selection.settlement_name or ""),
        population_available=bool(population_rows),
        population_toggle=bool(st.session_state.get("population")),
        population_active=active,
        population_lo=lo,
        population_hi=hi,
        population_bands=tuple(bands_covering(lo, hi)) if active else (),
        population_caption=cut.caption if active else "",
        schools_present=schools_present,
    )


def _snapshot_token() -> str:
    token = st.session_state.get("pdf_token") or ""
    if not token or st.session_state.get("pdf_image_token") == token:
        return ""
    return token


def _take_snapshot(event: dict | None) -> bool:
    """True — снимок только что принят, карте надо убрать жетон."""

    if not event or event.get("event") != "snapshot":
        return False
    token = str(event.get("token") or "")
    if not token or token != st.session_state.get("pdf_token"):
        return False
    if st.session_state.get("pdf_image_token") == token:
        return False
    image = event.get("image") or ""
    st.session_state.pdf_image = image if isinstance(image, str) else ""
    st.session_state.pdf_image_token = token
    st.session_state.pdf_map_error = str(event.get("error") or "")
    taken = parse_camera(event)
    if taken is not None:
        st.session_state.map_camera = taken
        st.session_state.pdf_camera = taken
    return True


def _clear_pdf_request() -> None:
    for key in (
        "pdf_token",
        "pdf_sig",
        "pdf_image",
        "pdf_image_token",
        "pdf_map_error",
        "pdf_bytes",
        "pdf_bytes_sig",
        "pdf_name",
        "pdf_camera",
    ):
        st.session_state.pop(key, None)


def _pdf_mode(sig: str) -> str:
    return pdf_control(
        str(st.session_state.get("pdf_token") or ""),
        str(st.session_state.get("pdf_image_token") or ""),
        str(st.session_state.get("pdf_sig") or ""),
        sig,
        st.session_state.get("pdf_camera"),
        st.session_state.get("map_camera"),
    )


def _pdf_payload(user, view, financials, scope: SliceScope, meta, sig: str, book, selection, geoms, population_rows) -> tuple[bytes, str]:
    if st.session_state.get("pdf_bytes_sig") == sig and st.session_state.get("pdf_bytes"):
        return st.session_state.pdf_bytes, st.session_state.pdf_name
    if scope.facts is None:
        scope.facts = territory_facts(book, selection, geoms, population_rows)
    image = decode_map_image(st.session_state.get("pdf_image") or "")
    document = assemble_report(
        view,
        financials,
        login=user.login,
        version_id=int(meta["id"]),
        scope=scope,
        map_image=image,
        map_error="" if image else str(st.session_state.get("pdf_map_error") or ""),
        disclaimer=UNAPPROVED,
    )
    payload = build_pdf(document)
    name = pdf_file_name(view.territory_name)
    st.session_state.pdf_bytes = payload
    st.session_state.pdf_bytes_sig = sig
    st.session_state.pdf_name = name
    return payload, name


def _pdf_button(conn, user, meta, view, financials, scope: SliceScope, sig: str, book, selection, geoms, population_rows) -> None:
    """Кнопка не собирает PDF на каждом прогоне. Сначала снимок карты, потом файл."""

    # Один слот: смена фильтра заменяет прошлую кнопку, а не оставляет старый файл.
    slot = st.empty()
    mode = _pdf_mode(sig)
    if mode == "ready":
        payload, name = _pdf_payload(user, view, financials, scope, meta, sig, book, selection, geoms, population_rows)
        with slot.container():
            st.caption("PDF готов. Нажмите, чтобы сохранить файл.")
            clicked = st.download_button(
                "Скачать PDF",
                data=payload,
                file_name=name,
                mime="application/pdf",
                type="primary",
                key="export-pdf",
            )
        if clicked:
            write_event(conn, user.login, "export_pdf", int(meta["id"]), result="pdf")
            conn.commit()
        return
    if mode == "waiting":
        slot.caption("Снимаем карту…")
        return
    if slot.button("Скачать PDF", type="primary", key="pdf-ask"):
        st.session_state.pdf_token = uuid.uuid4().hex
        st.session_state.pdf_sig = sig
        st.session_state.pdf_image = ""
        st.session_state.pdf_image_token = ""
        st.session_state.pdf_map_error = ""
        st.session_state.pdf_bytes = b""
        st.session_state.pdf_bytes_sig = ""
        st.session_state.pdf_name = ""
        st.session_state.pdf_camera = None
        st.rerun()


def _exports(conn, user, meta, view, financials, scope: SliceScope, sig: str, book, selection, geoms, population_rows) -> None:
    brief, file_col, pdf_col = st.columns(3)
    with brief:
        if st.button("Справка", type="primary", key="brief"):
            st.session_state.show_brief = not st.session_state.get("show_brief")
    payload = build_workbook(
        view.pops,
        financials,
        view.filters.year,
        version_id=int(meta["id"]),
        territory=view.territory_name,
        login=user.login,
        show_revenue=bool(meta["show_revenue"]),
        show_profit=bool(meta["show_profit"]),
        show_headcount=bool(meta["show_headcount"]),
        header=view.header,
    )
    name = f"AgroKontur_srez_{meta['id']}_{moscow_stamp()}.xlsx"
    with file_col:
        clicked = st.download_button(
            "Файл",
            data=payload,
            file_name=name,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            key="export-file",
        )
    if clicked:
        write_event(conn, user.login, "export", int(meta["id"]), result="выгрузка")
        conn.commit()
    with pdf_col:
        _pdf_button(conn, user, meta, view, financials, scope, sig, book, selection, geoms, population_rows)
    if st.session_state.get("show_brief"):
        with st.container(border=True):
            st.markdown(f"**Справка. {html.escape(view.territory_name)}**")
            st.write(view.header.revenue.caption)
            st.write("Соседство в одном контуре не означает договора.")
            for item in view.header.signal_list:
                st.write(item.text)
            for org, how in top_companies(view.pops.registry, financials, view.filters.year):
                st.write(f"{org.name} — {how}")


def _version_page(conn: sqlite3.Connection, user) -> None:
    st.subheader("Версия реестра")
    if user.role == "steward":
        _upload(conn, user)
        _queue(conn, user, editable=True)
    elif user.role == "product_owner":
        _queue(conn, user, editable=False)
    else:
        _queue(conn, user, editable=False)
    if user.role in {"steward", "product_owner"}:
        _rollback(conn, user)


def _upload(conn: sqlite3.Connection, user) -> None:
    uploaded = st.file_uploader("Файл xlsx или csv", type=["xlsx", "csv"])
    if uploaded is None:
        return
    suffix = Path(uploaded.name).suffix.lower()
    if suffix not in {".xlsx", ".csv"}:
        st.error("Принимаются xlsx и csv в UTF-8.")
        return
    token = f"{uploaded.file_id}:{uploaded.size}"
    if st.session_state.get("upload_token") != token:
        previous = st.session_state.get("upload_path")
        if previous:
            Path(previous).unlink(missing_ok=True)
        try:
            target = save_upload(data_dir() / "uploads", suffix, uploaded.getvalue())
        except ValueError as exc:
            st.error(str(exc))
            return
        st.session_state.upload_token = token
        st.session_state.upload_path = str(target)
        st.session_state.load = None
    target = Path(st.session_state.upload_path)
    columns = _columns(target)
    mapped = {}
    choices = ["—"] + columns
    for key, title, required in FIELDS:
        picked = st.selectbox(title + (" *" if required else ""), choices, key=f"col-{key}")
        if picked != "—":
            mapped[key] = picked
    constant = st.selectbox("Тип, если столбца нет", ["из столбца", "суз", "вуз", "компания"])
    unit = st.radio("Единица денег", ["рубли", "тысячи рублей"], horizontal=True)
    year = int(st.number_input("Год, если столбца года нет", min_value=1990, max_value=2100, value=2024, step=1))
    verified = st.checkbox("Координаты в файле уже проверены как здание")
    if st.button("Прочитать файл", type="primary"):
        options = LoadOptions(
            columns=mapped,
            constant_type=None if constant == "из столбца" else constant,
            constant_year=year,
            unit="rub" if unit == "рубли" else "thousand",
            coordinates_verified=verified,
        )
        st.session_state.load = read_table(target, options)
        st.session_state.load_name = target.name
    result = st.session_state.get("load")
    if result is None:
        return
    if not result.ok:
        st.error(result.reason)
        rejection = upload_rejection_result(result.reason)
        mark = f"{token}:rejected"
        if rejection and st.session_state.get("upload_reject_mark") != mark:
            write_event(conn, user.login, "upload_rejected", result=rejection)
            conn.commit()
            st.session_state.upload_reject_mark = mark
        return
    st.write(f"Строк в черновик: {len(result.orgs)}. Показатели: выручка {'да' if result.show_revenue else 'нет'}, прибыль {'да' if result.show_profit else 'нет'}.")
    if result.protocol:
        st.text("\n".join(result.protocol[:80]))
    if st.button("Создать черновик"):
        book = _book()
        if book is None:
            st.error("Справочник контуров не собран.")
            return
        notes = attach_contours(result.orgs, book)
        version_id = create_draft(
            conn,
            f"файл {st.session_state.get('load_name', '')}",
            result.factor,
            result.show_revenue,
            result.show_profit,
            result.show_headcount,
        )
        save_rows(conn, version_id, result.orgs, result.financials)
        write_event(conn, user.login, "upload", version_id, result="черновик")
        conn.commit()
        stored = st.session_state.pop("upload_path", "")
        if stored:
            Path(stored).unlink(missing_ok=True)
        st.session_state.upload_token = ""
        st.session_state.draft_id = version_id
        st.session_state.load = None
        if notes:
            st.session_state.place_notes = notes[:40]
        st.rerun()
    notes = st.session_state.get("place_notes") or []
    if notes:
        st.caption("\n".join(notes))


def _columns(path: Path) -> list[str]:
    frame = read_frame(path, nrows=0)
    return [str(column).strip() for column in frame.columns]


def _queue(conn: sqlite3.Connection, user, editable: bool) -> None:
    drafts = list(conn.execute("SELECT * FROM version WHERE state='draft' ORDER BY id DESC"))
    if not drafts:
        _empty("Черновиков нет", "Новый файл появится здесь после загрузки.")
        return
    labels = {f"черновик {row['id']}": int(row["id"]) for row in drafts}
    draft_id = labels[st.selectbox("Черновик", list(labels))]
    orgs, _cells = load_orgs(conn, draft_id)
    decisions = {
        row["row_id"]: row["decision"]
        for row in conn.execute("SELECT row_id, decision FROM queue_decision WHERE version_id=?", (draft_id,))
    }
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Строка": org.row_id,
                    "Тип": TYPE_LABEL.get(org.type, org.type),
                    "Наименование": org.name,
                    "Статус": _status_text(org),
                    "Решение": decisions.get(org.row_id, "нет"),
                }
                for org in orgs
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    if not editable:
        st.caption("Очередь открыта только для чтения.")
        return
    if len(orgs) > 200:
        row_id = st.text_input("Код строки")
    else:
        options = {f"{org.row_id} — {org.name}": org.row_id for org in orgs}
        row_id = options[st.selectbox("Строка", list(options))] if options else ""
    decision = st.radio(
        "Решение",
        ["готово к публикации", "оставить без метки", "исключить"],
        horizontal=True,
    )
    reason = st.text_input("Причина исключения")
    lat_text = st.text_input("Широта, если точка ставится вручную")
    lon_text = st.text_input("Долгота, если точка ставится вручную")
    code = {"готово к публикации": "ready", "оставить без метки": "leave", "исключить": "exclude"}[decision]
    if st.button("Записать решение", type="primary"):
        if not row_id:
            st.error("Выберите строку")
            return
        lat = lon = None
        if lat_text.strip() or lon_text.strip():
            try:
                lat = float(lat_text.replace(",", "."))
                lon = float(lon_text.replace(",", "."))
            except ValueError:
                st.error("Широту и долготу не разобрали")
                return
            if not coordinate_ok(lat, lon):
                st.error("Координата вне пределов")
                return
        try:
            set_decision(conn, draft_id, row_id, code, reason=reason, login=user.login, lat=lat, lon=lon)
        except PublishError as exc:
            st.error(str(exc))
            return
        book = _book()
        if book is not None and code != "exclude":
            refresh_status(conn, draft_id, row_id, book)
        st.rerun()
    org = next((item for item in orgs if item.row_id == row_id), None)
    if org and org.type == "company" and st.button("Подтвердить знак выручки"):
        set_decision(conn, draft_id, row_id, "confirm_sign", login=user.login)
        st.rerun()
    if st.button("Опубликовать"):
        try:
            publish(conn, draft_id, user.login)
        except PublishError as exc:
            st.error(str(exc))
            if exc.pending:
                st.write("Без решения: " + ", ".join(exc.pending[:30]))
        else:
            st.session_state.version_id = draft_id
            st.rerun()
    st.caption("Команда ниже не вычисляет новые координаты. Строки без готовой точки публикуются без метки.")
    if st.button("Опубликовать уже подтверждённые точки"):
        try:
            named = publish_known_points(conn, draft_id, user.login)
        except PublishError as exc:
            st.error(str(exc))
            return
        if named:
            st.session_state.place_notes = named[:40]
        st.session_state.version_id = draft_id
        st.rerun()
    if st.button("Удалить черновик"):
        delete_draft(conn, draft_id)
        st.rerun()


def _rollback(conn: sqlite3.Connection, user) -> None:
    rows = list(
        conn.execute(
            "SELECT id, state, is_current FROM version WHERE state IN ('published', 'retired') ORDER BY id DESC"
        )
    )
    if not rows:
        return
    labels = {
        f"версия {row['id']}, {row['state']}" + (" · рабочая" if row["is_current"] else ""): int(row["id"])
        for row in rows
    }
    picked = labels[st.selectbox("Откат к версии", list(labels))]
    if st.button("Сделать рабочей"):
        try:
            rollback(conn, picked, user.login)
        except PublishError as exc:
            st.error(str(exc))
        else:
            st.rerun()
