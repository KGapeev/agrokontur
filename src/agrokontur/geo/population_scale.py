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


# Утверждённая палитра дизайнера: 0 и восемь классов.
# «Нет данных» — штриховка цветом unknown_swatch, null не становится нулём.
POPULATION_SCALE = PopulationScale(
    mode="thresholds",
    zero_color="#E6E7E8",
    zero_label="0 — не живут",
    unknown_swatch="#8B9293",
    unknown_label="нет данных",
    flat_color="#E6E7E8",
    fill_opacity=0.75,
    legend_title="Население",
    toggle_help=(
        "Заливка муниципальных округов по численности. "
        "9 классов: 0 и пороги 1, 1 000, 5 000, 10 000, 25 000, 50 000, 100 000, 500 000. "
        "Нет данных — штриховка, не ноль."
    ),
    stops=(
        ScaleStop(1, "#D2E6B7", "до 1 тыс."),
        ScaleStop(1000, "#B2D88E", "1–5 тыс."),
        ScaleStop(5000, "#8EC661", "5–10 тыс."),
        ScaleStop(10_000, "#A4AB34", "10–25 тыс."),
        ScaleStop(25_000, "#C18201", "25–50 тыс."),
        ScaleStop(50_000, "#CB5B25", "50–100 тыс."),
        ScaleStop(100_000, "#C92A28", "100–500 тыс."),
        ScaleStop(500_000, "#B3012C", "от 500 тыс."),
    ),
)


def population_style(scale: PopulationScale = POPULATION_SCALE) -> dict[str, object]:
    """Заголовок легенды и общая прозрачность для слоя карты."""

    return {"title": scale.legend_title, "opacity": scale.fill_opacity, "hatch": scale.unknown_swatch}
