"""Временная шкала заливки муниципальных округов по населению.

Цвета, пороги, прозрачность и легенда задаются только здесь.
Спецификация дизайнера подставляется в ``POPULATION_SCALE``: карта, легенда
и переключатель читают этот объект и сами числа не хранят.

``mode``:

- ``thresholds`` — рабочая шкала. ``ScaleStop.at`` это абсолютный порог
  численности. Берётся последняя остановка, у которой порог не больше значения.
  Ноль красится ``zero_color`` и в штриховку не попадает.
- ``log`` — запасной режим. ``ScaleStop.at`` это доля от 0 до 1 логарифма
  численности. Цвет между остановками смешивается.

В подписи остановки единственная подстановка — ``{value}``.
``opacity`` у остановки, если задана, заменяет общую ``fill_opacity``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScaleStop:
    at: float
    color: str
    label: str = ""
    opacity: float | None = None


@dataclass(frozen=True)
class PopulationScale:
    mode: str
    zero_color: str
    zero_label: str
    unknown_swatch: str
    unknown_label: str
    flat_color: str
    fill_opacity: float
    legend_title: str
    toggle_help: str
    stops: tuple[ScaleStop, ...]


# Утверждённые классы: 0 и восемь порогов, от #E6E7E8 до #B3012C.
# Промежуточные цвета — равные шаги между этими концами (9 классов).
# «Нет данных» — не цвет, а штриховка: null не становится нулём.
POPULATION_SCALE = PopulationScale(
    mode="thresholds",
    zero_color="#E6E7E8",
    zero_label="0",
    unknown_swatch="#F6F7F4",
    unknown_label="нет данных",
    flat_color="#E6E7E8",
    fill_opacity=0.72,
    legend_title="Население",
    toggle_help=(
        "Заливка муниципальных округов по численности. "
        "9 классов: 0 и пороги 1, 1 000, 5 000, 10 000, 25 000, 50 000, 100 000, 500 000. "
        "Нет данных — штриховка, не ноль."
    ),
    stops=(
        ScaleStop(1, "#E0CAD0", "1–999"),
        ScaleStop(1000, "#D9AEB9", "1 000–4 999"),
        ScaleStop(5000, "#D391A2", "5 000–9 999"),
        ScaleStop(10_000, "#CC748A", "10 000–24 999"),
        ScaleStop(25_000, "#C65772", "25 000–49 999"),
        ScaleStop(50_000, "#C03A5B", "50 000–99 999"),
        ScaleStop(100_000, "#B91E44", "100 000–499 999"),
        ScaleStop(500_000, "#B3012C", "от 500 000"),
    ),
)


def population_style(scale: PopulationScale = POPULATION_SCALE) -> dict[str, object]:
    """Заголовок легенды и общая прозрачность для слоя карты."""

    return {"title": scale.legend_title, "opacity": scale.fill_opacity}
