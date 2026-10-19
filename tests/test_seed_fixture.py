"""Публикация учебного эталона даёт те же числа, что и расчёт в памяти."""

from agrokontur.domain.models import Filters, Selection
from agrokontur.seed import seed_fixture
from agrokontur.storage.db import connect, current_version, init_db, load_orgs
from agrokontur.ui.view import build_slice


def test_seed_publishes_example(tmp_path):
    conn = connect(tmp_path / "agrokontur.sqlite")
    init_db(conn)
    assert seed_fixture(conn) is not None
    assert seed_fixture(conn) is None
    version = current_version(conn)
    orgs, financials = load_orgs(conn, int(version["id"]))
    view = build_slice(
        orgs,
        financials,
        Selection(subject_codes={"example-krai"}),
        Filters(),
        geoms=[],
        fit_token="subject:example-krai",
        territory_name="Примерский край",
        contour_note="",
        show_revenue=bool(version["show_revenue"]),
        show_profit=bool(version["show_profit"]),
        show_headcount=bool(version["show_headcount"]),
    )
    assert view.header.revenue.total_text == "210,0"
    assert view.header.revenue.median_text == "55,0"
    assert view.header.profit.total_text == "3,3"
    assert view.header.ratio_text == "2,33"
    assert view.header.share_text == "80,0 %"
    assert view.header.signal_list == []
    on_map = [org.row_id for org in orgs if org.status == "on_map"]
    assert "edu-university" not in on_map
    assert "co-zeta" not in on_map
    assert "edu-college" in on_map
