"""Экран аналитика не обращается к геокодеру. st_maplibre не возвращает строку."""

import inspect
from pathlib import Path

from maplibre.streamlit import st_maplibre

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "src" / "agrokontur" / "ui"


def test_ui_sources_do_not_name_geocoder():
    offenders = []
    for path in UI.rglob("*"):
        if path.suffix.lower() not in {".py", ".html", ".js", ".css"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "geocode" in text or "nominatim" in text.lower():
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_packaged_map_call_returns_nothing():
    annotation = inspect.signature(st_maplibre).return_annotation
    assert annotation in {None, "None"}
