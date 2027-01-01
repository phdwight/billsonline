"""Regression tests for defects found in the whole-codebase review.

Each test drives the real app (file-backed SQLite, no mocks) and pins one
behavior that used to be wrong.
"""
import io
import os
import sqlite3
import tempfile

import pytest

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    BillComponent, ComponentAdjustment, MeterReading, MonthlyBill,
    MonthParticipant, Participant, Photo,
)
from app.repositories import (
    ComponentAdjustmentRepository, MonthParticipantRepository,
    ParticipantRepository, purge_orphan_rows,
)
from app.services.month_service import MonthService


@pytest.fixture
def env():
    tmpdir = tempfile.mkdtemp()
    db_path = os.path.join(tmpdir, "test.db")
    cfg = Config()
    cfg.SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
    cfg.WTF_CSRF_ENABLED = False
    app = create_app(cfg)
    with app.app_context():
        for name in ("Ana", "Ben", "Cy"):
            ParticipantRepository().add(name)
        yield app.test_client(), db_path
        db.session.remove()
        db.engine.dispose()


def _new_month(client, month=1, **extra):
    data = {"year": 2025, "month": month, "electricity_amount": "900",
            "water_amount": "0", "internet_amount": "0"}
    data.update(extra)
    client.post("/months/", data=data)
    return MonthlyBill.query.filter_by(year=2025, month=month).one().id


def _readings(client, bill_id):
    client.post(f"/months/{bill_id}/readings", data={
        "current_1": "100", "previous_1": "0",
        "current_2": "200", "previous_2": "0",
        "current_3": "300", "previous_3": "0",
    })


def _contribs(bill_id):
    data = MonthService().get_month_detail_data(bill_id)
    return {c.participant.name: dict(c.components) for c in data["dynamic_contributions"]}, data


RENT_PCT = {
    "comp_name[]": ["Rent"], "comp_amount[]": ["1000"], "comp_split[]": ["percentage"],
    "comp_position[]": ["5"], "comp_dist_0_1": "50", "comp_dist_0_2": "30", "comp_dist_0_3": "20",
}


# ── split math ──────────────────────────────────────────────────────────────

def test_usage_split_ignores_reading_of_unlinked_participant(env):
    """Unlinking someone must not leave part of the bill unpaid."""
    client, _ = env
    bill_id = _new_month(client)
    _readings(client, bill_id)
    client.post(f"/months/{bill_id}/participants/3/delete")

    contribs, _ = _contribs(bill_id)
    assert contribs == {"Ana": {"Electricity": 300.0}, "Ben": {"Electricity": 600.0}}
    # the reading itself is kept so re-linking restores it
    assert MeterReading.query.filter_by(month_id=bill_id, participant_id=3).count() == 1


def test_base_shares_follow_percentage_split(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    _, data = _contribs(bill_id)
    rent = BillComponent.query.filter_by(name="Rent").one()
    assert data["dynamic_base_maps"][rent.id] == {1: 500.0, 2: 300.0, 3: 200.0}


def test_amount_redistribution_validates_against_percentage_base(env):
    """Ana's Rent share is 500 (50%), so moving exactly 500 must be accepted."""
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    resp = client.post(f"/months/{bill_id}/adjustments/", data={
        f"mode_comp_{rent.id}_1": "amount", f"redis_comp_{rent.id}_1_2": "500",
    }, follow_redirects=True)
    assert b"must sum to" not in resp.data
    contribs, _ = _contribs(bill_id)
    assert [contribs[n]["Rent"] for n in ("Ana", "Ben", "Cy")] == [0.0, 800.0, 200.0]


def test_rejected_adjustment_form_keeps_existing_rules(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    good = {f"mode_comp_{rent.id}_1": "percent", f"redis_comp_{rent.id}_1_2": "100"}
    client.post(f"/months/{bill_id}/adjustments/", data=good)
    bad = dict(good)
    bad.update({f"mode_comp_{rent.id}_3": "percent", f"redis_comp_{rent.id}_3_2": "40"})
    resp = client.post(f"/months/{bill_id}/adjustments/", data=bad, follow_redirects=True)
    assert b"must sum to 100%" in resp.data
    saved = ComponentAdjustment.query.filter_by(component_id=rent.id, participant_id=1).one()
    assert saved.redis_rule == {"mode": "percent", "targets": {"2": 100.0}}


# ── deletes leave nothing behind ────────────────────────────────────────────

def test_deleting_month_removes_membership_and_adjustments(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    client.post(f"/months/{bill_id}/adjustments/", data={})
    assert ComponentAdjustment.query.count() > 0
    client.post(f"/months/{bill_id}/delete")
    assert MonthParticipant.query.count() == 0
    assert ComponentAdjustment.query.count() == 0

    # SQLite reuses the id; the new month must only have who was selected.
    new_id = _new_month(client, month=2, selected_participants=["3"])
    members = [m.participant_id for m in MonthParticipantRepository().list_for_month(new_id)]
    assert members == [3]


def test_deleting_component_removes_its_adjustments_and_photos(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    client.post(f"/months/{bill_id}/adjustments/", data={})
    db.session.add(Photo(month_id=bill_id, kind="component", ref_id=rent.id,
                         data=b"x", width=1, height=1, size_bytes=1))
    db.session.commit()
    client.post(f"/months/{bill_id}/components/{rent.id}/delete")
    assert ComponentAdjustment.query.filter_by(component_id=rent.id).count() == 0
    assert Photo.query.count() == 0


def test_deleting_participant_scrubs_every_reference(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    client.post(f"/months/{bill_id}/adjustments/", data={
        f"mode_comp_{rent.id}_1": "percent", f"redis_comp_{rent.id}_1_3": "100",
    })
    client.post("/participants/3/delete")
    assert MonthParticipant.query.filter_by(participant_id=3).count() == 0
    assert ComponentAdjustment.query.filter_by(participant_id=3).count() == 0
    db.session.expire_all()
    assert "3" not in db.session.get(BillComponent, rent.id).distribution
    ana = ComponentAdjustment.query.filter_by(component_id=rent.id, participant_id=1).one()
    assert ana.redis_rule is None and ana.zero is False


def test_purge_orphan_rows_cleans_leftovers_from_older_versions(env):
    client, _ = env
    bill_id = _new_month(client)
    db.session.add(MonthParticipant(month_id=999, participant_id=1))
    db.session.add(ComponentAdjustment(month_id=bill_id, component_id=999, participant_id=1))
    db.session.add(MeterReading(month_id=bill_id, participant_id=999, reading_current=1))
    db.session.commit()
    assert purge_orphan_rows() == 3
    assert MonthParticipant.query.count() == 3  # the real members remain


# ── input handling ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("url", ["/admin?page=abc", "/months/archived?page=abc", "/?page=abc"])
def test_junk_page_number_does_not_crash(env, url):
    client, _ = env
    assert client.get(url).status_code == 200


@pytest.mark.parametrize("form", [
    {"current_x": "1"},
    {"current_1": "abc"},
    {"current_1": "-5"},
    {"current_1": "nan"},
    {"current_1": "10", "previous_1": "inf"},
    {"current_999": "10"},
])
def test_bad_readings_are_rejected_without_saving(env, form):
    client, _ = env
    bill_id = _new_month(client)
    assert client.post(f"/months/{bill_id}/readings", data=form).status_code == 302
    assert MeterReading.query.count() == 0


@pytest.mark.parametrize("amount", ["nan", "inf", "-1", "abc"])
def test_component_amount_must_be_finite_and_non_negative(env, amount):
    client, _ = env
    bill_id = _new_month(client)
    resp = client.post(f"/months/{bill_id}/components/", data={
        "component_name": "X", "component_amount": amount, "component_split_method": "equal",
    }, follow_redirects=True)
    assert b"Amount must be a non-negative number" in resp.data
    assert BillComponent.query.filter_by(name="X").count() == 0


def test_month_form_rejects_infinite_amount(env):
    client, _ = env
    client.post("/months/", data={"year": 2025, "month": 4, "electricity_amount": "Infinity",
                                  "water_amount": "0", "internet_amount": "0"})
    assert MonthlyBill.query.count() == 0


def test_component_cannot_be_changed_through_another_month(env):
    """An archived month's component must not be editable via another month's URL."""
    client, _ = env
    archived_id = _new_month(client, month=1)
    other_id = _new_month(client, month=2)
    comp = BillComponent.query.filter_by(month_id=archived_id).one()
    client.post(f"/months/{archived_id}/archive")

    client.post(f"/months/{other_id}/components/{comp.id}", data={"amount": "5"})
    client.post(f"/months/{other_id}/components/{comp.id}/delete")
    db.session.expire_all()
    assert db.session.get(BillComponent, comp.id).amount == 900.0


def test_linking_unknown_participant_is_rejected(env):
    client, _ = env
    bill_id = _new_month(client)
    client.post(f"/months/{bill_id}/participants", data={"participant_id": "999"})
    assert MonthParticipant.query.filter_by(participant_id=999).count() == 0


def test_edit_month_form_shows_current_component_amounts(env):
    """Saving the edit form unchanged must not revert a directly edited component."""
    client, _ = env
    bill_id = _new_month(client)
    comp = BillComponent.query.filter_by(name="Electricity").one()
    client.post(f"/months/{bill_id}/components/{comp.id}", data={"amount": "950"})
    page = client.get(f"/months/{bill_id}/edit").get_data(as_text=True)
    assert 'value="950' in page


# ── PDF ─────────────────────────────────────────────────────────────────────

def test_pdf_export_survives_markup_characters(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    ParticipantRepository().update(2, "Ben <b> & co")
    ComponentAdjustmentRepository().upsert(
        bill_id, rent.id, 1, True, {"mode": "percent", "targets": {"2": 100}}, "a <b & c </para>")
    resp = client.get(f"/months/{bill_id}/export.pdf")
    assert resp.status_code == 200 and resp.data.startswith(b"%PDF")


# ── restore ─────────────────────────────────────────────────────────────────

def _upload(client, payload, name="backup.db"):
    return client.post("/settings/database", data={"database": (io.BytesIO(payload), name)},
                       content_type="multipart/form-data", follow_redirects=True)


def test_restore_rejects_non_sqlite_file_and_keeps_live_database(env):
    client, db_path = env
    _new_month(client)
    resp = _upload(client, b"definitely not a database")
    assert b"Database not replaced" in resp.data
    assert client.get("/").status_code == 200
    assert MonthlyBill.query.count() == 1
    leftovers = [f for f in os.listdir(os.path.dirname(db_path)) if "upload_" in f or "backup_" in f]
    assert leftovers == []


def test_restore_rejects_foreign_sqlite_database(env):
    client, db_path = env
    other = os.path.join(os.path.dirname(db_path), "other.sqlite")
    conn = sqlite3.connect(other)
    conn.execute("CREATE TABLE notes (id INTEGER)")
    conn.commit()
    conn.close()
    with open(other, "rb") as fh:
        resp = _upload(client, fh.read())
    assert b"not a Bills Online database" in resp.data


def test_restore_adds_columns_missing_from_old_backup(env):
    """A backup from before `archived` and `notes` existed works right after restore."""
    client, db_path = env
    bill_id = _new_month(client)
    old = os.path.join(os.path.dirname(db_path), "old.sqlite")
    src, dst = sqlite3.connect(db_path), sqlite3.connect(old)
    src.backup(dst)
    src.close()
    dst.execute("ALTER TABLE monthly_bills DROP COLUMN archived")
    dst.execute("ALTER TABLE component_adjustments DROP COLUMN notes")
    dst.execute("DROP TABLE photos")
    dst.commit()
    dst.close()
    with open(old, "rb") as fh:
        resp = _upload(client, fh.read())
    assert b"schema updated" in resp.data
    assert client.get(f"/months/{bill_id}").status_code == 200
    assert client.post(f"/months/{bill_id}/archive").status_code == 302
    assert db.session.get(MonthlyBill, bill_id).archived is True


# ── frontend-facing behavior ────────────────────────────────────────────────

def test_confirm_text_cannot_break_out_of_the_handler(env):
    """Names go into a data attribute, never into inline JavaScript."""
    client, _ = env
    ParticipantRepository().update(1, "O'Brien');alert(1);//")
    bill_id = _new_month(client)
    for url in (f"/months/{bill_id}", "/settings/", "/participants/"):
        html = client.get(url).get_data(as_text=True)
        assert "confirm(this.dataset.confirm)" in html
        assert "confirm('" not in html.replace("confirm('Remove the meter photo?')", "")


def test_blank_current_reading_is_left_unset(env):
    client, _ = env
    bill_id = _new_month(client)
    client.post(f"/months/{bill_id}/readings", data={
        "current_1": "120", "previous_1": "100", "current_2": "", "previous_2": "50"})
    assert [r.participant_id for r in MeterReading.query.all()] == [1]


def test_amount_split_shares_must_add_up(env):
    client, _ = env
    bill_id = _new_month(client)
    comp = BillComponent.query.filter_by(name="Electricity").one()
    bad = {"split_method": "amount", "dist_1": "50", "dist_2": "50"}
    resp = client.post(f"/months/{bill_id}/components/{comp.id}", data=bad, follow_redirects=True)
    assert b"Custom amounts must add up" in resp.data
    db.session.expire_all()
    assert db.session.get(BillComponent, comp.id).split_method == "usage"

    good = {"split_method": "amount", "dist_1": "400", "dist_2": "300", "dist_3": "200"}
    client.post(f"/months/{bill_id}/components/{comp.id}", data=good)
    contribs, _ = _contribs(bill_id)
    assert [contribs[n]["Electricity"] for n in ("Ana", "Ben", "Cy")] == [400.0, 300.0, 200.0]


def test_settings_shows_each_flash_once(env):
    client, _ = env
    html = client.post("/participants/", data={"name": "", "next": "/settings/"},
                       follow_redirects=True).get_data(as_text=True)
    assert html.count("Name is required") == 1


def test_month_form_errors_name_the_problem(env):
    client, _ = env
    _new_month(client, month=5)
    resp = client.post("/months/", data={"year": 2025, "month": 5, "electricity_amount": "1",
                                         "water_amount": "0", "internet_amount": "0"},
                       follow_redirects=True)
    assert b"already exists" in resp.data


def test_static_urls_carry_the_app_version(env):
    from app import get_version
    client, _ = env
    assert f"/static/style.css?v={get_version()}" in client.get("/").get_data(as_text=True)
    assert f"js/pwa.js?v={get_version()}" in client.get("/sw.js").get_data(as_text=True)


# ── round 2: a component is always charged in full ──────────────────────────

AMOUNT_SPLIT = {"split_method": "amount", "dist_1": "300", "dist_2": "300", "dist_3": "300"}


def _electricity_total(bill_id):
    contribs, _ = _contribs(bill_id)
    return round(sum(c["Electricity"] for c in contribs.values()), 2), contribs


def test_amount_split_without_shares_falls_back_to_equal(env):
    client, _ = env
    bill_id = _new_month(client)
    client.post(f"/months/{bill_id}/components/", data={
        "component_name": "Gas", "component_amount": "300", "component_split_method": "amount"})
    contribs, _ = _contribs(bill_id)
    assert [contribs[n]["Gas"] for n in ("Ana", "Ben", "Cy")] == [100.0, 100.0, 100.0]


def test_stale_amount_shares_scale_to_the_bill_total(env):
    client, _ = env
    bill_id = _new_month(client)
    comp = BillComponent.query.filter_by(name="Electricity").one()
    client.post(f"/months/{bill_id}/components/{comp.id}", data=AMOUNT_SPLIT)

    # bill total edited on the month form: shares keep their proportions
    client.post(f"/months/{bill_id}", data={"year": 2025, "month": 1, "electricity_amount": "1200",
                                            "water_amount": "0", "internet_amount": "0"})
    total, contribs = _electricity_total(bill_id)
    assert total == 1200.0 and contribs["Ana"]["Electricity"] == 400.0

    # a member with a fixed share is unlinked: the others absorb it
    client.post(f"/months/{bill_id}/participants/3/delete")
    total, contribs = _electricity_total(bill_id)
    assert total == 1200.0 and contribs == {"Ana": {"Electricity": 600.0}, "Ben": {"Electricity": 600.0}}


def test_amount_rule_still_moves_whole_share_after_bill_changes(env):
    client, _ = env
    bill_id = _new_month(client)
    client.post(f"/months/{bill_id}/participants/3/delete")
    client.post(f"/months/{bill_id}/readings", data={"current_1": "100", "previous_1": "0",
                                                     "current_2": "0", "previous_2": "0"})
    comp = BillComponent.query.filter_by(name="Electricity").one()
    resp = client.post(f"/months/{bill_id}/adjustments/", data={
        f"mode_comp_{comp.id}_1": "amount", f"redis_comp_{comp.id}_1_2": "900"}, follow_redirects=True)
    assert b"must sum to" not in resp.data
    client.post(f"/months/{bill_id}/components/{comp.id}", data={"amount": "1500"})
    total, contribs = _electricity_total(bill_id)
    assert total == 1500.0
    assert contribs == {"Ana": {"Electricity": 0.0}, "Ben": {"Electricity": 1500.0}}


def test_zeroed_share_with_nobody_to_take_it_stays_with_owner():
    from types import SimpleNamespace as NS
    from app.services.bill_calculator import BillCalculator
    comp = NS(id=1, name="Rent", amount=100.0, split_method="equal", distribution=None, position=0)
    adjs = [NS(component_id=1, participant_id=pid, zero=True, redis_rule=None) for pid in (1, 2)]
    out = BillCalculator()._apply_component_adjustments_dynamic(
        comp, {1: 50.0, 2: 50.0}, {a.participant_id: a for a in adjs})
    assert out == {1: 50.0, 2: 50.0}


def test_rounding_difference_lands_on_a_target_with_no_base_share(env):
    """A one-centavo rounding gap must not vanish when the only payers are rule targets."""
    from types import SimpleNamespace as NS
    from app.services.bill_calculator import BillCalculator
    comp = NS(id=1, name="E", amount=100.0, split_method="usage", distribution=None, position=0)
    rule = {"mode": "percent", "targets": {"2": 50, "3": 50}}
    adj = NS(component_id=1, participant_id=1, zero=True, redis_rule=rule)
    out = BillCalculator()._apply_component_adjustments_dynamic(
        comp, {1: 100.01, 2: 0.0, 3: 0.0}, {1: adj})
    assert round(sum(out.values()), 2) == 100.01


# ── round 2: membership, ids, restore paths ─────────────────────────────────

def test_last_member_cannot_be_unlinked(env):
    client, _ = env
    bill_id = _new_month(client, selected_participants=["1"])
    resp = client.post(f"/months/{bill_id}/participants/1/delete", follow_redirects=True)
    assert b"needs at least one participant" in resp.data
    assert MonthParticipant.query.filter_by(month_id=bill_id).count() == 1


def test_viewing_archived_month_without_members_writes_nothing(env):
    client, _ = env
    bill_id = _new_month(client)
    MonthParticipant.query.delete()
    db.session.commit()
    client.post(f"/months/{bill_id}/archive")
    assert client.get(f"/months/{bill_id}").status_code == 200
    assert client.get(f"/months/{bill_id}/export.pdf").status_code == 200
    assert MonthParticipant.query.count() == 0


@pytest.mark.parametrize("method,url,data", [
    ("get", "/months/99999999999999999999999", None),
    ("get", "/months/99999999999999999999999/export.pdf", None),
    ("post", "/participants/99999999999999999999999/delete", {}),
    ("get", "/admin?page=99999999999999999999999", None),
    ("get", "/months/archived?page=99999999999999999999999", None),
])
def test_huge_ids_and_pages_do_not_crash(env, method, url, data):
    client, _ = env
    assert getattr(client, method)(url, data=data).status_code in (200, 302, 404)


@pytest.mark.parametrize("extra", [
    {"selected_participants": ["\u00b2"]},
    {"comp_name[]": ["X"], "comp_amount[]": ["1"], "comp_position[]": ["9" * 30]},
    {"electricity_amount": "sNaN"},
])
def test_month_creation_survives_hostile_fields(env, extra):
    client, _ = env
    data = {"year": 2025, "month": 7, "electricity_amount": "10", "water_amount": "0", "internet_amount": "0"}
    data.update(extra)
    assert client.post("/months/", data=data).status_code == 302


def test_component_position_is_clamped(env):
    client, _ = env
    bill_id = _new_month(client)
    resp = client.post(f"/months/{bill_id}/components/", data={
        "component_name": "X", "component_amount": "1", "component_position": "9" * 30})
    assert resp.status_code == 302
    assert BillComponent.query.filter_by(name="X").one().position == 1_000_000


def test_meter_photo_url_changes_when_photo_is_replaced(env):
    client, _ = env
    bill_id = _new_month(client)
    db.session.add(Photo(month_id=bill_id, kind="reading", ref_id=0, data=b"x", width=1, height=1, size_bytes=1))
    db.session.commit()
    photo_id = Photo.query.one().id
    assert f"/months/{bill_id}/reading-photo?v={photo_id}" in client.get(f"/months/{bill_id}").get_data(as_text=True)


def test_backup_download_is_a_complete_sqlite_database(env):
    client, db_path = env
    _new_month(client)
    resp = client.get("/settings/database")
    assert resp.status_code == 200 and resp.data.startswith(b"SQLite format 3\x00")
    copy = os.path.join(os.path.dirname(db_path), "copy.sqlite")
    with open(copy, "wb") as fh:
        fh.write(resp.data)
    conn = sqlite3.connect(copy)
    assert conn.execute("SELECT COUNT(*) FROM monthly_bills").fetchone()[0] == 1
    conn.close()
    # and it restores
    assert b"schema updated" in _upload(client, resp.data).data


def test_in_memory_database_has_nothing_to_download():
    from app.routes.settings import _sqlite_path
    cfg = Config()
    cfg.SQLALCHEMY_DATABASE_URI = "sqlite://"
    app = create_app(cfg)
    with app.app_context():
        assert _sqlite_path() is None
        assert app.test_client().get("/settings/database").status_code == 302


def test_backup_path_comes_from_the_engine_for_relative_uris(tmp_path):
    """Flask-SQLAlchemy resolves a relative sqlite path against the instance
    folder; backup/restore must use that file, not one derived from the URI."""
    from flask import Flask
    from app.routes.settings import _sqlite_path
    app = Flask("relative_uri_probe", instance_path=str(tmp_path))
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///rel.db"
    from flask_sqlalchemy import SQLAlchemy
    probe_db = SQLAlchemy(app)
    with app.app_context():
        import app.routes.settings as settings_module
        original = settings_module.db
        settings_module.db = probe_db
        try:
            assert _sqlite_path() == str(tmp_path / "rel.db")
        finally:
            settings_module.db = original


def test_suite_default_database_is_a_throwaway_file():
    assert "billsonline-tests-" in Config().SQLALCHEMY_DATABASE_URI


# ── round 3 ─────────────────────────────────────────────────────────────────

def test_absurdly_long_ids_in_form_fields_do_not_crash(env):
    client, _ = env
    bill_id = _new_month(client)
    big = "9" * 5000
    comp = BillComponent.query.filter_by(name="Electricity").one()
    for url, data in [
        (f"/months/{bill_id}/readings", {f"current_{big}": "1"}),
        (f"/months/{bill_id}/components/{comp.id}", {f"dist_{big}": "1"}),
        (f"/months/{bill_id}/participants", {"participant_id": big}),
        ("/months/", {"year": 2025, "month": 9, "electricity_amount": "1", "water_amount": "0",
                      "internet_amount": "0", "selected_participants": [big]}),
    ]:
        assert client.post(url, data=data).status_code == 302


def test_sole_member_of_a_month_cannot_be_deleted(env):
    client, _ = env
    bill_id = _new_month(client, selected_participants=["1"])
    resp = client.post("/participants/1/delete", follow_redirects=True)
    assert b"only participant of January 2025" in resp.data
    assert db.session.get(Participant, 1) is not None
    client.get(f"/months/{bill_id}")
    assert [m.participant_id for m in MonthParticipant.query.filter_by(month_id=bill_id)] == [1]


def test_percentage_split_without_percents_is_split_equally(env):
    client, _ = env
    bill_id = _new_month(client)
    client.post(f"/months/{bill_id}/components/", data={
        "component_name": "Gas", "component_amount": "300", "component_split_method": "percentage"})
    contribs, _ = _contribs(bill_id)
    assert [contribs[n]["Gas"] for n in ("Ana", "Ben", "Cy")] == [100.0, 100.0, 100.0]


def test_startup_cleanup_drops_deleted_people_from_rules_and_shares(env):
    """Databases written before deletes cleaned up can still name deleted ids."""
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    rent.distribution = {"1": 50, "2": 30, "3": 20, "77": 10}
    db.session.add(ComponentAdjustment(month_id=bill_id, component_id=rent.id, participant_id=1,
                                       zero=True, redis_rule={"mode": "percent", "targets": {"2": 50, "77": 50}}))
    db.session.commit()
    assert purge_orphan_rows() == 2
    db.session.expire_all()
    assert "77" not in db.session.get(BillComponent, rent.id).distribution
    adj = ComponentAdjustment.query.filter_by(component_id=rent.id, participant_id=1).one()
    assert adj.redis_rule == {"mode": "percent", "targets": {"2": 50}}


def test_custom_shares_can_be_cleared(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    client.post(f"/months/{bill_id}/components/{rent.id}", data={"dist_1": "", "dist_2": "", "dist_3": ""})
    db.session.expire_all()
    assert not db.session.get(BillComponent, rent.id).distribution


def test_archived_summary_amounts_match_what_targets_receive(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    # a rule whose other target is gone: Ben receives all of Ana's 500
    ComponentAdjustmentRepository().upsert(
        bill_id, rent.id, 1, True, {"mode": "percent", "targets": {"2": 50}})
    client.post(f"/months/{bill_id}/archive")
    html = client.get(f"/months/{bill_id}").get_data(as_text=True)
    assert "Ben: 50.00% (₱500.00)" in html
    contribs, _ = _contribs(bill_id)
    assert contribs["Ben"]["Rent"] == 800.0


@pytest.mark.parametrize("amount,people,expected_total", [(0.01, 3, 0.01), (0.02, 4, 0.02), (100.0, 3, 100.0)])
def test_tiny_amounts_still_add_up(amount, people, expected_total):
    from types import SimpleNamespace as NS
    from app.services.bill_calculator import BillCalculator
    members = [Participant(id=i, name=f"P{i}") for i in range(1, people + 1)]
    comp = NS(id=1, name="X", amount=amount, split_method="equal", distribution=None, position=0)
    out = BillCalculator().compute_contributions_dynamic(NS(), [comp], [], members)
    values = [c.components["X"] for c in out]
    assert round(sum(values), 2) == expected_total and min(values) >= 0


# ── round 4 ─────────────────────────────────────────────────────────────────

def test_rule_rows_of_non_members_cannot_divert_money(env):
    """Older versions kept an unlinked person's rules; they must be inert and get purged."""
    client, _ = env
    bill_id = _new_month(client)
    _readings(client, bill_id)
    comp = BillComponent.query.filter_by(name="Electricity").one()
    MonthParticipant.query.filter_by(month_id=bill_id, participant_id=3).delete()  # unlink, old style
    db.session.add(ComponentAdjustment(month_id=bill_id, component_id=comp.id, participant_id=3, zero=True))
    db.session.add(ComponentAdjustment(month_id=bill_id, component_id=comp.id, participant_id=1, zero=True,
                                       redis_rule={"mode": "percent", "targets": {"3": 100}}))
    db.session.commit()
    total, contribs = _electricity_total(bill_id)
    assert total == 900.0 and contribs == {"Ana": {"Electricity": 0.0}, "Ben": {"Electricity": 900.0}}

    assert purge_orphan_rows() == 1
    assert ComponentAdjustment.query.filter_by(participant_id=3).count() == 0


def test_money_is_stored_in_centavos(env):
    client, _ = env
    bill_id = _new_month(client)
    comp = BillComponent.query.filter_by(name="Electricity").one()
    client.post(f"/months/{bill_id}/components/{comp.id}", data={
        "amount": "0.05", "split_method": "amount", "dist_1": "0.054", "dist_2": "", "dist_3": ""})
    total, _ = _electricity_total(bill_id)
    assert total == 0.05


def test_shares_of_unlinked_member_survive_a_component_save(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    client.post(f"/months/{bill_id}/participants/3/delete")
    client.post(f"/months/{bill_id}/components/{rent.id}", data={"dist_1": "60", "dist_2": "40"})
    db.session.expire_all()
    assert db.session.get(BillComponent, rent.id).distribution == {"1": 60.0, "2": 40.0, "3": 20.0}


def test_unparseable_share_rejects_the_save(env):
    client, _ = env
    bill_id = _new_month(client, **RENT_PCT)
    rent = BillComponent.query.filter_by(name="Rent").one()
    resp = client.post(f"/months/{bill_id}/components/{rent.id}",
                       data={"dist_1": "abc", "dist_2": "40", "dist_3": "20"}, follow_redirects=True)
    assert b"Custom shares must be non-negative numbers" in resp.data
    db.session.expire_all()
    assert db.session.get(BillComponent, rent.id).distribution["1"] == 50.0


def test_overlong_names_are_rejected(env):
    client, _ = env
    bill_id = _new_month(client)
    client.post("/participants/", data={"name": "x" * 81})
    client.post("/participants/1", data={"name": "y" * 81})
    client.post(f"/months/{bill_id}/components/", data={"component_name": "z" * 65, "component_amount": "1"})
    comp = BillComponent.query.filter_by(name="Electricity").one()
    client.post(f"/months/{bill_id}/components/{comp.id}", data={"name": "w" * 65})
    assert Participant.query.count() == 3 and db.session.get(Participant, 1).name == "Ana"
    assert [c.name for c in BillComponent.query.filter_by(month_id=bill_id)] == ["Electricity"]
