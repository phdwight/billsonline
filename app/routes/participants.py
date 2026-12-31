"""Participants routes - single responsibility: manage participants."""
from __future__ import annotations

from flask import Blueprint, render_template, request, redirect, url_for, flash
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..repositories import MonthParticipantRepository, ParticipantRepository
from .home import MONTH_NAMES

# Matches Participant.name; SQLite itself does not enforce the length.
MAX_NAME = 80

bp = Blueprint("participants", __name__, url_prefix="/participants")


def _get_participants_repo() -> ParticipantRepository:
    """Factory function for dependency injection."""
    return ParticipantRepository()


def _redirect_back(default_endpoint: str):
    """Redirect to the in-app path given via the 'next' form field, else default."""
    nxt = request.form.get("next", "")
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(url_for(default_endpoint))


@bp.get("/")
def index():
    """GET /participants - List all participants."""
    participants_repo = _get_participants_repo()
    participants = participants_repo.list_all()
    return render_template("participants.html", participants=participants)


@bp.post("/")
def create():
    """POST /participants - Create a new participant."""
    participants_repo = _get_participants_repo()
    name = request.form.get("name", "").strip()
    if not name:
        flash("Name is required", "error")
    elif len(name) > MAX_NAME:
        flash(f"Name is too long (max {MAX_NAME} characters)", "error")
    else:
        existing = [p for p in participants_repo.list_all() if p.name.lower() == name.lower()]
        if existing:
            flash("A participant with that name already exists", "error")
        else:
            try:
                participants_repo.add(name=name)
            except IntegrityError:
                db.session.rollback()
                flash("A participant with that name already exists", "error")
    return _redirect_back("home.index")


@bp.post("/<int:pid>")
def update(pid: int):
    """POST /participants/<id> - Update a participant (PUT emulation via POST)."""
    participants_repo = _get_participants_repo()
    name = request.form.get("name", "").strip()
    if not name:
        flash("Participant name is required", "error")
        return redirect(url_for("participants.index"))
    if len(name) > MAX_NAME:
        flash(f"Name is too long (max {MAX_NAME} characters)", "error")
        return redirect(url_for("participants.index"))
    existing = [p for p in participants_repo.list_all() if p.name.lower() == name.lower() and p.id != pid]
    if existing:
        flash("Another participant already has that name", "error")
        return redirect(url_for("participants.index"))
    participants_repo.update(pid, name)
    flash("Participant updated", "info")
    return redirect(url_for("participants.index"))


@bp.post("/<int:pid>/delete")
def delete(pid: int):
    """POST /participants/<id>/delete - Delete a participant (DELETE emulation via POST)."""
    participants_repo = _get_participants_repo()
    # A month with no members is read as "everyone", so removing a month's
    # only participant would silently put all the others on that month.
    sole = [
        f"{MONTH_NAMES[bill.month - 1]} {bill.year}"
        for bill in MonthParticipantRepository().months_where_sole_member(pid)
    ]
    if sole:
        flash(
            "Cannot delete: this is the only participant of " + ", ".join(sole)
            + ". Link someone else to it or delete that month first.",
            "error",
        )
        return _redirect_back("participants.index")
    participants_repo.delete(pid)
    flash("Participant deleted", "info")
    return _redirect_back("participants.index")
