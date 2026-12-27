"""Progressive Web App routes: web app manifest, service worker, and offline fallback."""
import json

from flask import Blueprint, Response, current_app, render_template, url_for

from ..version import get_version

bp = Blueprint("pwa", __name__)


@bp.get("/manifest.webmanifest")
def manifest() -> Response:
    """Serve the W3C Web App Manifest with the strict manifest MIME type."""
    icon_192 = url_for("static", filename="icons/icon-192.png")
    icon_512 = url_for("static", filename="icons/icon-512.png")
    icon_maskable_192 = url_for("static", filename="icons/icon-maskable-192.png")
    icon_maskable_512 = url_for("static", filename="icons/icon-maskable-512.png")

    payload = {
        "id": "/",
        "name": "Bills Online",
        "short_name": "Bills Online",
        "description": (
            "Split monthly household utility bills among housemates — "
            "meter readings, shared expenses, and consumption reports."
        ),
        "start_url": url_for("home.index"),
        "scope": "/",
        "display": "standalone",
        "display_override": ["standalone", "minimal-ui"],
        "orientation": "any",
        "background_color": "#f2f2f3",
        "theme_color": "#5980a6",
        "categories": ["finance", "utilities"],
        "icons": [
            {
                "src": icon_192,
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": icon_512,
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": icon_maskable_192,
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "maskable",
            },
            {
                "src": icon_maskable_512,
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
        "shortcuts": [
            {
                "name": "New Billing Month",
                "short_name": "New Month",
                "description": "Create a new monthly utility billing period",
                "url": url_for("months.new"),
                "icons": [{"src": icon_192, "sizes": "192x192", "type": "image/png", "purpose": "any"}],
            },
            {
                "name": "Reports",
                "short_name": "Reports",
                "description": "View household contributions and electricity usage trends",
                "url": url_for("reports.index"),
                "icons": [{"src": icon_192, "sizes": "192x192", "type": "image/png", "purpose": "any"}],
            },
            {
                "name": "Settings",
                "short_name": "Settings",
                "description": "Manage the people directory and database backups",
                "url": url_for("settings.index"),
                "icons": [{"src": icon_192, "sizes": "192x192", "type": "image/png", "purpose": "any"}],
            },
        ],
    }

    response = current_app.response_class(
        json.dumps(payload, indent=2),
        status=200,
        mimetype="application/manifest+json",
    )
    response.headers["Content-Type"] = "application/manifest+json; charset=utf-8"
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


@bp.get("/sw.js")
def service_worker() -> Response:
    """Serve the root-scoped, version-keyed service worker without stale HTTP caching."""
    script = render_template("sw.js", cache_version=get_version())
    response = current_app.response_class(
        script,
        status=200,
        mimetype="text/javascript",
    )
    response.headers["Content-Type"] = "text/javascript; charset=utf-8"
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@bp.get("/offline")
def offline() -> str:
    """Dedicated offline fallback page precached by the service worker."""
    return render_template("offline.html")
