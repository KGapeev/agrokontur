"""ПР-17. Сигнал считается по меткам территории, не по N выручки и не по выключенному слою."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from agrokontur.domain.models import Org

# Слова, которых в тексте сигнала быть не должно: вывод вместо повода для разбора.
FORBIDDEN_PHRASES = ("дефицит доказан", "нужно открыть филиал", "партнёры")


@dataclass(frozen=True)
class Thresholds:
    companies_without_education: int = 5
    load_ratio: int = 15
    weak_education_min: int = 2
    weak_companies_max: int = 1


@dataclass(frozen=True)
class Signal:
    subject_code: str
    subject_name: str
    kind: str
    text: str


def _name(rows: list[Org]) -> str:
    for row in rows:
        if row.subject_name:
            return row.subject_name
    return rows[0].subject_code


def signals(rows: list[Org], thresholds: Thresholds | None = None) -> list[Signal]:
    """rows — сигнальные метки плюс остальные строки территориальной части.

    Слои и фильтр выручки сюда не передаются: вызывающий отдаёт территориальную
    часть целиком. Число компаний — число меток-площадок.
    """

    limits = thresholds or Thresholds()
    grouped: dict[str, list[Org]] = defaultdict(list)
    for row in rows:
        if row.subject_code:
            grouped[row.subject_code].append(row)
    found: list[Signal] = []
    for code, group in grouped.items():
        on_map = [row for row in group if row.status == "on_map"]
        companies_map = [row for row in on_map if row.type == "company"]
        education_map = [row for row in on_map if row.type in {"suz", "vuz"}]
        education_registry = [row for row in group if row.type in {"suz", "vuz"}]
        companies_registry = [row for row in group if row.type == "company"]
        education_without = len(education_registry) - len(education_map)
        companies_without = len(companies_registry) - len(companies_map)
        subject = _name(group)
        company_count = len(companies_map)
        education_count = len(education_map)
        if company_count >= limits.companies_without_education and education_count == 0:
            text = (
                f"В субъекте {company_count} компаний АПК на карте и 0 аграрных СУЗов и вузов на карте. "
                f"В реестре без метки: {education_without}. "
                f"Сигнал для разбора, порог: не меньше {limits.companies_without_education} компаний "
                "и 0 образовательных организаций на карте"
            )
            found.append(Signal(code, subject, "no_education", text))
        if education_count >= 1 and company_count / education_count >= limits.load_ratio:
            text = (
                f"В субъекте {company_count} компаний АПК на карте и {education_count} аграрных СУЗов и вузов на карте. "
                f"В реестре без метки: {education_without}. "
                f"Сигнал для разбора, порог: не меньше {limits.load_ratio} компаний на одну образовательную "
                "организацию на карте"
            )
            found.append(Signal(code, subject, "high_load", text))
        if education_count >= limits.weak_education_min and company_count <= limits.weak_companies_max:
            text = (
                f"В субъекте {education_count} аграрных СУЗов и вузов на карте и {company_count} компаний АПК на карте. "
                f"В реестре без метки: компаний {companies_without}, образовательных организаций {education_without}. "
                f"Сигнал для разбора, порог: не меньше {limits.weak_education_min} образовательных организаций "
                f"и не больше {limits.weak_companies_max} компании на карте"
            )
            found.append(Signal(code, subject, "weak_base", text))
    return found
