"""Пути и флаги стенда. Секреты читаются из окружения и в код не записываются."""

from __future__ import annotations

import os
from pathlib import Path

# src/agrokontur/config.py → корень приложения на два уровня выше src
APP_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    return Path(os.environ.get("AGRO_DATA_DIR", APP_ROOT / "data"))


def db_path() -> Path:
    return data_dir() / "agrokontur.sqlite"


def contours_dir() -> Path:
    override = os.environ.get("AGRO_CONTOURS_DIR")
    if override:
        return Path(override)
    return APP_ROOT / "data" / "contours"


def gpkg_path() -> Path:
    return contours_dir() / "territories.gpkg"


def pmtiles_path() -> Path:
    return data_dir() / "russia.pmtiles"


def basemap_mode() -> str:
    """Явный флаг важнее. Без файла PMTiles рабочий режим разработки — openfreemap."""

    explicit = os.environ.get("AGRO_BASEMAP")
    if explicit:
        return explicit
    if pmtiles_path().is_file():
        return "pmtiles"
    return "openfreemap"


def geocoder_mode() -> str:
    # ВП-03: пока нет разрешения, координаты только из файла и ручного подтверждения.
    return os.environ.get("AGRO_GEOCODER", "off")


def tile_port() -> int:
    return int(os.environ.get("AGRO_TILE_PORT", "8742"))


def web_port() -> int:
    return int(os.environ.get("AGRO_PORT", "8741"))
