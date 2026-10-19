"""Эталон «Примерский край» из приложения В. Числа — рубли, организации вымышлены."""

from __future__ import annotations

from agrokontur.domain.models import MoneyCell, Org

SUBJECT = "example-krai"
SUBJECT_NAME = "Примерский край"


def _org(
    row_id: str,
    type_: str,
    name: str,
    status: str,
    inn: str | None = None,
    address: str = "Примерск, ул. Полевая, д. 2",
    settlement: str = "Примерск",
) -> Org:
    return Org(
        row_id=row_id,
        type=type_,
        name=name,
        address=address,
        status=status,
        subject_code=SUBJECT,
        subject_name=SUBJECT_NAME,
        inn=inn,
        settlement=settlement,
        settlement_code="example-city",
    )


def example_orgs() -> list[Org]:
    return [
        _org("edu-college", "suz", "Примерный колледж", "on_map", address="Примерск, ул. Полевая, д. 10"),
        _org("edu-technikum", "suz", "Примерный техникум", "on_map", address="Примерск, ул. Садовая, д. 3"),
        _org(
            "edu-university",
            "vuz",
            "Примерный университет",
            "no_building",
            address="Примерск, ул. Университетская, д. 1",
        ),
        _org("co-alpha", "company", "Альфа", "on_map", "7700000010", "Примерск, ул. Элеваторная, д. 4"),
        _org("co-warehouse", "company", "Альфа-склад", "on_map", "7700000010", "Примерск, ул. Складская, д. 8"),
        _org("co-beta", "company", "Бета", "on_map", "7700000020", "Примерск, ул. Молочная, д. 6"),
        _org("co-gamma", "company", "Гамма", "on_map", "7700000030", "Примерск, ул. Зерновая, д. 7"),
        _org("co-delta", "company", "Дельта", "on_map", "7700000040", "Примерск, ул. Речная, д. 9"),
        _org("co-epsilon", "company", "Эпсилон", "on_map", "7700000050", "Примерск, ул. Луговая, д. 11"),
        _org("co-zeta", "company", "Зета", "no_building", "7700000060", "Примерск, ул. Северная, д. 12"),
    ]


def example_financials() -> list[MoneyCell]:
    cells = [
        MoneyCell("7700000010", "revenue", 2023, 80_000_000),
        MoneyCell("7700000010", "revenue", 2024, 100_000_000),
        MoneyCell("7700000010", "revenue", 2024, 100_000_000),
        MoneyCell("7700000010", "profit", 2024, 5_000_000),
        MoneyCell("7700000010", "profit", 2024, 5_000_000),
        MoneyCell("7700000020", "profit", 2024, 0),
        MoneyCell("7700000030", "revenue", 2023, 40_000_000),
        MoneyCell("7700000030", "profit", 2023, 1_000_000),
        MoneyCell("7700000030", "profit", 2024, -3_200_000),
        MoneyCell("7700000040", "revenue", 2024, 0),
        MoneyCell("7700000050", "revenue", 2024, 10_000_000),
        MoneyCell("7700000050", "revenue", 2024, 12_000_000),
        MoneyCell("7700000050", "profit", 2024, 500_000),
        MoneyCell("7700000060", "revenue", 2024, 70_000_000),
        MoneyCell("7700000060", "profit", 2024, 1_000_000),
    ]
    return cells


def negative_revenue_org() -> tuple[Org, MoneyCell]:
    org = _org("co-minus", "company", "Минус", "on_map", "7700000070", "Примерск, ул. Тихая, д. 14")
    return org, MoneyCell("7700000070", "revenue", 2024, -1_000)
