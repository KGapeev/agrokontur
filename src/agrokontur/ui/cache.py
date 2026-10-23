"""Кэш атрибутов и колонок компаний. Объект остаётся в памяти и не собирается заново на каждый щелчок."""

from __future__ import annotations

import sqlite3

import streamlit as st

from agrokontur.storage.db import load_orgs, read_attr_index
from agrokontur.ui.view import AttrIndex, company_column_records


def _connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@st.cache_resource(show_spinner=False)
def cached_attr_index(path: str, version_id: int, stamp: str) -> AttrIndex:
    _ = stamp
    conn = _connect(path)
    try:
        by_row, titles, sample_ids = read_attr_index(conn, int(version_id))
    finally:
        conn.close()
    return AttrIndex(by_row, titles, sample_ids)


@st.cache_resource(show_spinner=False)
def cached_company_columns(
    path: str,
    version_id: int,
    stamp: str,
    year_key: int,
    show_revenue: int,
    show_profit: int,
    show_headcount: int,
) -> dict[str, dict[str, str]]:
    index = cached_attr_index(path, int(version_id), stamp)
    conn = _connect(path)
    try:
        orgs, financials = load_orgs(conn, int(version_id))
    finally:
        conn.close()
    companies = [org for org in orgs if org.type == "company"]
    for org in companies:
        org.in_sample = org.row_id in index.sample_ids
    year = None if int(year_key) < 0 else int(year_key)
    return company_column_records(
        companies,
        financials,
        year=year,
        show_revenue=bool(show_revenue),
        show_profit=bool(show_profit),
        show_headcount=bool(show_headcount),
        attr_by_row=index.by_row,
        attr_titles=index.titles,
    )
