"""Regression tests for Progressive Web App (PWA) support."""
import io
import json
import math
import re
from pathlib import Path

import pytest
from PIL import Image

from app import create_app, get_version
from app.config import Config
from app.extensions import db
from app.version import get_version


class _PWATestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False


@pytest.fixture
def pwa_app():
    app = create_app(_PWATestConfig())
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def pwa_client(pwa_app):
    return pwa_app.test_client()


def test_manifest_endpoint_and_schema(pwa_client):
    resp = pwa_client.get("/manifest.webmanifest")
    assert resp.status_code == 200
    assert resp.headers.get("Content-Type", "").startswith("application/manifest+json")
    assert "max-age=3600" in resp.headers.get("Cache-Control", "")
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"

    data = json.loads(resp.get_data(as_text=True))
    assert data["id"] == "/"
    assert data["name"] == "Bills Online"
    assert data["short_name"] == "Bills Online"
    assert data["start_url"] == "/"
    assert data["scope"] == "/"
    assert data["display"] == "standalone"
    assert data["display_override"] == ["standalone", "minimal-ui"]
    assert "window-controls-overlay" not in data["display_override"]
    assert data["background_color"] == "#f2f2f3"
    assert data["theme_color"] == "#5980a6"

    icon_specs = {(icon["sizes"], icon["purpose"]) for icon in data["icons"]}
    assert icon_specs == {
        ("192x192", "any"),
        ("512x512", "any"),
        ("192x192", "maskable"),
        ("512x512", "maskable"),
    }

    assert len(data["shortcuts"]) >= 3
    for shortcut in data["shortcuts"]:
        assert shortcut["name"]
        assert shortcut["url"].startswith("/")
        shortcut_resp = pwa_client.get(shortcut["url"], follow_redirects=False)
        assert shortcut_resp.status_code == 200, (
            f"Shortcut {shortcut['url']} returned {shortcut_resp.status_code}"
        )
        for icon in shortcut["icons"]:
            assert icon.get("purpose") == "any"
            assert pwa_client.get(icon["src"]).status_code == 200


def test_manifest_icons_exist_and_match_dimensions_and_maskable_safety(pwa_client):
    manifest = json.loads(pwa_client.get("/manifest.webmanifest").get_data(as_text=True))
    expected_accent = (89, 128, 166)  # #5980a6

    for icon in manifest["icons"]:
        resp = pwa_client.get(icon["src"])
        assert resp.status_code == 200, f"Icon {icon['src']} returned {resp.status_code}"
        assert resp.headers.get("Content-Type", "").startswith("image/png")

        expected_w, expected_h = (int(dim) for dim in icon["sizes"].split("x"))
        with Image.open(io.BytesIO(resp.data)) as img:
            assert img.size == (expected_w, expected_h), f"{icon['src']} size mismatch: {img.size}"
            rgba = img.convert("RGBA")
            w, h = rgba.size
            if icon["purpose"] == "maskable":
                for corner in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
                    px = rgba.getpixel(corner)
                    assert px[3] == 255, f"{icon['src']} corner {corner} is not opaque: {px}"
                    assert all(abs(px[c] - expected_accent[c]) <= 1 for c in range(3)), (
                        f"{icon['src']} corner {corner} expected #5980a6, got {px}"
                    )
                # Explicit W3C 80% safe-zone circle check (radius = 0.4 * size).
                cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
                safe_radius = 0.4 * w
                for y in range(h):
                    for x in range(w):
                        px = rgba.getpixel((x, y))
                        if any(abs(px[c] - expected_accent[c]) > 3 for c in range(3)):
                            dist = math.hypot(x - cx, y - cy)
                            assert dist <= safe_radius, (
                                f"{icon['src']} foreground pixel at ({x},{y}) outside 80% safe circle "
                                f"(dist={dist:.2f} > {safe_radius:.2f})"
                            )
            else:
                assert rgba.getpixel((0, 0))[3] == 0, f"{icon['src']} expected transparent outer corner"

    apple_resp = pwa_client.get("/static/apple-touch-icon.png")
    assert apple_resp.status_code == 200
    assert apple_resp.headers.get("Content-Type", "").startswith("image/png")
    with Image.open(io.BytesIO(apple_resp.data)) as apple_img:
        assert apple_img.size == (180, 180)
        rgba = apple_img.convert("RGBA")
        for corner in ((0, 0), (179, 0), (0, 179), (179, 179)):
            px = rgba.getpixel(corner)
            assert px[3] == 255, f"apple-touch-icon corner {corner} must be opaque: {px}"
            assert all(abs(px[c] - expected_accent[c]) <= 1 for c in range(3)), (
                f"apple-touch-icon corner {corner} expected #5980a6, got {px}"
            )


def test_service_worker_headers_version_and_precache_urls(pwa_client):
    resp = pwa_client.get("/sw.js")
    assert resp.status_code == 200
    assert resp.headers.get("Content-Type", "").startswith("text/javascript")
    assert "no-cache" in resp.headers.get("Cache-Control", "")
    assert resp.headers.get("Service-Worker-Allowed") == "/"

    script = resp.get_data(as_text=True)
    version = get_version()
    assert f"const CACHE_VERSION = {json.dumps(version)};" in script

    # Must not call self.skipWaiting() inside install handler.
    install_block = re.search(r"addEventListener\('install',[\s\S]*?\n\}\);", script)
    assert install_block is not None
    assert "skipWaiting" not in install_block.group(0)
    assert "SKIP_WAITING" in script

    # Verify mutation, cross-origin, no-store, LRU, timeout, and sensitive-route rules.
    assert "request.method !== 'GET'" in script
    assert "url.origin !== self.location.origin" in script
    assert "no-store" in script
    assert "searchParams.has('saved')" in script
    assert "toLowerCase()" in script
    assert "await cache.delete(request);" in script
    assert "fetchWithTimeout(request, REPORTS_TIMEOUT_MS)" in script
    for bypassed in ("/sw.js", "/settings/database", ".pdf", "/photos/", "/reading-photo"):
        assert bypassed in script, f"Expected bypass rule for {bypassed}"
    assert "new|edit" in script

    # Every precached URL must resolve to HTTP 200.
    precache_match = re.search(r"const PRECACHE_URLS = \[(.*?)\];", script, re.DOTALL)
    assert precache_match is not None
    urls = re.findall(r'"([^"]+)"', precache_match.group(1))
    assert "/offline" in urls
    assert "/manifest.webmanifest" in urls
    assert len(urls) >= 10
    for url in urls:
        asset_resp = pwa_client.get(url, follow_redirects=False)
        assert asset_resp.status_code == 200, f"Precached URL {url} returned {asset_resp.status_code}"


def test_service_worker_caches_home_at_install_best_effort(pwa_client):
    """The first visit loads / before the worker controls the page, so the
    worker fetches it at install to make it available offline straight away."""
    script = pwa_client.get("/sw.js").get_data(as_text=True)
    assert 'const HOME_URL = "/";' in script

    # The manifest's start URL is the page that has to work offline.
    manifest = json.loads(pwa_client.get("/manifest.webmanifest").get_data(as_text=True))
    assert manifest["start_url"] == "/"

    # Installed alongside the static precache, still without skipWaiting().
    install_block = re.search(r"addEventListener\('install',[\s\S]*?\n\}\);", script)
    assert install_block is not None
    assert "precacheHome()" in install_block.group(0)
    assert "cache.addAll(PRECACHE_URLS" in install_block.group(0)
    assert "skipWaiting" not in install_block.group(0)

    # Not through addAll(): that would fail the whole install on an error and
    # would store a flash-bearing response without looking at Cache-Control.
    precache_match = re.search(r"const PRECACHE_URLS = \[(.*?)\];", script, re.DOTALL)
    assert precache_match is not None
    assert "/" not in re.findall(r'"([^"]+)"', precache_match.group(1))

    home_block = re.search(r"async function precacheHome\(\) \{[\s\S]*?\n\}\n", script)
    assert home_block is not None
    body = home_block.group(0)
    assert "fetch(new Request(HOME_URL, { cache: 'reload' }))" in body
    assert "isCacheableResponse(response)" in body  # refuses no-store, errors, redirects
    assert "text/html" in body
    assert "caches.open(RUNTIME_CACHE)" in body  # where offline navigations look
    assert re.search(r"try \{[\s\S]*\} catch \(_err\) \{", body), "must never fail the install"

    # What the worker fetches is cacheable normally and refused when it carries a flash.
    home = pwa_client.get("/")
    assert home.status_code == 200
    assert home.mimetype == "text/html"
    assert "no-store" not in (home.headers.get("Cache-Control") or "")
    with pwa_client.session_transaction() as sess:
        sess["_flashes"] = [("success", "Month created")]
    assert pwa_client.get("/").headers.get("Cache-Control") == "no-store"


def test_flash_bearing_html_sets_no_store_header(pwa_app, pwa_client):
    @pwa_app.get("/_test_inline_flash")
    def _test_inline_flash():
        from flask import flash
        flash("inline test", "info")
        return "<p>flashed</p>", 200, {"Content-Type": "text/html"}

    # Normal HTML response should not force no-store.
    normal_resp = pwa_client.get("/")
    assert normal_resp.status_code == 200
    assert "no-store" not in (normal_resp.headers.get("Cache-Control") or "")

    # Flash-bearing PRG HTML response must emit Cache-Control: no-store.
    with pwa_client.session_transaction() as sess:
        sess["_flashes"] = [("success", "Database replaced and schema updated successfully!")]
    flash_resp = pwa_client.get("/settings/")
    assert flash_resp.status_code == 200
    assert flash_resp.headers.get("Cache-Control") == "no-store"

    # Defensive check: a flash still present in session at after_request also emits no-store.
    inline_resp = pwa_client.get("/_test_inline_flash")
    assert inline_resp.status_code == 200
    assert inline_resp.headers.get("Cache-Control") == "no-store"


def test_offline_page_structure_and_security_headers(pwa_client):
    resp = pwa_client.get("/offline")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'none'" in csp

    html = resp.get_data(as_text=True)
    assert "<title>Offline | Bills Online</title>" in html
    assert len(re.findall(r"<h1\b", html)) == 1
    assert "data-pwa-reload" in html
    assert 'href="/"' in html
    assert ".innerHTML" not in html


def test_base_html_includes_pwa_metadata_and_safe_pwa_js(pwa_client):
    html = pwa_client.get("/").get_data(as_text=True)
    assert 'content="width=device-width, initial-scale=1, viewport-fit=cover"' in html
    assert '<meta name="theme-color" content="#5980a6">' in html
    assert '<meta name="apple-mobile-web-app-capable" content="yes">' in html
    assert '<link rel="manifest" href="/manifest.webmanifest">' in html
    assert 'sizes="180x180"' in html
    assert f'src="/static/js/pwa.js?v={get_version()}" defer' in html
    assert 'id="pwa-offline-banner"' in html
    assert 'id="pwa-reconnect-banner"' in html
    assert 'id="pwa-update-banner"' in html
    assert 'id="pwa-install-btn"' in html

    js_resp = pwa_client.get("/static/js/pwa.js")
    assert js_resp.status_code == 200
    js_src = js_resp.get_data(as_text=True)
    assert ".innerHTML" not in js_src
    assert 'input[type="file"]' in js_src
    assert "hideUpdateBanner();" in js_src
    assert "waitingWorker.state === 'activated'" in js_src
    assert "registration.installing" in js_src
    assert "minimal-ui" in js_src
    assert Path("app/static/js/pwa.js").exists()

    reports_html = pwa_client.get("/reports/").get_data(as_text=True)
    assert "typeof Chart === 'undefined'" in reports_html
    assert "const errBody = await response.json();" in reports_html
