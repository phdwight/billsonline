"""Home routes - single responsibility: handle home/index pages."""
from __future__ import annotations

from datetime import date

from flask import Blueprint, render_template, request

from ..repositories import (
    BillComponentRepository,
    MeterReadingRepository,
    MonthlyBillRepository,
    MonthParticipantRepository,
)
from ._parsing import parse_page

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


def _select_year(raw: str | None, years: list[int], today: date) -> int | None:
    """Which year the home page shows. None means every year.

    ?year=all shows everything and ?year=<n> that year. With no (or an
    unusable) parameter the current year is shown; if it has no months yet,
    the most recent year that does, so the page is not empty every January.
    """
    if raw is not None:
        text = raw.strip().lower()
        if text == "all":
            return None
        # Length check first: int() refuses absurdly long digit strings.
        if len(text) <= 4 and text.isascii() and text.isdigit() and int(text) in years:
            return int(text)
    if today.year in years:
        return today.year
    return years[0] if years else None


def home_year_param(bill_year: int) -> int | None:
    """`year` value for a link from a month back to the home page.

    None when the month's year is the one home shows by default, so the link
    is plain "/": that is the URL the nav link and the PWA start URL use, so
    it is the one the service worker is most likely to have cached for
    offline use. Otherwise the month's year, so the page
    the user lands on actually contains the month.
    """
    years = sorted({b.year for b in _get_bill_repo().list_all_including_archived()}, reverse=True)
    return None if _select_year(None, years, date.today()) == bill_year else bill_year


@bp.get("/")
def index():
    """Home page: billing periods as cards, grouped by year with a year filter."""
    bill_repo = _get_bill_repo()
    component_repo = _get_component_repo()
    month_part_repo = _get_month_part_repo()
    reading_repo = _get_reading_repo()

    all_bills = bill_repo.list_all_including_archived()  # newest first

    # Per-year month count and total over ALL of the year's months, so the
    # headings stay true when a year is split across pages in the "All" view.
    component_totals = component_repo.totals_by_month()
    counts: dict[int, int] = {}
    year_totals: dict[int, float] = {}
    for bill in all_bills:
        counts[bill.year] = counts.get(bill.year, 0) + 1
        if bill.id in component_totals:
            month_total = component_totals[bill.id]
        else:
            month_total = _grand_total(bill, [])
        year_totals[bill.year] = year_totals.get(bill.year, 0.0) + month_total
    years = sorted(counts, reverse=True)

    selected_year = _select_year(request.args.get("year"), years, date.today())
    bills = [b for b in all_bills if selected_year is None or b.year == selected_year]

    page = parse_page(request.args)
    total_pages = max(1, (len(bills) + PER_PAGE - 1) // PER_PAGE)
    page = min(page, total_pages)
    page_bills = bills[(page - 1) * PER_PAGE: page * PER_PAGE]

    # One group per year, in the order the months are listed (newest first).
    groups: list[dict] = []
    for bill in page_bills:
        components = component_repo.list_for_month(bill.id)
        members = month_part_repo.list_for_month(bill.id)
        readings = reading_repo.list_for_month(bill.id)
        total_usage, has_readings = _month_usage(readings, members)
        card = {
            "bill": bill,
            "label": f"{MONTH_NAMES[bill.month - 1]} {bill.year}",
            "total": _grand_total(bill, components),
            "participant_count": len(members),
            "component_count": len(components),
            "total_usage": total_usage,
            "has_readings": has_readings,
        }
        if not groups or groups[-1]["year"] != bill.year:
            groups.append({
                "year": bill.year,
                "cards": [],
                "count": counts[bill.year],
                "total": year_totals[bill.year],
            })
        groups[-1]["cards"].append(card)

    return render_template(
        "index.html",
        groups=groups,
        years=[{"year": y, "count": counts[y]} for y in years],
        selected_year=selected_year,
        year_param=("all" if selected_year is None else selected_year),
        total_count=len(all_bills),
        page=page,
        total_pages=total_pages,
    )
