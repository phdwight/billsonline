"""Home routes - single responsibility: handle home/index pages."""
from __future__ import annotations

from flask import Blueprint, render_template, request

from ..repositories import (
    BillComponentRepository,
    MeterReadingRepository,
    MonthlyBillRepository,
    MonthParticipantRepository,
)

bp = Blueprint("home", __name__)

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

PER_PAGE = 12


def _get_bill_repo() -> MonthlyBillRepository:
    """Factory function for dependency injection."""
    return MonthlyBillRepository()


def _get_component_repo() -> BillComponentRepository:
    """Factory function for dependency injection."""
    return BillComponentRepository()


def _get_month_part_repo() -> MonthParticipantRepository:
    """Factory function for dependency injection."""
    return MonthParticipantRepository()


def _get_reading_repo() -> MeterReadingRepository:
    """Factory function for dependency injection."""
    return MeterReadingRepository()


def _month_usage(readings, members) -> tuple[float, bool]:
    """Return (total_kwh, has_readings) for a month across its members."""
    member_ids = {m.participant_id for m in members}
    relevant = [r for r in readings if r.participant_id in member_ids] if member_ids else readings
    has_readings = any(r.reading_previous is not None for r in relevant)
    return sum(r.usage() for r in relevant), has_readings


def _grand_total(bill, components) -> float:
    """Grand total for a month: sum of components, else legacy amounts."""
    if components:
        return sum(float(c.amount or 0) for c in components)
    return (
        float(bill.electricity_amount or 0)
        + float(bill.water_amount or 0)
        + float(bill.internet_amount or 0)
    )


@bp.get("/")
def index():
    """Home page: billing periods as a card grid (Industry redesign)."""
    bill_repo = _get_bill_repo()
    component_repo = _get_component_repo()
    month_part_repo = _get_month_part_repo()
    reading_repo = _get_reading_repo()

    bills = bill_repo.list_all_including_archived()

    try:
        page = max(1, int(request.args.get("page", 1) or 1))
    except ValueError:
        page = 1
    total_pages = max(1, (len(bills) + PER_PAGE - 1) // PER_PAGE)
    page = min(page, total_pages)
    page_bills = bills[(page - 1) * PER_PAGE: page * PER_PAGE]

    cards = []
    for bill in page_bills:
        components = component_repo.list_for_month(bill.id)
        members = month_part_repo.list_for_month(bill.id)
        readings = reading_repo.list_for_month(bill.id)
        total_usage, has_readings = _month_usage(readings, members)
        cards.append({
            "bill": bill,
            "label": f"{MONTH_NAMES[bill.month - 1]} {bill.year}",
            "total": _grand_total(bill, components),
            "participant_count": len(members),
            "component_count": len(components),
            "total_usage": total_usage,
            "has_readings": has_readings,
        })

    return render_template(
        "index.html",
        cards=cards,
        page=page,
        total_pages=total_pages,
    )
