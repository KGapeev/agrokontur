"""Точка входа. Каталог src добавляется в путь, чтобы запуск не зависел от установки пакета."""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

import streamlit as st

SRC = Path(__file__).resolve().parents[2]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agrokontur.auth.service import bootstrap
from agrokontur.seed import ensure_demo_users, seed_fixture, seed_real_registry
from agrokontur.storage.db import connect, init_db
from agrokontur.ui.screen import render


def _theme() -> str:
    root = Path(__file__).resolve().parent
    css = (root / "theme.css").read_text(encoding="utf-8")
    font = base64.b64encode((root / "assets" / "fonts" / "Manrope.ttf").read_bytes()).decode()
    return css.replace("__FONT_BASE64__", font)


def _boot():
    conn = connect()
    init_db(conn)
    bootstrap(conn)
    ensure_demo_users(conn)
    if os.environ.get("AGRO_SEED_FIXTURE") == "1":
        seed_fixture(conn)
    seed_real_registry(conn)
    return conn


def main() -> None:
    logo = Path(__file__).resolve().parent / "assets" / "logo-sk.png"
    st.set_page_config(page_title="АгроКонтур", page_icon=str(logo), layout="wide")
    st.markdown(f"<style>{_theme()}</style>", unsafe_allow_html=True)
    render(_boot())


main()
