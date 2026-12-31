"""Schema maintenance for the SQLite database.

Alembic revisions under migrations/ are kept for history but are not run by
the app. Instead `ensure_schema()` brings whatever database file it is given
up to the current models. It runs at startup and after a restore, so both an
old volume under a new image and an old backup work without manual steps.
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect as sa_inspect, text

from .extensions import db

log = logging.getLogger(__name__)


def _default_literal(column) -> str | None:
    """SQL literal for a column's Python-side scalar default, if it has one."""
    default = column.default
    if default is None or not getattr(default, "is_scalar", False):
        return None
    value = default.arg
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return None


def add_missing_columns() -> list[str]:
    """ALTER TABLE ... ADD COLUMN for model columns the database lacks.

    create_all() only creates missing tables. SQLite can add a NOT NULL
    column only with a default, so columns without a scalar default are
    added as nullable. Returns the "table.column" names that were added.
    """
    inspector = sa_inspect(db.engine)
    existing_tables = set(inspector.get_table_names())
    added: list[str] = []
    for table in db.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        present = {col["name"] for col in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in present:
                continue
            col_type = column.type.compile(dialect=db.engine.dialect)
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}'
            literal = _default_literal(column)
            if literal is not None:
                if not column.nullable:
                    ddl += " NOT NULL"
                ddl += f" DEFAULT {literal}"
            db.session.execute(text(ddl))
            added.append(f"{table.name}.{column.name}")
    if added:
        db.session.commit()
        log.info("Added missing columns: %s", ", ".join(added))
    return added


def ensure_schema() -> None:
    """Create missing tables/columns, migrate legacy photos, purge orphans."""
    from . import models  # noqa: F401  (register models on the metadata)
    from .repositories import migrate_component_images_to_photos, purge_orphan_rows

    db.create_all()
    add_missing_columns()
    migrate_component_images_to_photos()
    removed = purge_orphan_rows()
    if removed:
        log.info("Removed %d orphaned row(s)", removed)
