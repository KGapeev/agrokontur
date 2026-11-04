"""Поля строки реестра. Имена статусов — коды ПР-22, их нельзя подменять ярлыками."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Org:
    row_id: str
    type: str
    name: str
    address: str
    status: str
    subject_code: str = ""
    subject_name: str = ""
    municipal_code: str = ""
    municipal_name: str = ""
    inn: str | None = None
    short_name: str = ""
    settlement: str = ""
    settlement_code: str = ""
    kind: str = ""
    is_branch: bool = False
    parent_row_id: str = ""
    founder: str = ""
    ownership: str = ""
    org_status: str = ""
    website: str = ""
    phone: str = ""
    segment: str = ""
    okved: str = ""
    ogrn: str = ""
    reg_number: str = ""
    accepted_without_inn: bool = False
    revenue_sign_confirmed: bool = False
    lat: float | None = None
    lon: float | None = None
    precision: str = ""
    coord_source: str = ""
    exclude_reason: str = ""
    # Членство в свежей выборке СПАРК. В таблицу org не пишется: его поднимают из company_attr.
    in_sample: bool = False


@dataclass(frozen=True)
class MetricDef:
    code: str
    title_ru: str
    unit: str
    additive: bool
    ord: int


@dataclass(frozen=True)
class CompanyAttr:
    row_id: str
    ord: int
    title: str
    value: str


@dataclass(frozen=True)
class MoneyCell:
    inn: str
    indicator: str
    year: int
    amount: float


@dataclass
class Filters:
    types_on: set[str] = field(default_factory=lambda: {"suz", "vuz", "company"})
    search: str = ""
    hide_others: bool = False
    year: int | None = None
    revenue_min: float | None = None
    revenue_max: float | None = None
    profit_min: float | None = None
    profit_max: float | None = None
    profit_only_negative: bool = False
    profit_filled: bool = False
    headcount_min: float | None = None
    headcount_max: float | None = None
    activities: set[str] = field(default_factory=set)
    point_marks: set[str] = field(default_factory=set)
    kinds: set[str] = field(default_factory=set)
    founders: set[str] = field(default_factory=set)
    ownerships: set[str] = field(default_factory=set)
    org_statuses: set[str] = field(default_factory=set)
    branch: str = ""


@dataclass
class Selection:
    """None в subject_codes — вся Россия. Пустое множество — ни одного субъекта."""

    subject_codes: set[str] | None = None
    settlement_code: str = ""
    settlement_name: str = ""
    municipal_code: str = ""
    municipal_name: str = ""

    @property
    def is_russia(self) -> bool:
        return (
            self.subject_codes is None
            and not self.settlement_code
            and not self.settlement_name
            and not self.municipal_code
        )
