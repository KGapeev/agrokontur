"""Карточка школы. Реестр отдельный от вузов, СУЗов и компаний."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class School:
    row_id: str
    name: str
    reg_number: str = ""
    row_no: str = ""
    short_name: str = ""
    full_name: str = ""
    address: str = ""
    address_plain: str = ""
    region: str = ""
    subject_code: str = ""
    subject_name: str = ""
    leadership: str = ""
    website: str = ""
    registered_on: str = ""
    activity: str = ""
    ownership: str = ""
    lat: float | None = None
    lon: float | None = None
    coord_note: str = ""


def card_lines(school: School) -> list[tuple[str, str]]:
    """Непустые поля карточки в порядке столбцов файла."""

    subject = school.subject_name or school.region
    coordinates = ""
    if school.lat is not None and school.lon is not None:
        coordinates = f"{school.lat:.6f}, {school.lon:.6f}"
        if school.coord_note:
            coordinates = f"{coordinates} ({school.coord_note})"
    pairs = (
        ("Регистрационный номер", school.reg_number),
        ("Краткое наименование", school.short_name),
        ("Наименование полное", school.full_name),
        ("Адрес", school.address),
        ("Адрес без индекса", school.address_plain),
        ("Регион", school.region),
        ("Субъект", subject),
        ("Руководство", school.leadership),
        ("Сайт", school.website),
        ("Дата регистрации", school.registered_on),
        ("Вид деятельности", school.activity),
        ("Форма собственности", school.ownership),
        ("Координаты", coordinates),
    )
    return [(label, value.strip()) for label, value in pairs if value and value.strip()]
