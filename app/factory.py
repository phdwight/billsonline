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
        from . import models  # noqa: F401 ensure models are registered
        db.create_all()
        from .repositories import migrate_component_images_to_photos
        migrate_component_images_to_photos()

    # register blueprints (organized by domain following SOLID principles)
    from .routes import register_blueprints
    register_blueprints(app)

    # Add version to template context
    @app.context_processor
    def inject_version():
        return {'app_version': get_version()}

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
