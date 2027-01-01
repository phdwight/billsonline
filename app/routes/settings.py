"""Settings routes - single responsibility: application settings and database management."""
from __future__ import annotations

import io
import os
import shutil
import sqlite3
from datetime import datetime

from flask import Blueprint, render_template, request, redirect, url_for, flash, send_file, current_app

from ..extensions import db
from ..repositories import ParticipantRepository

bp = Blueprint("settings", __name__, url_prefix="/settings")


@bp.get("/")
def index():
    """GET /settings - Settings page."""
    participants = ParticipantRepository().list_all()
    return render_template("settings.html", participants=participants)


def _sqlite_path() -> str | None:
    """Filesystem path of the live SQLite database, or None if there is none.

    Asks the engine rather than parsing the URI: Flask-SQLAlchemy resolves
    relative SQLite paths against the instance folder.
    """
    url = db.engine.url
    if not url.drivername.startswith("sqlite") or not url.database or url.database == ":memory:":
        return None
    return url.database


@bp.get("/database")
def database_download():
    """GET /settings/database - Download a consistent copy of the database."""
    db_path = _sqlite_path()
    if db_path and os.path.exists(db_path):
        # sqlite's backup API gives a consistent snapshot even if a write is
        # in progress, which sending the raw file would not.
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(":memory:")
        try:
            src.backup(dst)
            payload = dst.serialize()
        finally:
            src.close()
            dst.close()
        return send_file(
            io.BytesIO(payload),
            mimetype="application/vnd.sqlite3",
            as_attachment=True,
            download_name=f"billsonline_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db",
        )
    flash("Database file not found or not using SQLite", "error")
    return redirect(url_for("settings.index"))


@bp.post("/database")
def database_upload():
    """POST /settings/database - Upload and replace the database file."""
    if "database" not in request.files:
        flash("No file uploaded", "error")
        return redirect(url_for("settings.index"))

    file = request.files["database"]
    if file.filename == "":
        flash("No file selected", "error")
        return redirect(url_for("settings.index"))

    if not file.filename.endswith(".db"):
        flash("Invalid file type. Please upload a .db file", "error")
        return redirect(url_for("settings.index"))

    db_path = _sqlite_path()
    if not db_path:
        flash("Database replacement only supported for SQLite", "error")
        return redirect(url_for("settings.index"))

    # Stage the upload next to the live file and check it before touching
    # anything: a wrong or corrupt file must never replace a working database.
    staged_path = f"{db_path}.upload_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
    try:
        file.save(staged_path)
        problem = _validate_backup(staged_path)
    except Exception as exc:  # pylint: disable=broad-except
        problem = f"could not read the upload ({exc})"
    if problem:
        if os.path.exists(staged_path):
            os.remove(staged_path)
        flash(f"Database not replaced: {problem}.", "error")
        return redirect(url_for("settings.index"))

    if os.path.exists(db_path):
        backup_path = f"{db_path}.backup_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
        shutil.copy2(db_path, backup_path)

    db.session.remove()
    db.engine.dispose()

    try:
        os.replace(staged_path, db_path)
    except OSError as exc:
        if os.path.exists(staged_path):
            os.remove(staged_path)
        flash(f"Error replacing database: {exc}", "error")
        return redirect(url_for("settings.index"))

    # Upgrade the restored file to the current schema. A backup can predate
    # tables or columns added since it was taken; without this every query
    # against them would fail until the next restart.
    try:
        from ..schema import ensure_schema
        ensure_schema()
        flash("Database replaced and schema updated successfully!", "success")
    except Exception as exc:  # pylint: disable=broad-except
        db.session.rollback()
        current_app.logger.exception("Schema update after restore failed")
        flash(f"Database replaced but schema update failed: {exc}. Some features may not work.", "warning")

    return redirect(url_for("settings.index"))


# Tables every Bills Online database has had since its first version.
_REQUIRED_TABLES = {"participants", "monthly_bills", "meter_readings"}


def _validate_backup(path: str) -> str | None:
    """Return why `path` is not a usable Bills Online backup, or None if it is."""
    with open(path, "rb") as fh:
        if fh.read(16) != b"SQLite format 3\x00":
            return "the file is not a SQLite database"
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            result = conn.execute("PRAGMA quick_check").fetchone()
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        return f"the file is not a readable SQLite database ({exc})"
    if not result or result[0] != "ok":
        return "the database file is corrupt"
    missing = _REQUIRED_TABLES - tables
    if missing:
        return "it is not a Bills Online database (missing " + ", ".join(sorted(missing)) + ")"
    return None
