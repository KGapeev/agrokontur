"""ПР-17. Слой и выручка не меняют список. Голый ноль без оговорки запрещён."""

from agrokontur.domain.fixture import example_financials, example_orgs
from agrokontur.domain.models import Filters, Org, Selection
from agrokontur.domain.populations import populations
from agrokontur.domain.signals import FORBIDDEN_PHRASES, signals


def _row(row_id: str, type_: str, status: str, subject: str = "s1") -> Org:
    return Org(
        row_id=row_id,
        type=type_,
        name=row_id,
        address="ул. Полевая, д. 1",
        status=status,
        subject_code=subject,
        subject_name="Учебный субъект",
    )


def test_fixture_subject_does_not_signal():
    pops = populations(example_orgs(), Selection(subject_codes={"example-krai"}), Filters(), example_financials())
    assert signals(pops.signal_rows) == []


def test_zero_education_on_map_names_the_registry_gap_and_the_threshold():
    rows = [_row(f"c{i}", "company", "on_map") for i in range(5)]
    rows.append(_row("e1", "vuz", "no_building"))
    rows.append(_row("e2", "suz", "no_house_number"))
    found = signals(rows)
    assert len(found) == 1
    text = found[0].text
    assert "В реестре без метки: 2" in text
    assert "не меньше 5" in text
    assert "0 образовательных организаций" in text
    for phrase in FORBIDDEN_PHRASES:
        assert phrase not in text


def test_revenue_filter_and_hidden_layer_do_not_change_signals():
    rows = example_orgs()
    plain = populations(rows, Selection(subject_codes={"example-krai"}), Filters(), example_financials())
    narrowed = populations(
        rows,
        Selection(subject_codes={"example-krai"}),
        Filters(types_on={"suz", "vuz"}, revenue_min=0, revenue_max=1),
        example_financials(),
    )
    assert signals(plain.signal_rows) == signals(narrowed.signal_rows)
    assert plain.signal_rows == narrowed.signal_rows
