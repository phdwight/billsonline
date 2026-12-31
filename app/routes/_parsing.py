"""Request-parsing helpers shared by the route modules."""
from __future__ import annotations

import math


def parse_amount(raw) -> float | None:
    """Parse a finite, non-negative number. Returns None for anything else
    (blank, text, negative, NaN, infinity)."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


MAX_PAGE = 100_000
MAX_POSITION = 1_000_000
# SQLite integers are signed 64-bit; larger values raise OverflowError.
MAX_ID = 2**63 - 1


def parse_money(raw) -> float | None:
    """Like parse_amount, rounded to centavos. Sub-centavo input would make
    per-person rows disagree with the displayed total."""
    value = parse_amount(raw)
    return None if value is None else round(value, 2)


def parse_page(args) -> int:
    """1-based page number from the query string; junk falls back to 1."""
    try:
        return min(MAX_PAGE, max(1, int(args.get("page", 1) or 1)))
    except (TypeError, ValueError):
        return 1


def parse_id(raw) -> int | None:
    """A database id from form input: plain ASCII digits within SQLite's range."""
    text = str(raw or "").strip()
    # The length cap also keeps int() away from Python's huge-integer limit.
    if not (text.isascii() and text.isdigit()) or len(text) > 19:
        return None
    value = int(text)
    return value if 0 < value <= MAX_ID else None


def parse_position(raw, default: int = 0) -> int | None:
    """Component display position. Blank gives `default`; junk gives None."""
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        return None
    return max(-MAX_POSITION, min(MAX_POSITION, value))
