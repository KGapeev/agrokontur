"""ПР-23. Шапка и основные таблицы читают R. Сигналы читают территориальную часть."""

from __future__ import annotations

from dataclasses import dataclass, field

from agrokontur.domain.models import Filters, MoneyCell, Org, Selection
from agrokontur.domain.money import aggregate, row_passes_indicator
from agrokontur.domain.textnorm import fold_settlement, search


NO_SUBJECT = "Без субъекта"


def subject_heading(code: str, name: str) -> str:
    """Пустой код субъекта — одна строка «Без субъекта», а не кусок адреса вроде «г. Нигде»."""

    if not (code or "").strip():
        return NO_SUBJECT
    return name or NO_SUBJECT


@dataclass
class Populations:
    territorial: list[Org] = field(default_factory=list)
    registry: list[Org] = field(default_factory=list)
    on_map: list[Org] = field(default_factory=list)
    signal_rows: list[Org] = field(default_factory=list)
    quality: list[Org] = field(default_factory=list)
    unmatched: list[Org] = field(default_factory=list)


def _in_territory(org: Org, selection: Selection) -> bool:
    if not org.subject_code:
        return False
    if selection.subject_codes is not None and org.subject_code not in selection.subject_codes:
        return False
    if selection.municipal_code and org.municipal_code != selection.municipal_code:
        return False
    if selection.settlement_code or selection.settlement_name:
        if selection.settlement_code and org.settlement_code == selection.settlement_code:
            return True
        if selection.settlement_name and fold_settlement(org.settlement) == fold_settlement(selection.settlement_name):
            return True
        return False
    return True


def education_filter_active(filters: Filters) -> bool:
    return bool(filters.kinds or filters.founders or filters.ownerships or filters.org_statuses or filters.branch)


def company_filter_active(filters: Filters) -> bool:
    return any(
        (
            filters.year is not None,
            filters.revenue_min is not None,
            filters.revenue_max is not None,
            filters.profit_min is not None,
            filters.profit_max is not None,
            filters.profit_only_negative,
            filters.profit_filled,
            filters.headcount_min is not None,
            filters.headcount_max is not None,
            bool(filters.activities),
            bool(filters.point_marks),
        )
    )


def _education_ok(org: Org, filters: Filters) -> bool:
    # Школы — отдельный реестр: вид, учредитель и филиал вузов и СУЗов их не режут.
    if org.type in {"company", "school"}:
        return True
    if filters.kinds and org.kind not in filters.kinds:
        return False
    if filters.founders and org.founder not in filters.founders:
        return False
    if filters.ownerships and org.ownership not in filters.ownerships:
        return False
    if filters.org_statuses and org.org_status not in filters.org_statuses:
        return False
    if filters.branch == "head" and org.is_branch:
        return False
    if filters.branch == "branch" and not org.is_branch:
        return False
    return True


def populations(
    orgs: list[Org],
    selection: Selection,
    filters: Filters | None = None,
    financials: list[MoneyCell] | None = None,
) -> Populations:
    active = filters or Filters()
    cells = financials or []
    confirmed = {org.inn or "" for org in orgs if org.revenue_sign_confirmed and org.inn}
    territorial: list[Org] = []
    excluded: list[Org] = []
    unmatched: list[Org] = []
    for org in orgs:
        if org.status == "rejected":
            continue
        if not org.subject_code:
            if org.status != "excluded":
                unmatched.append(org)
                # На всей России компания выборки без субъекта всё равно в том же срезе, что шапка и таблица.
                if selection.is_russia and org.type == "company":
                    territorial.append(org)
            continue
        if not _in_territory(org, selection):
            continue
        if org.status == "excluded":
            excluded.append(org)
            continue
        territorial.append(org)

    signal_rows = list(territorial)
    typed = [org for org in territorial if org.type in active.types_on]
    if active.hide_others:
        edu_on = education_filter_active(active)
        company_on = company_filter_active(active)
        if company_on and not edu_on:
            typed = [org for org in typed if org.type == "company"]
        elif edu_on and not company_on:
            typed = [org for org in typed if org.type != "company"]

    revenue = aggregate(typed, cells, "revenue", active.year, confirmed)
    profit = aggregate(typed, cells, "profit", active.year, confirmed)
    headcount = aggregate(typed, cells, "headcount", active.year, confirmed)

    def passes(org: Org) -> bool:
        if not search(active.search, org):
            return False
        if not _education_ok(org, active):
            return False
        if org.type != "company":
            return True
        if active.activities and org.okved not in active.activities:
            return False
        if active.point_marks:
            mark = "нет координат" if org.lat is None else "есть координаты"
            if mark not in active.point_marks:
                return False
        if not row_passes_indicator(org, revenue, active.revenue_min, active.revenue_max):
            return False
        if not row_passes_indicator(
            org,
            profit,
            active.profit_min,
            active.profit_max,
            only_negative=active.profit_only_negative,
            filled=active.profit_filled,
        ):
            return False
        if not row_passes_indicator(org, headcount, active.headcount_min, active.headcount_max):
            return False
        return True

    registry = [org for org in typed if passes(org)]
    quality = [org for org in typed if org.status != "on_map"]
    quality.extend(org for org in excluded if org.type in active.types_on)
    return Populations(
        territorial=territorial,
        registry=registry,
        on_map=[org for org in registry if org.status == "on_map"],
        signal_rows=signal_rows,
        quality=quality,
        unmatched=unmatched if selection.is_russia else [],
    )
