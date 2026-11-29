"""Regression tests for Modern Web Guidance updates."""
import re
from pathlib import Path

import pytest

from app import create_app
from app.extensions import db
from app.models import MonthlyBill, Participant


CHARTJS_SRI = "sha384-9nhczxUqK87bcKHh20fSQcTGD4qq5GhayNYSYWqwBkINBhOfQLg/P5HG5lF1urn4"


@pytest.fixture
def mwg_app():
    app = create_app()
    app.config.update({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "WTF_CSRF_ENABLED": False,
    })
    with app.app_context():
        db.create_all()
        p = Participant(name="Alice")
        db.session.add(p)
        bill = MonthlyBill(
            year=2026,
            month=1,
            electricity_amount=100.0,
            water_amount=50.0,
            internet_amount=30.0,
        )
        db.session.add(bill)
        db.session.commit()
        yield app, bill.id
        db.session.remove()
        db.drop_all()


@pytest.fixture
def mwg_client(mwg_app):
    app, bill_id = mwg_app
    return app.test_client(), bill_id


def test_security_headers_present(mwg_client):
    client, _ = mwg_client
    for path in ("/", "/reports/"):
        resp = client.get(path, follow_redirects=True)
        assert resp.status_code == 200
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        assert resp.headers.get("X-Frame-Options") == "DENY"
        csp = resp.headers.get("Content-Security-Policy", "")
        assert "frame-ancestors 'none'" in csp
        assert "object-src 'none'" in csp
        assert "base-uri 'none'" in csp
        assert resp.headers.get("Cross-Origin-Opener-Policy") == "same-origin-allow-popups"
        assert resp.headers.get("Cross-Origin-Resource-Policy") == "same-origin"
        assert resp.headers.get("Permissions-Policy") == "camera=(), geolocation=(), microphone=()"


def test_session_cookie_defaults(mwg_app):
    app, _ = mwg_app
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_SECURE"] is False


def test_reports_chartjs_sri_and_no_innerhtml(mwg_client):
    client, _ = mwg_client
    resp = client.get("/reports/", follow_redirects=True)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert f'integrity="{CHARTJS_SRI}"' in html
    assert 'crossorigin="anonymous"' in html
    assert 'referrerpolicy="no-referrer"' in html
    assert "chart.umd.min.js" in html
    assert ".innerHTML" not in html
    assert "replaceChildren(" in html


def test_base_structure_and_style_no_import(mwg_client):
    client, _ = mwg_client
    html = client.get("/", follow_redirects=True).get_data(as_text=True)
    assert '<meta name="referrer" content="strict-origin-when-cross-origin">' in html
    assert '<link rel="preconnect" href="https://fonts.googleapis.com">' in html
    assert '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>' in html
    skip_idx = html.find('class="skip-link visually-hidden"')
    header_idx = html.find('<header class="site-header">')
    assert skip_idx != -1 and header_idx != -1 and skip_idx < header_idx
    css = Path("app/static/style.css").read_text(encoding="utf-8")
    assert "@import" not in css


def test_unique_titles_and_single_h1(mwg_client):
    client, bill_id = mwg_client
    paths = [
        "/",
        "/admin",
        "/months/new",
        "/months/archived",
        "/participants/",
        "/reports/",
        "/settings/",
        f"/months/{bill_id}",
        f"/months/{bill_id}/edit",
    ]
    titles = set()
    for path in paths:
        resp = client.get(path, follow_redirects=True)
        assert resp.status_code == 200, f"Unexpected status {resp.status_code} on {path}"
        html = resp.get_data(as_text=True)
        title_match = re.search(r"<title>(.*?)</title>", html, re.DOTALL)
        assert title_match, f"Missing <title> on {path}"
        title = title_match.group(1).strip()
        assert title and title != "Bills Online", f"Expected unique title on {path}, got {title!r}"
        titles.add(title)
        h1_count = len(re.findall(r"<h1\b", html))
        assert h1_count == 1, f"Expected 1 <h1> on {path}, found {h1_count}"
    assert len(titles) == len(paths)
