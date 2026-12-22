"""Tests for displaying total monthly electricity consumption across Home, Month Detail, and Reports."""
import pytest

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import BillComponent, MeterReading, MonthParticipant, MonthlyBill, Participant
from app.services.month_service import MonthService


@pytest.fixture
def cons_app():
    cfg = Config()
    cfg.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    app = create_app(cfg)
    app.config.update({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
    })
    with app.app_context():
        assert str(db.engine.url) == "sqlite:///:memory:"
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def cons_client(cons_app):
    return cons_app.test_client()


@pytest.fixture
def seeded_month(cons_app):
    alice = Participant(name="Alice")
    bob = Participant(name="Bob")
    outsider = Participant(name="Charlie")
    db.session.add_all([alice, bob, outsider])
    db.session.flush()

    bill = MonthlyBill(year=2026, month=6, electricity_amount=0, water_amount=0, internet_amount=0)
    db.session.add(bill)
    db.session.flush()

    db.session.add_all([
        MonthParticipant(month_id=bill.id, participant_id=alice.id),
        MonthParticipant(month_id=bill.id, participant_id=bob.id),
        MeterReading(month_id=bill.id, participant_id=alice.id,
                     reading_previous=100, reading_current=150),   # 5.0 kWh
        MeterReading(month_id=bill.id, participant_id=bob.id,
                     reading_previous=200, reading_current=350),   # 15.0 kWh
        # Outsider reading should not count toward month members' total
        MeterReading(month_id=bill.id, participant_id=outsider.id,
                     reading_previous=0, reading_current=500),     # 50.0 kWh (excluded)
        BillComponent(month_id=bill.id, name="Electricity", amount=2000.0,
                      split_method="usage", position=0),
    ])
    db.session.commit()
    return bill


def test_home_card_shows_member_total_kwh(cons_client, seeded_month):
    html = cons_client.get("/").data.decode()
    assert "20.00 kWh" in html
    assert "70.00 kWh" not in html
    assert "No usage recorded" not in html


def test_home_card_shows_no_usage_recorded_without_readings(cons_client, cons_app):
    bill = MonthlyBill(year=2026, month=7, electricity_amount=100, water_amount=0, internet_amount=0)
    db.session.add(bill)
    db.session.commit()
    html = cons_client.get("/").data.decode()
    assert "No usage recorded" in html


def test_home_card_archived_month_shows_total_kwh(cons_client, seeded_month):
    seeded_month.archived = True
    db.session.commit()
    html = cons_client.get("/").data.decode()
    assert "is-archived" in html
    assert "20.00 kWh" in html


def test_month_service_returns_total_usage(cons_app, seeded_month):
    data = MonthService().get_month_detail_data(seeded_month.id)
    assert data["total_usage"] == pytest.approx(20.0)


def test_month_detail_active_shows_total_consumption_grid_and_ledger(cons_client, seeded_month):
    html = cons_client.get(f"/months/{seeded_month.id}").data.decode()
    assert html.count("Total consumption") == 2
    assert 'class="usage-grand-total" data-total-usage>20.00</td>' in html
    assert 'class="totals-num" data-total-usage-share>2,000.00</td>' in html
    assert 'class="meter-ledger-grand when-ledger"' in html
    assert "<span data-total-usage>20.00</span>" in html


def test_month_detail_archived_shows_total_consumption_grid_and_ledger(cons_client, seeded_month):
    seeded_month.archived = True
    db.session.commit()
    html = cons_client.get(f"/months/{seeded_month.id}").data.decode()
    assert html.count("Total consumption") == 2
    assert 'class="usage-grand-total">20.00</td>' in html
    assert 'class="totals-num">2,000.00</td>' in html
    assert 'class="meter-ledger-grand when-ledger"' in html
    assert '20.00<span class="unit">kWh</span>' in html


def test_month_detail_without_readings_shows_zero_totals(cons_client, cons_app):
    p = Participant(name="Dana")
    db.session.add(p)
    db.session.flush()
    bill = MonthlyBill(year=2026, month=8, electricity_amount=0, water_amount=0, internet_amount=0)
    db.session.add(bill)
    db.session.flush()
    db.session.add_all([
        MonthParticipant(month_id=bill.id, participant_id=p.id),
        BillComponent(month_id=bill.id, name="Electricity", amount=1500.0,
                      split_method="usage", position=0),
    ])
    db.session.commit()
    html = cons_client.get(f"/months/{bill.id}").data.decode()
    assert 'class="usage-grand-total" data-total-usage>0.00</td>' in html
    assert 'class="totals-num" data-total-usage-share>0.00</td>' in html


def test_reports_data_returns_usage_totals_and_template_structure(cons_client, cons_app):
    alice = Participant(name="Alice")
    bob = Participant(name="Bob")
    db.session.add_all([alice, bob])
    db.session.flush()

    m1 = MonthlyBill(year=2026, month=1, electricity_amount=0, water_amount=0, internet_amount=0)
    m2 = MonthlyBill(year=2026, month=2, electricity_amount=0, water_amount=0, internet_amount=0)
    db.session.add_all([m1, m2])
    db.session.flush()

    db.session.add_all([
        MonthParticipant(month_id=m1.id, participant_id=alice.id),
        MonthParticipant(month_id=m1.id, participant_id=bob.id),
        BillComponent(month_id=m1.id, name="Electricity", amount=1000.0, split_method="usage", position=0),
        MeterReading(month_id=m1.id, participant_id=alice.id, reading_previous=100, reading_current=150),  # 5 kWh
        MeterReading(month_id=m1.id, participant_id=bob.id, reading_previous=200, reading_current=250),    # 5 kWh

        MonthParticipant(month_id=m2.id, participant_id=alice.id),
        MonthParticipant(month_id=m2.id, participant_id=bob.id),
        BillComponent(month_id=m2.id, name="Electricity", amount=2400.0, split_method="usage", position=0),
        MeterReading(month_id=m2.id, participant_id=alice.id, reading_previous=150, reading_current=270),  # 12 kWh
        MeterReading(month_id=m2.id, participant_id=bob.id, reading_previous=250, reading_current=330),    # 8 kWh
    ])
    db.session.commit()

    resp = cons_client.get("/reports/data?from_year=2026&from_month=1&to_year=2026&to_month=2")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["labels"] == ["Jan 2026", "Feb 2026"]
    assert payload["usage_totals"] == [10.0, 20.0]
    assert payload["usage_rates"] == [100.0, 120.0]

    html = cons_client.get("/reports/").data.decode()
    assert 'id="report-kpis"' in html
    assert 'id="chart-section"' in html
    assert 'id="total-usage-section"' in html
    assert 'id="participant-usage-section"' in html
    assert 'id="usage-mode-seg"' in html
    assert "bo-usage-mode" in html
    assert "generateUnifiedUsageTable" in html
    assert "renderKpis" in html
    assert 'id="usage-chart-section"' not in html
    assert 'id="usage-summary"' not in html
    assert 'id="total-usage-summary"' not in html
    assert ".innerHTML" not in html


def test_reports_data_excludes_non_member_stale_readings(cons_client, seeded_month):
    resp = cons_client.get("/reports/data?from_year=2026&from_month=6&to_year=2026&to_month=6")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["labels"] == ["Jun 2026"]
    assert payload["usage_totals"] == [20.0]
    assert payload["usage_rates"] == [100.0]
    by_name = {ds["label"]: ds["data"] for ds in payload["usage_datasets"]}
    assert by_name["Charlie"] == [0.0]
    assert by_name["Alice"] == [5.0]
    assert by_name["Bob"] == [15.0]


def test_reports_data_null_rate_when_zero_usage_or_no_usage_component(cons_client, cons_app):
    p = Participant(name="Dana")
    db.session.add(p)
    db.session.flush()
    m1 = MonthlyBill(year=2026, month=3, electricity_amount=0, water_amount=0, internet_amount=0)
    m2 = MonthlyBill(year=2026, month=4, electricity_amount=0, water_amount=0, internet_amount=0)
    db.session.add_all([m1, m2])
    db.session.flush()
    db.session.add_all([
        MonthParticipant(month_id=m1.id, participant_id=p.id),
        BillComponent(month_id=m1.id, name="Electricity", amount=1000.0, split_method="usage", position=0),
        MeterReading(month_id=m1.id, participant_id=p.id, reading_previous=100, reading_current=100),  # 0 kWh

        MonthParticipant(month_id=m2.id, participant_id=p.id),
        BillComponent(month_id=m2.id, name="Water", amount=500.0, split_method="equal", position=0),
        MeterReading(month_id=m2.id, participant_id=p.id, reading_previous=100, reading_current=200),  # 10 kWh, no usage comp
    ])
    db.session.commit()

    resp = cons_client.get("/reports/data?from_year=2026&from_month=3&to_year=2026&to_month=4")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["usage_totals"] == [0.0, 10.0]
    assert payload["usage_rates"] == [None, None]


def test_home_card_legacy_month_without_members_sums_readings(cons_client, cons_app):
    p = Participant(name="Eve")
    db.session.add(p)
    db.session.flush()
    bill = MonthlyBill(year=2026, month=9, electricity_amount=100, water_amount=0, internet_amount=0)
    db.session.add(bill)
    db.session.flush()
    db.session.add(MeterReading(month_id=bill.id, participant_id=p.id, reading_previous=100, reading_current=225))
    db.session.commit()

    html = cons_client.get("/").data.decode()
    assert "12.50 kWh" in html
    assert "No usage recorded" not in html


def test_home_card_zero_consumption_and_zero_previous_reading(cons_client, cons_app):
    p = Participant(name="Frank")
    db.session.add(p)
    db.session.flush()
    m_zero = MonthlyBill(year=2026, month=10, electricity_amount=0, water_amount=0, internet_amount=0)
    m_from_zero = MonthlyBill(year=2026, month=11, electricity_amount=0, water_amount=0, internet_amount=0)
    db.session.add_all([m_zero, m_from_zero])
    db.session.flush()
    db.session.add_all([
        MonthParticipant(month_id=m_zero.id, participant_id=p.id),
        MeterReading(month_id=m_zero.id, participant_id=p.id, reading_previous=150, reading_current=150),
        MonthParticipant(month_id=m_from_zero.id, participant_id=p.id),
        MeterReading(month_id=m_from_zero.id, participant_id=p.id, reading_previous=0, reading_current=50),
    ])
    db.session.commit()

    html = cons_client.get("/").data.decode()
    assert "0.00 kWh" in html
    assert "5.00 kWh" in html
    assert "No usage recorded" not in html


def test_month_detail_without_usage_component_omits_base_cost_footer(cons_client, seeded_month):
    BillComponent.query.filter_by(month_id=seeded_month.id).update({"split_method": "equal"})
    db.session.commit()

    html = cons_client.get(f"/months/{seeded_month.id}").data.decode()
    assert "Total consumption" in html
    assert 'class="usage-grand-total" data-total-usage>20.00</td>' in html
    assert "data-total-usage-share" not in html


def test_participant_monthly_consumption_report(cons_client, cons_app):
    alice = Participant(name="Alice")
    bob = Participant(name="Bob")
    db.session.add_all([alice, bob])
    db.session.flush()

    m1 = MonthlyBill(year=2026, month=1, electricity_amount=0, water_amount=0, internet_amount=0)
    m2 = MonthlyBill(year=2026, month=2, electricity_amount=0, water_amount=0, internet_amount=0)
    db.session.add_all([m1, m2])
    db.session.flush()

    db.session.add_all([
        MonthParticipant(month_id=m1.id, participant_id=alice.id),
        MonthParticipant(month_id=m1.id, participant_id=bob.id),
        BillComponent(month_id=m1.id, name="Electricity", amount=1000.0, split_method="usage", position=0),
        MeterReading(month_id=m1.id, participant_id=alice.id, reading_previous=100, reading_current=150),  # 5 kWh
        MeterReading(month_id=m1.id, participant_id=bob.id, reading_previous=200, reading_current=250),    # 5 kWh

        MonthParticipant(month_id=m2.id, participant_id=alice.id),
        MonthParticipant(month_id=m2.id, participant_id=bob.id),
        BillComponent(month_id=m2.id, name="Electricity", amount=2400.0, split_method="usage", position=0),
        MeterReading(month_id=m2.id, participant_id=alice.id, reading_previous=150, reading_current=270),  # 12 kWh
        MeterReading(month_id=m2.id, participant_id=bob.id, reading_previous=250, reading_current=330),    # 8 kWh
    ])
    db.session.commit()

    resp = cons_client.get("/reports/data?from_year=2026&from_month=1&to_year=2026&to_month=2")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["labels"] == ["Jan 2026", "Feb 2026"]
    by_name = {ds["label"]: ds["data"] for ds in payload["usage_datasets"]}
    assert by_name["Alice"] == [5.0, 12.0]
    assert by_name["Bob"] == [5.0, 8.0]

    html = cons_client.get("/reports/").data.decode()
    assert 'id="participant-usage-section"' in html
    assert 'id="participant-usage-chart"' in html
    assert 'id="participant-usage-summary"' in html
    assert "Per-Participant Electricity Consumption" in html
    assert "generateUnifiedUsageTable" in html
    assert ".innerHTML" not in html
