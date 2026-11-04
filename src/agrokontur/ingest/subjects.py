"""Имя субъекта из столбца или из адреса. Неизвестное имя не заменяется другим регионом."""

from __future__ import annotations

import re

from agrokontur.domain.textnorm import fold
from agrokontur.geo.contours import Catalog, Territory

# Краткие официальные имена того же субъекта, а не соседнего региона.
_EXTRA = {
    "Чувашия": ("чувашская республика", "чувашская респ", "чувашская респ."),
    "Удмуртская республика": ("удмуртия", "удмуртская респ", "удмуртская респ."),
    "Кабардино-Балкарская республика": ("кабардино-балкария", "кбр"),
    "Карачаево-Черкесская республика": ("карачаево-черкесия", "кчр"),
    "Чеченская республика": ("чечня", "чеченская респ", "чеченская респ."),
    "Северная Осетия - Алания": ("рсо-алания", "северная осетия", "алания"),
    "Ханты-Мансийский автономный округ - Югра": (
        "хмао",
        "хмао - югра",
        "ханты-мансийский автономный округ",
        "ханты-мансийский ао",
    ),
    "Ямало-Ненецкий автономный округ": ("янао", "ямало-ненецкий ао"),
    "Еврейская автономная область": ("еао",),
    "Ненецкий автономный округ": ("нао",),
    "Чукотский автономный округ": ("чао",),
    "Республика Саха (Якутия)": ("якутия", "саха респ", "саха (якутия) респ"),
    "Кемеровская область": ("кемеровская область - кузбасс", "кемеровская обл. - кузбасс"),
    "Республика Крым": ("респ. крым", "респ крым"),
    "Севастополь": ("город севастополь", "г. севастополь", "севастополь г"),
    "Донецкая Народная Республика": ("днр", "донецкая обл", "донецкая обл.", "донецкая область"),
    "Луганская Народная Республика": ("лнр", "луганская обл", "луганская обл.", "луганская область"),
}

# «ул. Крым» — улица, не республика. Короткий псевдоним после этих слов не срабатывает.
_STREET = {
    "ул",
    "улица",
    "пр",
    "проспект",
    "пер",
    "переулок",
    "ш",
    "шоссе",
    "наб",
    "бульвар",
    "пл",
    "площадь",
    "проезд",
}


def _norm(value: object) -> str:
    text = fold(value).replace("—", "-").replace("–", "-")
    text = re.sub(r"\s*-\s*", " - ", text)
    return re.sub(r"\s+", " ", text).strip()


def _forms(name: str) -> set[str]:
    forms = {_norm(name)}
    if name.endswith(" область"):
        base = name[: -len(" область")]
        forms.add(_norm(base + " обл."))
        forms.add(_norm(base + " обл"))
    elif name.endswith(" край"):
        base = name[: -len(" край")]
        forms.add(_norm(base + " кр."))
        forms.add(_norm(base + " кр"))
    elif name.endswith(" автономный округ"):
        base = name[: -len(" автономный округ")]
        forms.add(_norm(base + " ао"))
        forms.add(_norm(base + " авт. округ"))
    elif name.endswith(" автономная область"):
        base = name[: -len(" автономная область")]
        forms.add(_norm(base + " аобл"))
        forms.add(_norm(base + " авт. область"))
    lowered = _norm(name)
    if lowered.startswith("республика "):
        rest = lowered[len("республика ") :]
        forms.add(rest)
        forms.add(rest + " респ")
        forms.add(rest + " респ.")
    else:
        forms.add(_norm("республика " + name))
        forms.add(_norm(name + " респ"))
        forms.add(_norm(name + " респ."))
    if lowered.endswith(" республика"):
        base = lowered[: -len(" республика")].strip()
        forms.add(base + " респ")
        forms.add(base + " респ.")
    if " - " in lowered:
        forms.add(lowered.split(" - ", 1)[0].strip())
    for extra in _EXTRA.get(name, ()):
        forms.add(_norm(extra))
    forms.discard("")
    return forms


def _bounded(text: str, alias: str) -> int | None:
    start = 0
    while True:
        found = text.find(alias, start)
        if found < 0:
            return None
        before = text[found - 1] if found else " "
        after_at = found + len(alias)
        after = text[after_at] if after_at < len(text) else " "
        if not before.isalpha() and not after.isalpha():
            return found
        start = found + 1


def alias_index(book: Catalog) -> list[tuple[str, str]]:
    """Пары (нормализованное имя, код), длинные имена раньше коротких."""

    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for subject in book.subjects:
        if subject.code == "example-krai":
            continue
        for alias in _forms(subject.name):
            key = (alias, subject.code)
            if key in seen:
                continue
            seen.add(key)
            pairs.append(key)
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


def _street_krym(norm: str, found: int, alias: str) -> bool:
    if alias != "крым":
        return False
    before = norm[:found].rstrip(" .,")
    token = before.split()[-1].strip(".") if before.split() else ""
    return token in _STREET


# «пос. Севастополь» и «д. Севастополь» — населённый пункт, не город федерального значения.
_SETTLEMENT = {
    "пос",
    "поселок",
    "пгт",
    "д",
    "дер",
    "деревня",
    "село",
    "с",
    "хутор",
    "х",
    "п",
    "рп",
    "аул",
    "станица",
    "ст",
}


def _settlement_name(norm: str, found: int) -> bool:
    before = norm[:found].rstrip(" .,")
    token = before.split()[-1].strip(".") if before.split() else ""
    return token in _SETTLEMENT


def _best_subject(norm: str, book: Catalog, table: list[tuple[str, str]]) -> Territory | None:
    """Самое раннее имя субъекта. Севастополь после «пос.» или «д.» не перебивает его."""

    matches: list[tuple[int, int, str]] = []
    for alias, code in table:
        if alias == norm:
            found = 0
        else:
            found = _bounded(norm, alias)
            if found is None or _street_krym(norm, found, alias):
                continue
        if code == "sevastopol" and _settlement_name(norm, found):
            continue
        matches.append((found, len(alias), code))
    if not matches:
        return None
    codes = {code for _, _, code in matches}
    if "sevastopol" in codes and "republic-of-crimea" in codes and codes <= {"sevastopol", "republic-of-crimea"}:
        return book.by_code("sevastopol")
    matches.sort(key=lambda item: (item[0], -item[1]))
    return book.by_code(matches[0][2])


def resolve_subject(text: str, book: Catalog, aliases: list[tuple[str, str]] | None = None) -> Territory | None:
    raw = (text or "").strip()
    if not raw:
        return None
    exact = book.match_subject(raw)
    if exact is not None and exact.code != "example-krai":
        return exact
    norm = _norm(raw)
    table = aliases if aliases is not None else alias_index(book)
    parts = [part.strip() for part in re.split(r"[,;]", raw) if part.strip()]
    # Регион в начале адреса важнее топонима дальше по строке.
    # «Республика Крым, г. Севастополь» — исключение: это город федерального значения.
    if len(parts) > 1:
        hits = []
        for part in parts:
            hit = _best_subject(_norm(part), book, table)
            if hit is not None:
                hits.append(hit)
        if hits:
            if hits[0].code == "republic-of-crimea" and any(item.code == "sevastopol" for item in hits[1:]):
                return book.by_code("sevastopol")
            return hits[0]
    return _best_subject(norm, book, table)
