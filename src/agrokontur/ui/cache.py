"""Кэш атрибутов версии. Ключ — путь базы и номер версии, не содержимое ячеек."""

from __future__ import annotations

import sqlite3

import streamlit as st

from agrokontur.domain.models import CompanyAttr


@st.cache_data(show_spinner=False)
def _attrs_cached(path: str, version_id: int) -> tuple[tuple, ...]:
    conn = sqlite3.connect(path, check_same_thread=False)
    try:
        rows = conn.execute(
            """
            SELECT row_id, ord, title, value
            FROM company_attr WHERE version_id=? ORDER BY row_id, ord, title
            """,
            (int(version_id),),
        ).fetchall()
    finally:
        conn.close()
    return tuple((row[0], int(row[1]), row[2], row[3] or "") for row in rows)


def cached_company_attrs(path: str, version_id: int) -> list[CompanyAttr]:
    return [CompanyAttr(row_id, ord_, title, value) for row_id, ord_, title, value in _attrs_cached(path, int(version_id))]
