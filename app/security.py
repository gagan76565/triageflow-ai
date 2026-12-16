"""Server-side boundaries for the public demo and single-owner workspace."""
import hmac
from threading import Lock
from time import monotonic

from flask import abort, redirect, request, session, url_for

PUBLIC = {"main.login", "main.ingest_google_sheets_ticket", "static", "health"}
DEMO_PRIVATE = {"main.bulk_upload", "main.bulk_analyze", "main.download_bulk_report",
                "main.resolve_ticket", "main.review_ticket", "main.logout"}


def register_security(app):
    attempts, lock = {}, Lock()
    app.extensions["triageflow_login_attempts"] = (attempts, lock)

    @app.before_request
    def protect():
        endpoint = request.endpoint
        demo = app.config["TRIAGEFLOW_MODE"] == "demo"
        if endpoint is None:
            return
        if demo and endpoint in DEMO_PRIVATE:
            abort(403, description="This action needs a private workspace. The public demo does not modify the queue.")
        if not demo and endpoint not in PUBLIC and not session.get("owner"):
            return redirect(url_for("main.login"), code=303)
        if request.method == "POST" and endpoint != "main.ingest_google_sheets_ticket":
            expected = session.get("_csrf")
            supplied = request.form.get("_csrf", "")
            if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
                abort(400, description="This form expired. Reload the page and try again.")

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response


def login_slot(app, client):
    """Per-process backstop for the single-owner app; limits apply before hashing."""
    attempts, lock = app.extensions["triageflow_login_attempts"]
    with lock:
        now = monotonic()
        for key, (start, _) in list(attempts.items()):
            if now - start >= 600:
                del attempts[key]
        start, count = attempts.get(client, (now, 0))
        if count >= 8 or (len(attempts) >= 512 and client not in attempts):
            return False
        attempts[client] = (start, count + 1)
        return True
