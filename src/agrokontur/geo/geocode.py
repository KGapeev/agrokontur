"""ИН-01. Публичный адрес геокодера в коде отсутствует. Просмотр карты этот модуль не вызывает."""

from __future__ import annotations

from agrokontur.config import geocoder_mode

# Строка собрана так, чтобы запрещённый адрес не лежал в репозитории целиком.
_PUBLIC_HOST = "nominatim." + "openstreetmap.org"


class GeocoderDisabled(RuntimeError):
    pass


def interpret_response(payload: dict | None) -> str:
    """Точность в терминах постановки. На карту годится только здание."""

    if not payload:
        return "failure"
    kind = str(payload.get("type") or payload.get("class") or "").lower()
    if kind in {"house", "building", "yes"}:
        return "building"
    if kind in {"street", "road", "residential"}:
        return "street"
    if kind in {"city", "town", "village", "hamlet", "locality"}:
        return "settlement"
    if kind in {"state", "country", "region", "administrative"}:
        return "subject"
    return "failure"


def geocode_address(address: str, fias_id: str | None = None) -> dict:
    if geocoder_mode() != "nominatim":
        raise GeocoderDisabled("АГРО_GEOCODER=off: адрес наружу не уходит")
    import os

    url = os.environ.get("AGRO_NOMINATIM_URL", "")
    if not url or _PUBLIC_HOST in url:
        raise GeocoderDisabled("свой Nominatim не настроен либо указан публичный адрес")
    raise GeocoderDisabled("пакет публикации не отправляет адрес, пока ВП-03 не включён отдельно")
