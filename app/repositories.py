from __future__ import annotations

import logging
from typing import Optional

from .extensions import db
from .models import (
    Participant, MonthlyBill, MeterReading,
    BillComponent, ComponentAdjustment, MonthParticipant, Photo
)


class ParticipantRepository:
    def add(self, name: str) -> Participant:
        p = Participant(name=name)
        db.session.add(p)
        db.session.commit()
        return p

    def list_all(self) -> list[Participant]:
        return Participant.query.order_by(Participant.name).all()

    def get(self, participant_id: int) -> Optional[Participant]:
        return db.session.get(Participant, participant_id)

    def update(self, participant_id: int, name: str) -> Participant:
        p = db.session.get(Participant, participant_id)
        if p is None:
            from flask import abort
            abort(404)
        p.name = name
        db.session.commit()
        return p

    def delete(self, participant_id: int) -> None:
        p = db.session.get(Participant, participant_id)
        if p is None:
            from flask import abort
            abort(404)
        # SQLite does not enforce the foreign keys and reuses the highest
        # rowid, so anything left pointing at this id would be inherited by
        # the next participant created. Remove every reference explicitly.
        MonthParticipant.query.filter_by(participant_id=participant_id).delete()
        ComponentAdjustment.query.filter_by(participant_id=participant_id).delete()
        _scrub_participant_references(participant_id)
        db.session.delete(p)
        db.session.commit()


class MonthlyBillRepository:
    def create(
        self,
        year: int,
        month: int,
        electricity_amount: float,
        water_amount: float,
        internet_amount: float
    ) -> MonthlyBill:
        bill = MonthlyBill(
            year=year,
            month=month,
            electricity_amount=electricity_amount,
            water_amount=water_amount,
            internet_amount=internet_amount,
        )
        db.session.add(bill)
        db.session.commit()
        return bill

    def list_all(self) -> list[MonthlyBill]:
        return (
            MonthlyBill.query.filter_by(archived=False)
            .order_by(MonthlyBill.year.desc(), MonthlyBill.month.desc())
            .all()
        )

    def list_all_including_archived(self) -> list[MonthlyBill]:
        """List all bills including archived ones, for reports."""
        return (
            MonthlyBill.query
            .order_by(MonthlyBill.year.desc(), MonthlyBill.month.desc())
            .all()
        )

    def get_latest(self, archived: bool = False) -> Optional[MonthlyBill]:
        return (
            MonthlyBill.query.filter_by(archived=archived)
            .order_by(MonthlyBill.year.desc(), MonthlyBill.month.desc())
            .first()
        )

    def list_paginated(self, page: int, per_page: int, archived: bool = False):
        return (
            MonthlyBill.query.filter_by(archived=archived)
            .order_by(MonthlyBill.year.desc(), MonthlyBill.month.desc())
            .paginate(page=page, per_page=per_page, error_out=False)
        )

    def get_by_id(self, bill_id: int) -> Optional[MonthlyBill]:
        return db.session.get(MonthlyBill, bill_id)

    def get_previous(self, year: int, month: int) -> Optional[MonthlyBill]:
        # naive previous month calculation
        if month == 1:
            prev_year, prev_month = (year - 1, 12)
        else:
            prev_year, prev_month = (year, month - 1)
        return MonthlyBill.query.filter_by(year=prev_year, month=prev_month).first()

    def find_by_year_month(self, year: int, month: int) -> Optional[MonthlyBill]:
        return MonthlyBill.query.filter_by(year=year, month=month).first()

    def update_amounts(self, bill_id: int, electricity: float, water: float, internet: float) -> MonthlyBill:
        bill = db.session.get(MonthlyBill, bill_id)
        if bill is None:
            from flask import abort
            abort(404)
        bill.electricity_amount = electricity
        bill.water_amount = water
        bill.internet_amount = internet
        db.session.commit()
        return bill

    def delete(self, bill_id: int) -> None:
        bill = db.session.get(MonthlyBill, bill_id)
        if bill is None:
            from flask import abort
            abort(404)
        # Components, readings and photos cascade through relationships;
        # membership and adjustment rows have none, so delete them here
        # (see ParticipantRepository.delete for why leftovers are harmful).
        MonthParticipant.query.filter_by(month_id=bill_id).delete()
        ComponentAdjustment.query.filter_by(month_id=bill_id).delete()
        db.session.delete(bill)
        db.session.commit()

    def set_archived(self, bill_id: int, archived: bool) -> MonthlyBill:
        bill = db.session.get(MonthlyBill, bill_id)
        if bill is None:
            from flask import abort
            abort(404)
        bill.archived = archived
        db.session.commit()
        return bill


class MeterReadingRepository:
    def upsert(
        self,
        month_id: int,
        participant_id: int,
        reading_current: float,
        reading_previous: float | None
    ) -> MeterReading:
        reading = MeterReading.query.filter_by(month_id=month_id, participant_id=participant_id).first()
        if reading is None:
            reading = MeterReading(month_id=month_id, participant_id=participant_id)
            db.session.add(reading)
        reading.reading_current = reading_current
        reading.reading_previous = reading_previous
        db.session.commit()
        return reading

    def list_for_month(self, month_id: int) -> list[MeterReading]:
        return MeterReading.query.filter_by(month_id=month_id).all()


class MonthParticipantRepository:
    def add(self, month_id: int, participant_id: int) -> MonthParticipant:
        mp = MonthParticipant.query.filter_by(month_id=month_id, participant_id=participant_id).first()
        if mp is None:
            mp = MonthParticipant(month_id=month_id, participant_id=participant_id)
            db.session.add(mp)
            db.session.commit()
        return mp

    def remove(self, month_id: int, participant_id: int) -> None:
        """Unlink a participant from a month, with their rules for that month.

        Their meter reading is kept (re-linking restores it); non-member
        readings are ignored by every calculation.
        """
        MonthParticipant.query.filter_by(month_id=month_id, participant_id=participant_id).delete()
        ComponentAdjustment.query.filter_by(month_id=month_id, participant_id=participant_id).delete()
        _scrub_participant_references(participant_id, month_id=month_id)
        db.session.commit()

    def list_for_month(self, month_id: int) -> list[MonthParticipant]:
        return MonthParticipant.query.filter_by(month_id=month_id).all()

    def months_where_sole_member(self, participant_id: int) -> list[MonthlyBill]:
        """Months whose only member is this participant, oldest first."""
        month_ids = [
            m.month_id for m in MonthParticipant.query.filter_by(participant_id=participant_id)
            if MonthParticipant.query.filter_by(month_id=m.month_id).count() == 1
        ]
        if not month_ids:
            return []
        return (
            MonthlyBill.query.filter(MonthlyBill.id.in_(month_ids))
            .order_by(MonthlyBill.year, MonthlyBill.month)
            .all()
        )


class BillComponentRepository:
    def list_for_month(self, month_id: int) -> list[BillComponent]:
        return (
            BillComponent.query.filter_by(month_id=month_id)
            .order_by(BillComponent.position.asc(), BillComponent.id.asc())
            .all()
        )

    def totals_by_month(self) -> dict[int, float]:
        """{month_id: sum of component amounts} for every month that has
        components, in one query."""
        rows = (
            db.session.query(BillComponent.month_id, db.func.sum(BillComponent.amount))
            .group_by(BillComponent.month_id)
            .all()
        )
        return {month_id: float(total or 0) for month_id, total in rows}

    def add(
        self,
        month_id: int,
        name: str,
        amount: float,
        split_method: str = "equal",
        position: int | None = None,
        distribution=None
    ) -> BillComponent:
        comp = BillComponent(
            month_id=month_id,
            name=name.strip(),
            amount=float(amount),
            split_method=split_method
        )
        if position is not None:
            comp.position = position
        if distribution is not None:
            comp.distribution = distribution
        db.session.add(comp)
        db.session.commit()
        return comp

    def update(
        self,
        component_id: int,
        name: str | None = None,
        amount: float | None = None,
        split_method: str | None = None,
        position: int | None = None,
        distribution=None
    ) -> BillComponent:
        comp = db.session.get(BillComponent, component_id)
        if comp is None:
            from flask import abort
            abort(404)
        if name is not None:
            comp.name = name.strip()
        if amount is not None:
            comp.amount = float(amount)
        if split_method is not None:
            comp.split_method = split_method
        if position is not None:
            comp.position = position
        if distribution is not None:
            comp.distribution = distribution
        db.session.commit()
        return comp

    def delete(self, component_id: int) -> None:
        comp = db.session.get(BillComponent, component_id)
        if comp is None:
            from flask import abort
            abort(404)
        # Adjustments and photos reference the component by bare id.
        ComponentAdjustment.query.filter_by(component_id=component_id).delete()
        Photo.query.filter_by(kind=Photo.KIND_COMPONENT, ref_id=component_id).delete()
        db.session.delete(comp)
        db.session.commit()


class ComponentAdjustmentRepository:
    def upsert(
        self,
        month_id: int,
        component_id: int,
        participant_id: int,
        zero: bool,
        redis_rule=None,
        notes: str = None
    ) -> ComponentAdjustment:
        adj = ComponentAdjustment.query.filter_by(
            month_id=month_id, component_id=component_id, participant_id=participant_id
        ).first()
        if adj is None:
            adj = ComponentAdjustment(
                month_id=month_id,
                component_id=component_id,
                participant_id=participant_id
            )
            db.session.add(adj)
        adj.zero = bool(zero)
        # Always set redis_rule; allow clearing by passing None
        adj.redis_rule = redis_rule
        # Set notes (can be None or empty string to clear)
        adj.notes = notes.strip() if notes else None
        db.session.commit()
        return adj

    def list_for_month(self, month_id: int) -> list[ComponentAdjustment]:
        return ComponentAdjustment.query.filter_by(month_id=month_id).all()

    def clear_for_month(self, month_id: int) -> None:
        ComponentAdjustment.query.filter_by(month_id=month_id).delete()
        db.session.commit()


class PhotoRepository:
    MAX_COMPONENT_PHOTOS = 2
    MAX_READING_PHOTOS = 1

    def get(self, photo_id: int) -> Optional[Photo]:
        return db.session.get(Photo, photo_id)

    def list_for(self, month_id: int, kind: str, ref_id: int) -> list[Photo]:
        return (
            Photo.query.filter_by(month_id=month_id, kind=kind, ref_id=ref_id)
            .order_by(Photo.position, Photo.id)
            .all()
        )

    def add(
        self,
        month_id: int,
        kind: str,
        ref_id: int,
        data: bytes,
        mime: str,
        width: int,
        height: int,
    ) -> Photo:
        existing = self.list_for(month_id, kind, ref_id)
        photo = Photo(
            month_id=month_id, kind=kind, ref_id=ref_id,
            position=(existing[-1].position + 1 if existing else 0),
            data=data, mime=mime, width=width, height=height, size_bytes=len(data),
        )
        db.session.add(photo)
        db.session.commit()
        return photo

    def replace_single(
        self,
        month_id: int,
        kind: str,
        ref_id: int,
        data: bytes,
        mime: str,
        width: int,
        height: int,
    ) -> Photo:
        """Upsert semantics for single-photo slots (meter reading photos)."""
        for old in self.list_for(month_id, kind, ref_id):
            db.session.delete(old)
        return self.add(month_id, kind, ref_id, data, mime, width, height)

    def delete(self, photo_id: int) -> bool:
        photo = self.get(photo_id)
        if photo is None:
            return False
        db.session.delete(photo)
        db.session.commit()
        return True

    def delete_for(self, month_id: int, kind: str, ref_id: int) -> None:
        Photo.query.filter_by(month_id=month_id, kind=kind, ref_id=ref_id).delete()
        db.session.commit()

    def delete_for_component(self, component_id: int) -> None:
        Photo.query.filter_by(kind=Photo.KIND_COMPONENT, ref_id=component_id).delete()
        db.session.commit()

    def ids_by_ref_for_month(self, month_id: int, kind: str) -> dict[int, list[int]]:
        """{ref_id: [photo_id, ...]} for a month/kind, without loading blobs."""
        rows = (
            db.session.query(Photo.ref_id, Photo.id)
            .filter_by(month_id=month_id, kind=kind)
            .order_by(Photo.position, Photo.id)
            .all()
        )
        out: dict[int, list[int]] = {}
        for ref_id, photo_id in rows:
            out.setdefault(ref_id, []).append(photo_id)
        return out

    def list_for_month(self, month_id: int) -> list[Photo]:
        return (
            Photo.query.filter_by(month_id=month_id)
            .order_by(Photo.kind, Photo.ref_id, Photo.position, Photo.id)
            .all()
        )


def _scrub_participant_references(participant_id: int, month_id: int | None = None) -> None:
    """Drop a participant from redistribution targets and custom shares.

    Covers every month, or only `month_id` when given. A rule left with no
    targets is cleared. Does not commit.
    """
    keys = (participant_id, str(participant_id))

    adj_query = ComponentAdjustment.query
    comp_query = BillComponent.query
    if month_id is not None:
        adj_query = adj_query.filter_by(month_id=month_id)
        comp_query = comp_query.filter_by(month_id=month_id)

    for adj in adj_query.all():
        rule = adj.redis_rule
        if not isinstance(rule, dict):
            continue
        targets = rule.get("targets") or {}
        if not any(k in targets for k in keys):
            continue
        kept = {k: v for k, v in targets.items() if k not in keys}
        if kept:
            adj.redis_rule = {**rule, "targets": kept}
        else:
            adj.redis_rule = None
            adj.zero = False

    if month_id is not None:
        # Custom shares survive an unlink so that re-linking restores them;
        # the calculator only reads members' entries.
        return
    for comp in comp_query.all():
        dist = comp.distribution
        if isinstance(dist, dict) and any(k in dist for k in keys):
            comp.distribution = {k: v for k, v in dist.items() if k not in keys} or None


def _scrub_unknown_participant_references() -> int:
    """Drop ids of people who no longer exist from rule targets and custom
    shares. Returns how many rows were changed. Does not commit."""
    known = {str(pid) for (pid,) in db.session.query(Participant.id).all()}
    changed = 0
    for adj in ComponentAdjustment.query.filter(ComponentAdjustment.redis_rule.isnot(None)).all():
        rule = adj.redis_rule
        targets = rule.get("targets") if isinstance(rule, dict) else None
        if not isinstance(targets, dict) or all(str(k) in known for k in targets):
            continue
        kept = {k: v for k, v in targets.items() if str(k) in known}
        if kept:
            adj.redis_rule = {**rule, "targets": kept}
        else:
            adj.redis_rule = None
            adj.zero = False
        changed += 1
    for comp in BillComponent.query.filter(BillComponent.distribution.isnot(None)).all():
        dist = comp.distribution
        if not isinstance(dist, dict) or all(str(k) in known for k in dist):
            continue
        comp.distribution = {k: v for k, v in dist.items() if str(k) in known} or None
        changed += 1
    return changed


def purge_orphan_rows() -> int:
    """Delete rows whose month, participant or component no longer exists.

    Older versions left these behind on delete. Because SQLite reuses ids,
    an orphan can silently attach itself to a newly created month, person
    or component. Also drops ids of deleted people from redistribution
    targets and custom shares. Runs at startup and after a restore. Returns
    the number of rows removed or cleaned.
    """
    months = db.session.query(MonthlyBill.id)
    people = db.session.query(Participant.id)
    comps = db.session.query(BillComponent.id)
    removed = 0
    removed += MonthParticipant.query.filter(
        MonthParticipant.month_id.not_in(months) | MonthParticipant.participant_id.not_in(people)
    ).delete(synchronize_session=False)
    removed += MeterReading.query.filter(
        MeterReading.month_id.not_in(months) | MeterReading.participant_id.not_in(people)
    ).delete(synchronize_session=False)
    removed += BillComponent.query.filter(
        BillComponent.month_id.not_in(months)
    ).delete(synchronize_session=False)
    removed += ComponentAdjustment.query.filter(
        ComponentAdjustment.month_id.not_in(months)
        | ComponentAdjustment.participant_id.not_in(people)
        | ComponentAdjustment.component_id.not_in(comps)
    ).delete(synchronize_session=False)
    removed += Photo.query.filter(
        Photo.month_id.not_in(months)
        | ((Photo.kind == Photo.KIND_COMPONENT) & Photo.ref_id.not_in(comps))
    ).delete(synchronize_session=False)
    # Rules of people who are no longer members of a month that tracks
    # membership (older versions kept them when a participant was unlinked).
    tracked_months = db.session.query(MonthParticipant.month_id).distinct()
    stale = [
        adj.id for adj in ComponentAdjustment.query.filter(
            ComponentAdjustment.month_id.in_(tracked_months)
        ).all()
        if MonthParticipant.query.filter_by(
            month_id=adj.month_id, participant_id=adj.participant_id
        ).first() is None
    ]
    if stale:
        removed += ComponentAdjustment.query.filter(
            ComponentAdjustment.id.in_(stale)
        ).delete(synchronize_session=False)
    removed += _scrub_unknown_participant_references()
    db.session.commit()
    return removed


def migrate_component_images_to_photos() -> None:
    """One-time copy of the legacy component_images table into photos.

    Runs at startup and after a database restore, so backups taken while
    the old single-photo table existed keep their photos. Drops the legacy
    table once copied.
    """
    from sqlalchemy import inspect as sa_inspect, text

    try:
        if "component_images" not in sa_inspect(db.engine).get_table_names():
            return
        rows = db.session.execute(text(
            "SELECT component_id, mime, data, width, height FROM component_images"
        )).fetchall()
        for component_id, mime, data, width, height in rows:
            comp = db.session.get(BillComponent, component_id)
            if comp is None:
                continue
            already = Photo.query.filter_by(
                kind=Photo.KIND_COMPONENT, ref_id=component_id
            ).first()
            if already is not None:
                continue
            db.session.add(Photo(
                month_id=comp.month_id, kind=Photo.KIND_COMPONENT, ref_id=component_id,
                position=0, mime=mime, data=data, width=width, height=height,
                size_bytes=len(data),
            ))
        db.session.commit()
        db.session.execute(text("DROP TABLE component_images"))
        db.session.commit()
    except Exception:  # pylint: disable=broad-except
        db.session.rollback()
        logging.getLogger(__name__).exception("Legacy component_images migration failed")
