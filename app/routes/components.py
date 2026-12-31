"""Components routes - single responsibility: component CRUD operations."""
from __future__ import annotations

from flask import Blueprint, Response, abort, request, redirect, url_for, flash
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import BillComponent
from ..repositories import (
    MonthlyBillRepository,
    BillComponentRepository,
    MonthParticipantRepository,
    PhotoRepository,
)
from ..services.bill_calculator import VALID_SPLIT_METHODS
from ..services.image_service import ImageError, compress_image
from ..services.month_service import MonthService
from ._parsing import parse_money, parse_id, parse_position

# Matches BillComponent.name; SQLite itself does not enforce the length.
MAX_COMPONENT_NAME = 64

bp = Blueprint("components", __name__, url_prefix="/months/<int:bill_id>/components")


def _get_bill_repo() -> MonthlyBillRepository:
    """Factory function for dependency injection."""
    return MonthlyBillRepository()


def _get_component_repo() -> BillComponentRepository:
    """Factory function for dependency injection."""
    return BillComponentRepository()


def _get_month_service() -> MonthService:
    """Factory function for dependency injection."""
    return MonthService()


@bp.post("/")
def create(bill_id: int):
    """POST /months/<id>/components - Create a new component for a month."""
    bill_repo = _get_bill_repo()
    component_repo = _get_component_repo()

    bill = bill_repo.get_by_id(bill_id)
    if not bill:
        flash("Month not found", "error")
        return redirect(url_for("home.index"))
    if bill.archived:
        flash("This month is archived. Unarchive to make changes.", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    name = (request.form.get("component_name") or "").strip()
    split = request.form.get("component_split_method") or "equal"
    amount = parse_money(request.form.get("component_amount") or 0)
    position = parse_position(request.form.get("component_position")) or 0

    if not name:
        flash("Component name is required", "error")
        return redirect(url_for("months.show", bill_id=bill.id))
    if len(name) > MAX_COMPONENT_NAME:
        flash(f"Component name is too long (max {MAX_COMPONENT_NAME} characters)", "error")
        return redirect(url_for("months.show", bill_id=bill.id))
    if split not in VALID_SPLIT_METHODS:
        flash(f"Split method must be one of {', '.join(VALID_SPLIT_METHODS)}", "error")
        return redirect(url_for("months.show", bill_id=bill.id))
    if amount is None:
        flash("Amount must be a non-negative number", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    try:
        component_repo.add(bill.id, name=name, amount=amount, split_method=split, position=position)
    except IntegrityError:
        db.session.rollback()
        flash("A component with that name already exists for this month.", "error")
    else:
        flash("Component added", "info")
    return redirect(url_for("months.show", bill_id=bill.id))


@bp.post("/<int:component_id>")
def update(bill_id: int, component_id: int):
    """POST /months/<id>/components/<cid> - Update a component (PUT emulation)."""
    bill_repo = _get_bill_repo()
    component_repo = _get_component_repo()

    bill = bill_repo.get_by_id(bill_id)
    if not bill:
        flash("Month not found", "error")
        return redirect(url_for("home.index"))
    if bill.archived:
        flash("This month is archived. Unarchive to make changes.", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    component = db.session.get(BillComponent, component_id)
    if component is None or component.month_id != bill.id:
        flash("Component not found", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    name = (request.form.get("name") or "").strip()
    split = request.form.get("split_method") or None
    amount = request.form.get("amount")
    position = request.form.get("position")
    amt_f = None
    pos_i = None

    if len(name) > MAX_COMPONENT_NAME:
        flash(f"Component name is too long (max {MAX_COMPONENT_NAME} characters)", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    if amount is not None and amount != "":
        amt_f = parse_money(amount)
        if amt_f is None:
            flash("Amount must be a non-negative number", "error")
            return redirect(url_for("months.show", bill_id=bill.id))

    if position is not None and position != "":
        pos_i = parse_position(position)
        if pos_i is None:
            flash("Position must be an integer", "error")
            return redirect(url_for("months.show", bill_id=bill.id))

    if split and split not in VALID_SPLIT_METHODS:
        flash(f"Split method must be one of {', '.join(VALID_SPLIT_METHODS)}", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    # Optional per-participant shares for 'percentage'/'amount' splits (dist_<pid> fields)
    distribution = {}
    has_share_fields = False
    for key, value in request.form.items():
        if not key.startswith("dist_"):
            continue
        has_share_fields = True
        if value == "":
            continue
        suffix = key.split("_", 1)[1]
        share = parse_money(value)
        if parse_id(suffix) is None:
            continue
        if share is None:
            flash("Custom shares must be non-negative numbers. Nothing was saved.", "error")
            return redirect(url_for("months.show", bill_id=bill.id))
        distribution[str(int(suffix))] = share

    # Fixed-amount shares are charged as entered, so they must add up to the
    # bill; otherwise the per-person rows would not sum to the component total.
    new_method = split or component.split_method
    member_ids = {str(m.participant_id) for m in MonthParticipantRepository().list_for_month(bill.id)}
    if has_share_fields and member_ids:
        # The form only has inputs for members. Keep the stored shares of
        # people currently unlinked, so re-linking them restores their share.
        for key, value in (component.distribution or {}).items():
            if str(key) not in member_ids:
                distribution.setdefault(str(key), value)
    if new_method == 'amount':
        new_amount = amt_f if amt_f is not None else float(component.amount or 0)
        shares = distribution if has_share_fields else (component.distribution or {})
        shares_total = sum(
            float(v or 0) for k, v in shares.items() if not member_ids or str(k) in member_ids
        )
        if shares_total > 0 and abs(shares_total - new_amount) > 0.01:
            flash(
                f"Custom amounts must add up to the bill total "
                f"(₱{shares_total:,.2f} of ₱{new_amount:,.2f}). Nothing was saved.",
                "error",
            )
            return redirect(url_for("months.show", bill_id=bill.id))

    try:
        component_repo.update(
            component_id,
            name=name or None,
            amount=amt_f,
            split_method=split,
            position=pos_i,
            # Share fields present but all blank means "clear the shares".
            distribution=(distribution if has_share_fields else None),
        )
    except IntegrityError:
        db.session.rollback()
        flash("Component name already exists for this month.", "error")
    else:
        flash("Component updated", "info")
    return redirect(url_for("months.show", bill_id=bill.id))


@bp.post("/<int:component_id>/delete")
def delete(bill_id: int, component_id: int):
    """POST /months/<id>/components/<cid>/delete - Delete a component (DELETE emulation)."""
    bill_repo = _get_bill_repo()
    component_repo = _get_component_repo()

    bill = bill_repo.get_by_id(bill_id)
    if not bill:
        flash("Month not found", "error")
        return redirect(url_for("home.index"))
    if bill.archived:
        flash("This month is archived. Unarchive to make changes.", "error")
        return redirect(url_for("months.show", bill_id=bill.id))
    component = db.session.get(BillComponent, component_id)
    if component is None or component.month_id != bill.id:
        flash("Component not found", "error")
        return redirect(url_for("months.show", bill_id=bill.id))
    # The repository also removes the component's adjustments and photos.
    component_repo.delete(component_id)
    flash("Component deleted", "info")
    return redirect(url_for("months.show", bill_id=bill.id))


@bp.post("/convert-legacy")
def convert_legacy(bill_id: int):
    """POST /months/<id>/components/convert-legacy - Convert legacy amounts to components."""
    month_service = _get_month_service()
    success, message = month_service.convert_legacy_to_components(bill_id)

    if success:
        flash(message, "info")
    else:
        flash(message, "error")

    return redirect(url_for("months.show", bill_id=bill_id))


# =============================================================================
# COMPONENT BILL PHOTOS (up to 2 per component, optional)
# =============================================================================

def _get_photo_repo() -> PhotoRepository:
    """Factory function for dependency injection."""
    return PhotoRepository()


def _component_in_month(bill_id: int, component_id: int):
    """Return (bill, component) or None when either is missing/mismatched."""
    bill = _get_bill_repo().get_by_id(bill_id)
    if not bill:
        return None
    component = db.session.get(BillComponent, component_id)
    if not component or component.month_id != bill.id:
        return None
    return bill, component


def _uploaded_photo(files):
    """First non-empty uploaded file named 'photo' (grid/ledger may both submit one)."""
    for file in files.getlist("photo"):
        if file is not None and file.filename:
            return file
    return None


@bp.post("/<int:component_id>/photos")
def photo_upload(bill_id: int, component_id: int):
    """POST /months/<id>/components/<cid>/photos - Attach a bill photo (max 2)."""
    found = _component_in_month(bill_id, component_id)
    if not found:
        flash("Component not found", "error")
        return redirect(url_for("home.index"))
    bill, component = found
    if bill.archived:
        flash("This month is archived. Unarchive to make changes.", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    photo_repo = _get_photo_repo()
    if len(photo_repo.list_for(bill.id, "component", component.id)) >= PhotoRepository.MAX_COMPONENT_PHOTOS:
        flash(f"{component.name} already has {PhotoRepository.MAX_COMPONENT_PHOTOS} photos. Remove one first.", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    file = _uploaded_photo(request.files)
    if file is None:
        flash("Choose an image to upload", "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    try:
        data, width, height = compress_image(file.read())
    except ImageError as exc:
        flash(str(exc), "error")
        return redirect(url_for("months.show", bill_id=bill.id))

    photo_repo.add(bill.id, "component", component.id, data, "image/jpeg", width, height)
    flash(f"Photo attached to {component.name}", "info")
    return redirect(url_for("months.show", bill_id=bill.id))


@bp.get("/<int:component_id>/photos/<int:photo_id>")
def photo_view(bill_id: int, component_id: int, photo_id: int):
    """GET /months/<id>/components/<cid>/photos/<pid> - Serve a bill photo."""
    found = _component_in_month(bill_id, component_id)
    if not found:
        abort(404)
    photo = _get_photo_repo().get(photo_id)
    if photo is None or photo.kind != "component" or photo.ref_id != component_id:
        abort(404)
    return Response(
        photo.data,
        mimetype=photo.mime,
        headers={
            "Content-Length": str(photo.size_bytes),
            "Cache-Control": "private, max-age=3600",
        },
    )


@bp.post("/<int:component_id>/photos/<int:photo_id>/delete")
def photo_delete(bill_id: int, component_id: int, photo_id: int):
    """POST /months/<id>/components/<cid>/photos/<pid>/delete - Remove a bill photo."""
    found = _component_in_month(bill_id, component_id)
    if not found:
        flash("Component not found", "error")
        return redirect(url_for("home.index"))
    bill, component = found
    if bill.archived:
        flash("This month is archived. Unarchive to make changes.", "error")
        return redirect(url_for("months.show", bill_id=bill.id))
    photo = _get_photo_repo().get(photo_id)
    if photo and photo.kind == "component" and photo.ref_id == component_id:
        _get_photo_repo().delete(photo_id)
        flash(f"Photo removed from {component.name}", "info")
    return redirect(url_for("months.show", bill_id=bill.id))
