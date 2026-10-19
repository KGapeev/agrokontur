"""Компонент карты. Пакетный st_maplibre клик не возвращает, поэтому выбор строки живёт здесь."""

from __future__ import annotations

from pathlib import Path

import streamlit.components.v1 as components

_FRONTEND = Path(__file__).resolve().parent / "frontend"
_component = components.declare_component("agrokontur_map", path=str(_FRONTEND))


def agrokontur_map(spec: dict, height: int = 640, key: str | None = None):
    return _component(spec=spec, height=height, key=key, default=None)
