"""Home page: months grouped by year, with a year filter defaulting to the current year."""
import os
import re
import tempfile
from datetime import date

import pytest

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import MonthlyBill
from app.routes.home import _select_year

THIS_YEAR = date.today().year


@pytest.fixture
def client():
    cfg = Config()
    cfg.SQLALCHEMY_DATABASE_URI = f"sqlite:///{os.path.join(tempfile.mkdtemp(), 'home.db')}"
    cfg.WTF_CSRF_ENABLED = False
    app = create_app(cfg)
    with app.app_context():
        yield app.test_client()
        db.session.remove()
        db.engine.dispose()


def _add(year, *months):
    for month in months:
        db.session.add(MonthlyBill(year=year, month=month, electricity_amount=100,
                                   water_amount=0, internet_amount=0))
    db.session.commit()


def _labels(html):
    """Month card headings, in page order."""
    return re.findall(r"<h3>([A-Z][a-z]+ \d{4})</h3>", html)


def _group_years(html):
    return [int(y) for y in re.findall(r'<h2 id="year-(\d{4})">', html)]


@pytest.mark.parametrize("raw,years,expected", [
    (None, [2027, 2026], 2027),       # current year by default
    (None, [2026, 2025], 2026),       # current year empty: latest year with months
    (None, [], None),
    ("2026", [2027, 2026], 2026),
    ("all", [2027, 2026], None),
    ("ALL", [2027, 2026], None),
    ("1999", [2027, 2026], 2027),     # a year with no months falls back to the default
    ("abc", [2027, 2026], 2027),
    pytest.param("9" * 5000, [2027, 2026], 2027, id="huge-number"),
    ("\u00b2", [2027, 2026], 2027),
])
def test_select_year(raw, years, expected):
    assert _select_year(raw, years, date(2027, 1, 2)) == expected


def test_defaults_to_the_current_year(client):
    _add(THIS_YEAR, 1, 2)
    _add(THIS_YEAR - 1, 11, 12)
    html = client.get("/").get_data(as_text=True)
    assert _group_years(html) == [THIS_YEAR]
    assert _labels(html) == [f"February {THIS_YEAR}", f"January {THIS_YEAR}"]


def test_falls_back_to_latest_year_when_current_year_is_empty(client):
    _add(THIS_YEAR - 1, 12)
    _add(THIS_YEAR - 2, 5)
    html = client.get("/").get_data(as_text=True)
    assert _group_years(html) == [THIS_YEAR - 1]
    assert f'aria-current="true">{THIS_YEAR - 1}' in html


def test_year_parameter_filters(client):
    _add(THIS_YEAR, 1)
    _add(THIS_YEAR - 1, 11, 12)
    html = client.get(f"/?year={THIS_YEAR - 1}").get_data(as_text=True)
    assert _labels(html) == [f"December {THIS_YEAR - 1}", f"November {THIS_YEAR - 1}"]


def test_all_groups_every_year_newest_first_with_totals(client):
    _add(THIS_YEAR, 1)
    _add(THIS_YEAR - 1, 11, 12)
    html = client.get("/?year=all").get_data(as_text=True)
    assert _group_years(html) == [THIS_YEAR, THIS_YEAR - 1]
    assert "2 months · ₱200.00" in html and "1 month · ₱100.00" in html


def test_filter_lists_each_year_with_its_count(client):
    _add(THIS_YEAR, 1)
    _add(THIS_YEAR - 1, 11, 12)
    html = client.get("/").get_data(as_text=True)
    chips = re.findall(r'href="/\?year=(\w+)"[^>]*>\s*(?:\d{4}|All)<span class="year-chip-count"[^>]*>(\d+)<', html)
    assert chips == [(str(THIS_YEAR), "1"), (str(THIS_YEAR - 1), "2"), ("all", "3")]


def test_pagination_keeps_the_filter(client):
    for offset in range(3):
        _add(THIS_YEAR - offset, *range(1, 6))       # 15 months over 3 years
    html = client.get("/?year=all").get_data(as_text=True)
    assert "Page 1 of 2" in html and 'href="/?year=all&amp;page=2"' in html
    page2 = client.get("/?year=all&page=2").get_data(as_text=True)
    assert len(_labels(page2)) == 3 and _group_years(page2) == [THIS_YEAR - 2]


def test_empty_home_page_has_no_filter(client):
    html = client.get("/").get_data(as_text=True)
    assert "No billing periods yet" in html and "year-filter" not in html


def test_year_heading_describes_the_whole_year_when_split_across_pages(client):
    _add(THIS_YEAR, 1, 2)
    _add(THIS_YEAR - 1, *range(1, 13))
    page1 = client.get("/?year=all").get_data(as_text=True)
    assert "12 months · ₱1,200.00 · showing 10 on this page" in page1
    page2 = client.get("/?year=all&page=2").get_data(as_text=True)
    assert "12 months · ₱1,200.00 · showing 2 on this page" in page2
    single = client.get(f"/?year={THIS_YEAR - 1}").get_data(as_text=True)
    assert "12 months · ₱1,200.00</span>" in single


def test_year_total_uses_components_when_a_month_has_them(client):
    from app.models import BillComponent
    _add(THIS_YEAR, 1, 2)
    jan = MonthlyBill.query.filter_by(year=THIS_YEAR, month=1).one()
    db.session.add(BillComponent(month_id=jan.id, name="Rent", amount=5000.0, split_method="equal"))
    db.session.commit()
    assert "2 months · ₱5,100.00" in client.get("/").get_data(as_text=True)


def test_creating_a_month_in_another_year_lands_on_that_year(client):
    _add(THIS_YEAR, 1)
    resp = client.post("/months/", data={"year": THIS_YEAR - 3, "month": 6, "electricity_amount": "100",
                                         "water_amount": "0", "internet_amount": "0"})
    assert resp.headers["Location"].endswith(f"/?year={THIS_YEAR - 3}")
    html = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert f"June {THIS_YEAR - 3}" in _labels(html)


def test_archiving_and_deleting_return_to_the_months_year(client):
    _add(THIS_YEAR, 1)
    _add(THIS_YEAR - 1, 11, 12)
    nov = MonthlyBill.query.filter_by(year=THIS_YEAR - 1, month=11).one().id
    dec = MonthlyBill.query.filter_by(year=THIS_YEAR - 1, month=12).one().id
    assert client.post(f"/months/{nov}/archive").headers["Location"].endswith(f"/?year={THIS_YEAR - 1}")
    assert client.post(f"/months/{dec}/delete").headers["Location"].endswith(f"/?year={THIS_YEAR - 1}")
    assert client.post("/months/999999/delete").status_code == 404


def test_back_from_a_month_returns_to_its_year(client):
    _add(THIS_YEAR, 1)
    _add(THIS_YEAR - 1, 11)
    nov = MonthlyBill.query.filter_by(year=THIS_YEAR - 1, month=11).one().id
    html = client.get(f"/months/{nov}").get_data(as_text=True)
    assert f'href="/?year={THIS_YEAR - 1}" class="btn btn-secondary"' in html
    assert _labels(client.get(f"/?year={THIS_YEAR - 1}").get_data(as_text=True)) == [f"November {THIS_YEAR - 1}"]


def test_back_uses_plain_home_url_for_the_default_year(client):
    """Plain "/" is what the service worker has cached, so Back works offline."""
    _add(THIS_YEAR, 1)
    _add(THIS_YEAR - 1, 11)
    jan = MonthlyBill.query.filter_by(year=THIS_YEAR, month=1).one().id
    html = client.get(f"/months/{jan}").get_data(as_text=True)
    assert 'href="/" class="btn btn-secondary"' in html


def test_back_uses_plain_home_url_when_home_falls_back_to_that_year(client):
    _add(THIS_YEAR - 1, 11)          # nothing in the current year: home defaults to last year
    nov = MonthlyBill.query.filter_by(year=THIS_YEAR - 1, month=11).one().id
    html = client.get(f"/months/{nov}").get_data(as_text=True)
    assert 'href="/" class="btn btn-secondary"' in html
