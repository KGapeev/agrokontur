"""Временная шкала заливки муниципальных округов по населению.

Цвета, пороги, прозрачность и легенда задаются только здесь.
Спецификация дизайнера подставляется в ``POPULATION_SCALE``: карта, легенда
и переключатель читают этот объект и сами числа не хранят.

``mode``:

- ``log`` — ``ScaleStop.at`` это доля от 0 до 1 логарифма численности
  (0 — минимум среди положительных значений, 1 — максимум). Цвет между
  остановками смешивается. Так устроена временная шкала.
- ``thresholds`` — ``ScaleStop.at`` это абсолютный порог численности.
  Берётся последняя остановка, у которой порог не больше значения.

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


# Временная шкала, пока нет спецификации дизайнера: серый → зелёный → красный.
POPULATION_SCALE = PopulationScale(
    mode="log",
    zero_color="#E4E4E4",
    zero_label="0 жителей",
    unknown_swatch="#FFFFFF",
    unknown_label="нет сведений",
    flat_color="#2F9E44",
    fill_opacity=0.72,
    legend_title="Население, лог. шкала",
    toggle_help=(
        "Заливка муниципальных округов по численности. "
        "Шкала логарифмическая: число жителей отличается на порядки."
    ),
    stops=(
        ScaleStop(0.0, "#7DCEA0", "от {value}"),
        ScaleStop(0.5, "#1E8C3A", "около {value}"),
        ScaleStop(1.0, "#E10600", "до {value}"),
    ),
)


def population_style(scale: PopulationScale = POPULATION_SCALE) -> dict[str, object]:
    """Заголовок легенды и общая прозрачность для слоя карты."""

    return {"title": scale.legend_title, "opacity": scale.fill_opacity}
