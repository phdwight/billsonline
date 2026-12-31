"""Flask application factory."""
from flask import Flask, g, request, session
from .config import Config
from .extensions import db, migrate, csrf
from .version import get_version


def create_app(config_object: type[Config] | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object or Config())

    # init extensions
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    with app.app_context():
        from .schema import ensure_schema
        ensure_schema()

    # register blueprints (organized by domain following SOLID principles)
    from .routes import register_blueprints
    register_blueprints(app)

    # Version every static URL. The service worker serves /static/ from its
    # cache first, so without this the first page view after an upgrade
    # pairs new HTML with the previous release's JS/CSS.
    @app.url_defaults
    def version_static_urls(endpoint, values):
        if endpoint == "static":
            values.setdefault("v", get_version())

    # Add version to template context
    @app.context_processor
    def inject_version():
        return {'app_version': get_version()}

    @app.errorhandler(OverflowError)
    def id_out_of_range(_exc):
        # An id beyond SQLite's 64-bit range cannot exist: not found, not a crash.
        db.session.rollback()
        return "Not Found", 404

    @app.before_request
    def detect_pending_flashes():
        g.had_flashes = bool(session.get("_flashes"))

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Content-Security-Policy",
            "frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
        )
        host_name = (request.host or "").split(":", 1)[0].strip("[]").lower()
        is_https = (
            request.is_secure
            or request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower() == "https"
        )
        if is_https or host_name in ("localhost", "127.0.0.1", "::1"):
            response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=()")
        if (getattr(g, "had_flashes", False) or bool(session.get("_flashes"))) and response.mimetype == "text/html":
            response.headers["Cache-Control"] = "no-store"
        return response

    return app
