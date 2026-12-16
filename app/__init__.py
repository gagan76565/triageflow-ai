import os
import secrets
from datetime import timedelta

from flask import Flask, jsonify, request, session
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
VERSION = "2.0.0"


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        TRIAGEFLOW_MODE=os.environ.get("TRIAGEFLOW_MODE", "demo"),
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        CONFIGURED_SECRET=os.environ.get("SECRET_KEY", ""),
        TRIAGEFLOW_OWNER_HASH=os.environ.get("TRIAGEFLOW_OWNER_HASH", ""),
        TRIAGEFLOW_WEBHOOK_TOKEN=os.environ.get("TRIAGEFLOW_WEBHOOK_TOKEN", ""),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///tickets.db").replace("postgres://", "postgresql://", 1),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=3 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER") or os.environ.get("TRIAGEFLOW_HTTPS_ONLY") == "1"),
    )
    app.config.update(config or {})
    database = app.config["SQLALCHEMY_DATABASE_URI"]
    if database.startswith(("postgres://", "postgresql://")):
        app.config["SQLALCHEMY_DATABASE_URI"] = "postgresql+psycopg2://" + database.split("://", 1)[1]
    mode = app.config["TRIAGEFLOW_MODE"]
    if mode not in {"demo", "workspace"}:
        raise RuntimeError("TRIAGEFLOW_MODE must be demo or workspace.")
    if mode == "demo":
        # Ignore existing or configured private data, even if settings are left over.
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        app.config["TRIAGEFLOW_WEBHOOK_TOKEN"] = ""
    elif not app.testing and (
        len(app.config["CONFIGURED_SECRET"]) < 32 or not app.config["TRIAGEFLOW_OWNER_HASH"]
    ):
        raise RuntimeError("Workspace mode requires a passphrase hash and a stable 32+ character SECRET_KEY.")

    db.init_app(app)
    from app.demo import seed_demo
    from app.routes.main import main
    from app.security import register_security

    app.register_blueprint(main)
    register_security(app)

    @app.get("/healthz")
    def health():
        return jsonify(status="ok", service="TriageFlow AI", version=VERSION, mode=mode)

    @app.context_processor
    def globals_for_templates():
        def csrf_token():
            if "_csrf" not in session:
                session["_csrf"] = secrets.token_urlsafe(32)
            return session["_csrf"]
        return {"csrf_token": csrf_token, "demo_mode": mode == "demo", "app_version": VERSION}

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def request_error(error):
        from flask import render_template
        return render_template("error.html", error=error), error.code

    with app.app_context():
        db.create_all()
        if mode == "demo":
            seed_demo()
    return app
