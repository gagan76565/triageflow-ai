import csv
import hmac
import io
from datetime import timedelta
from itertools import islice

from flask import Blueprint, abort, current_app, flash, jsonify, make_response, redirect, render_template, request, session, url_for
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash

from app import db
from app.ai.assigner import TEAM_MAPPING
from app.ai.similarity import find_similar_tickets
from app.demo import SAMPLES
from app.models.ticket import IngestionEvent, Ticket, TicketEvent
from app.security import login_slot
from app.workflow import REVIEW_MARGIN, REVIEW_SCORE, SLA_HOURS, STATUSES, TEAMS, URGENCIES, now_utc, recommend, sla

main = Blueprint("main", __name__)

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_BATCH_ROWS = 500
MAX_TICKET_CHARS = 20000
EMAIL_COLUMN_NAMES = {
    "email", "ticket", "ticket_text", "message", "body", "description",
    "support_email", "support_ticket", "content",
}


def similar(email_text, exclude=None):
    corpus = Ticket.query
    if exclude is not None:
        corpus = corpus.filter(Ticket.id != exclude)
    candidates = corpus.order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(150).all()
    matches = find_similar_tickets(email_text, [ticket.email for ticket in candidates])
    return [{"id": candidates[m["index"]].id,
             "preview": candidates[m["index"]].email[:110],
             "similarity": m["similarity"]} for m in matches]


def analyze_and_save_ticket(email_text, source="Manual"):
    result = recommend(email_text)
    ticket = Ticket(email=email_text, category=result["category"], confidence=result["confidence"],
                    urgency=result["urgency"], assigned_team=result["team"], status="Open", created_at=now_utc())
    db.session.add(ticket)
    db.session.add(TicketEvent(ticket=ticket, kind="ingest", actor=source, created_at=now_utc(), details=result))
    return ticket


@main.route("/")
def home():
    return render_template("index.html", samples=SAMPLES)


@main.route("/login", methods=["GET", "POST"])
def login():
    if current_app.config["TRIAGEFLOW_MODE"] == "demo":
        return redirect(url_for("main.home"))
    if session.get("owner"):
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        if not login_slot(current_app, request.remote_addr or "unknown"):
            abort(429, description="Too many sign-in attempts. Try again in ten minutes.")
        password = request.form.get("password", "")
        if 0 < len(password) <= 1024 and check_password_hash(current_app.config["TRIAGEFLOW_OWNER_HASH"], password):
            session.clear()
            session["owner"] = True
            session.permanent = True
            return redirect(url_for("main.dashboard"), code=303)
        flash("Passphrase not recognized.", "error")
        return render_template("login.html"), 401
    return render_template("login.html")


@main.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.login"), code=303)


@main.route("/bulk")
def bulk_upload():
    return render_template("bulk_upload.html")


@main.route("/bulk-template.csv")
def bulk_template():
    sample_csv = (
        "\ufeffemail\r\n"
        '"Subject: Duplicate charge on invoice. I was charged twice for my subscription. Please review the duplicate payment."\r\n'
        '"The production dashboard is down and customers cannot log in. This is urgent."\r\n'
        '"How can I reset my password and enable two-factor authentication?"\r\n'
    )
    response = make_response(sample_csv)
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="triageflow-sample-tickets.csv"'
    return response


@main.route("/bulk-analyze", methods=["POST"])
def bulk_analyze():
    uploaded_file = request.files.get("file")
    if not uploaded_file or not uploaded_file.filename:
        flash("Choose a CSV file to upload.", "error")
        return redirect(url_for("main.bulk_upload"))

    if not uploaded_file.filename.lower().endswith(".csv"):
        flash("Please upload a .csv file. Excel files can be exported as CSV first.", "error")
        return redirect(url_for("main.bulk_upload"))

    raw_data = uploaded_file.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_data) > MAX_UPLOAD_BYTES:
        flash("The CSV is larger than 2 MB. Split it into smaller files and try again.", "error")
        return redirect(url_for("main.bulk_upload"))

    try:
        decoded = raw_data.decode("utf-8-sig")
    except UnicodeDecodeError:
        flash("The CSV must use UTF-8 encoding. Re-save it as CSV UTF-8 and try again.", "error")
        return redirect(url_for("main.bulk_upload"))

    reader = csv.DictReader(io.StringIO(decoded))
    if not reader.fieldnames:
        flash("The CSV appears to be empty or is missing a header row.", "error")
        return redirect(url_for("main.bulk_upload"))

    normalized_headers = {
        str(header or "").strip().lower(): header
        for header in reader.fieldnames
    }
    email_header = next(
        (normalized_headers[name] for name in EMAIL_COLUMN_NAMES if name in normalized_headers),
        None,
    )
    if email_header is None:
        flash(
            "Could not find a ticket text column. Use a header such as email, ticket, message, body, or description.",
            "error",
        )
        return redirect(url_for("main.bulk_upload"))

    rows = list(islice(reader, MAX_BATCH_ROWS + 1))
    if len(rows) > MAX_BATCH_ROWS:
        flash(f"A batch can contain at most {MAX_BATCH_ROWS} rows. Split this file and upload it again.", "error")
        return redirect(url_for("main.bulk_upload"))

    skip_duplicates = request.form.get("skip_duplicates") == "on"
    seen_in_upload = set()
    report_rows = []
    imported_tickets = []
    failed_count = 0
    skipped_count = 0

    for row_number, row in enumerate(rows, start=2):
        email_text = str(row.get(email_header) or "").strip()
        if not email_text or len(email_text) > MAX_TICKET_CHARS:
            report_rows.append({
                "row_number": row_number,
                "email": "",
                "category": "—",
                "confidence": None,
                "urgency": "—",
                "assigned_team": "—",
                "status": "Skipped: ticket text too long" if email_text else "Skipped: empty ticket",
                "ticket_id": None,
            })
            skipped_count += 1
            continue

        exact_key = email_text.casefold()
        if skip_duplicates and exact_key in seen_in_upload:
            report_rows.append({
                "row_number": row_number,
                "email": email_text,
                "category": "—",
                "confidence": None,
                "urgency": "—",
                "assigned_team": "—",
                "status": "Skipped: duplicate in file",
                "ticket_id": None,
            })
            skipped_count += 1
            continue
        seen_in_upload.add(exact_key)

        if skip_duplicates:
            existing = Ticket.query.filter_by(email=email_text).first()
            if existing:
                report_rows.append({
                    "row_number": row_number,
                    "email": email_text,
                    "category": existing.category,
                    "confidence": existing.confidence,
                    "urgency": existing.urgency,
                    "assigned_team": existing.assigned_team,
                    "status": "Skipped: already in system",
                    "ticket_id": existing.id,
                })
                skipped_count += 1
                continue

        try:
            ticket = analyze_and_save_ticket(email_text, source="CSV import")
            imported_tickets.append(ticket)
            report_rows.append({
                "row_number": row_number,
                "email": email_text,
                "category": ticket.category,
                "confidence": ticket.confidence,
                "urgency": ticket.urgency,
                "assigned_team": ticket.assigned_team,
                "status": "Analyzed",
                "ticket_id": None,
            })
        except Exception:
            failed_count += 1
            report_rows.append({
                "row_number": row_number,
                "email": email_text,
                "category": "—",
                "confidence": None,
                "urgency": "—",
                "assigned_team": "—",
                "status": "Failed to analyze",
                "ticket_id": None,
            })

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash("The batch could not be saved. No tickets from this batch were committed; please retry.", "error")
        return redirect(url_for("main.bulk_upload"))

    imported_iter = iter(imported_tickets)
    for report_row in report_rows:
        if report_row["status"] == "Analyzed":
            report_row["ticket_id"] = next(imported_iter).id

    return render_template(
        "bulk_report.html",
        report_rows=report_rows,
        total_rows=len(rows),
        imported_count=len(imported_tickets),
        skipped_count=skipped_count,
        failed_count=failed_count,
    )


def csv_value(text):
    # If a spreadsheet application's trim removes spaces, the formula must still remain inert.
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")) else text


@main.route("/bulk-report.csv", methods=["POST"])
def download_bulk_report():
    raw_ids = request.form.getlist("ticket_ids")
    ids = []
    for value in raw_ids:
        try:
            ticket_id = int(value)
            if ticket_id > 0:
                ids.append(ticket_id)
        except (TypeError, ValueError):
            continue

    tickets = Ticket.query.filter(Ticket.id.in_(set(ids[:MAX_BATCH_ROWS]))).order_by(Ticket.id.asc()).all() if ids else []
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ticket_id", "email", "category", "confidence_percent", "urgency", "assigned_team", "status", "created_at"])
    for ticket in tickets:
        writer.writerow([
            ticket.id, csv_value(ticket.email), ticket.category, ticket.confidence,
            ticket.urgency, ticket.assigned_team, ticket.status,
            ticket.created_at.isoformat() if ticket.created_at else "",
        ])

    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = 'attachment; filename="triageflow-batch-report.csv"'
    return response



@main.route("/api/integrations/google-sheets/tickets", methods=["POST"])
def ingest_google_sheets_ticket():
    """Receive one new Google Sheets row. source_id makes retries idempotent."""
    configured_token = current_app.config.get("TRIAGEFLOW_WEBHOOK_TOKEN", "")
    if not configured_token:
        return jsonify({"error": "Google Sheets ingestion is not configured."}), 503

    supplied_token = request.headers.get("X-Webhook-Token", "")
    if not hmac.compare_digest(supplied_token.encode(), configured_token.encode()):
        return jsonify({"error": "Unauthorized."}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or any(key in payload and not isinstance(payload[key], str)
                                             for key in ("source_id", "source_name", "email")):
        return jsonify({"error": "Expected a JSON object with string fields."}), 400
    source_id = str(payload.get("source_id", "")).strip()
    email_text = str(payload.get("email", "")).strip()
    source_name = str(payload.get("source_name", "google_sheets")).strip()[:120]

    if not source_id or not email_text:
        return jsonify({"error": "source_id and email are required."}), 400
    if len(source_id) > 255:
        return jsonify({"error": "source_id must be 255 characters or fewer."}), 400
    if len(email_text) > MAX_TICKET_CHARS:
        return jsonify({"error": "Ticket text exceeds the 20,000-character limit."}), 413

    existing_event = IngestionEvent.query.filter_by(source_id=source_id).first()
    if existing_event:
        return jsonify({
            "status": "duplicate",
            "message": "This source row has already been processed.",
            "ticket_id": existing_event.ticket_id,
        }), 200

    try:
        ticket = analyze_and_save_ticket(email_text, source="Google Sheets")
        db.session.flush()
        event = IngestionEvent(
            source_id=source_id,
            source_name=source_name or "google_sheets",
            ticket_id=ticket.id,
        )
        db.session.add(event)
        db.session.commit()
        return jsonify({
            "status": "processed",
            "ticket_id": ticket.id,
            "category": ticket.category,
            "confidence": ticket.confidence,
            "urgency": ticket.urgency,
            "assigned_team": ticket.assigned_team,
        }), 201
    except IntegrityError:
        db.session.rollback()
        existing_event = IngestionEvent.query.filter_by(source_id=source_id).first()
        if existing_event:
            return jsonify({
                "status": "duplicate",
                "ticket_id": existing_event.ticket_id,
            }), 200
        current_app.logger.exception("Google Sheets ingestion database conflict.")
        return jsonify({"error": "Could not save the incoming ticket."}), 500
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Google Sheets ticket analysis failed.")
        return jsonify({"error": "Ticket analysis failed. The sender may retry safely."}), 500


@main.get("/dashboard")
def dashboard():
    now = now_utc()
    search = request.args.get("search", "").strip()[:120]
    filters = {
        "urgency": request.args.get("urgency", ""),
        "status": request.args.get("status", ""),
        "team": request.args.get("team", ""),
        "queue": request.args.get("queue", ""),
        "active": request.args.get("active", ""),
        "search": search,
    }
    # New tickets retain the score margin in the event; legacy tickets still use urgency and score.
    reviewed = select(TicketEvent.id).where(TicketEvent.ticket_id == Ticket.id, TicketEvent.kind == "review").exists()
    active = or_(Ticket.status != "Resolved", Ticket.status.is_(None))
    close_call = select(TicketEvent.id).where(
        TicketEvent.ticket_id == Ticket.id, TicketEvent.kind == "ingest",
        TicketEvent.details["margin"].as_float() < REVIEW_MARGIN,
    ).exists()
    pending_review = and_(active, ~reviewed, or_(Ticket.confidence < REVIEW_SCORE, Ticket.urgency == "Critical", close_call))
    overdue = and_(active, or_(*[and_(Ticket.urgency == level, Ticket.created_at <= now - timedelta(hours=hours))
                                for level, hours in SLA_HOURS.items()]))
    query = Ticket.query
    if search:
        query = query.filter(Ticket.email.icontains(search, autoescape=True))
    for field, valid in (("urgency", URGENCIES), ("status", STATUSES), ("team", TEAMS)):
        if filters[field] in valid:
            query = query.filter(getattr(Ticket, "assigned_team" if field == "team" else field) == filters[field])
    if filters["active"] == "1" and not filters["status"]:
        query = query.filter(active)
    if filters["queue"] == "review":
        query = query.filter(pending_review)
    if filters["queue"] == "overdue":
        query = query.filter(overdue)
    sort = db.case(SLA_HOURS, value=Ticket.urgency, else_=72)
    page = query.order_by(sort, Ticket.created_at.asc(), Ticket.id.asc()).paginate(
        page=max(1, request.args.get("page", 1, type=int)), per_page=15, error_out=False)
    return render_template("dashboard.html", page=page, filters=filters, urgencies=URGENCIES, statuses=STATUSES, teams=TEAMS,
                           rows=[(ticket, sla(ticket, now)) for ticket in page.items],
                           metrics={"active": Ticket.query.filter(active).count(),
                                    "review": Ticket.query.filter(pending_review).count(),
                                    "overdue": Ticket.query.filter(overdue).count(),
                                    "resolved": Ticket.query.filter_by(status="Resolved").count()})


@main.get("/tickets/<int:ticket_id>")
def ticket_detail(ticket_id):
    ticket = db.get_or_404(Ticket, ticket_id)
    events = TicketEvent.query.filter_by(ticket_id=ticket.id).order_by(TicketEvent.id.desc()).limit(25).all()
    initial = TicketEvent.query.filter_by(ticket_id=ticket.id, kind="ingest").order_by(TicketEvent.id).first()
    return render_template("ticket_detail.html", ticket=ticket, events=events, sla=sla(ticket), matches=similar(ticket.email, ticket.id),
                           prediction=initial.details if initial else recommend(ticket.email), original_prediction=bool(initial),
                           categories=TEAM_MAPPING, statuses=STATUSES, urgencies=URGENCIES, teams=TEAMS)


def apply_review(ticket, requested, note):
    fields = ("category", "assigned_team", "urgency", "status")
    if any(requested[field] not in allowed for field, allowed in zip(fields, (TEAM_MAPPING, TEAMS, URGENCIES, STATUSES), strict=True)):
        abort(400, description="Choose valid category, team, urgency and status values.")
    changes = {key: {"from": getattr(ticket, key), "to": requested[key]}
               for key in fields if getattr(ticket, key) != requested[key]}
    if not changes and not note:
        flash("Make a change or add a note to confirm your review.", "info")
        return
    if changes:
        # The audit event and routing update commit together. Don't overwrite a concurrent update.
        result = db.session.execute(update(Ticket).where(Ticket.id == ticket.id, *[
            getattr(Ticket, key) == getattr(ticket, key) for key in fields
        ]).values(requested).execution_options(synchronize_session=False))
        if result.rowcount != 1:
            db.session.rollback()
            flash("Another update changed this ticket. Review its current state before saving.", "error")
            return
    db.session.add(TicketEvent(ticket_id=ticket.id, kind="review", actor="Workspace owner", created_at=now_utc(),
                               details={"changes": changes, "note": note}))
    db.session.commit()
    flash("Review recorded.", "success")


@main.post("/tickets/<int:ticket_id>/review")
def review_ticket(ticket_id):
    ticket = db.get_or_404(Ticket, ticket_id)
    note = request.form.get("note", "").strip()
    if len(note) > 500:
        abort(400, description="Review notes are limited to 500 characters.")
    apply_review(ticket, {field: request.form.get(field, "") for field in ("category", "assigned_team", "urgency", "status")}, note)
    return redirect(url_for("main.ticket_detail", ticket_id=ticket_id), code=303)


@main.post("/tickets/<int:ticket_id>/resolve")
def resolve_ticket(ticket_id):
    ticket = db.get_or_404(Ticket, ticket_id)
    if ticket.status != "Resolved":
        apply_review(ticket, {"category": ticket.category, "assigned_team": ticket.assigned_team,
                              "urgency": ticket.urgency, "status": "Resolved"}, "")
    return redirect(url_for("main.ticket_detail", ticket_id=ticket_id), code=303)


@main.post("/analyze")
def analyze():
    sample_id = request.form.get("sample", type=int)
    email_text = SAMPLES[sample_id][1] if sample_id is not None and 0 <= sample_id < len(SAMPLES) else request.form.get("email", "").strip()
    if not email_text or len(email_text) > MAX_TICKET_CHARS:
        flash("Enter a message of 1 to 20,000 characters.", "error")
        return redirect(url_for("main.home"))
    if current_app.config["TRIAGEFLOW_MODE"] == "demo":
        return render_template("result.html", result=recommend(email_text), matches=similar(email_text),
                               categories=TEAM_MAPPING)
    ticket = analyze_and_save_ticket(email_text)
    db.session.commit()
    return redirect(url_for("main.ticket_detail", ticket_id=ticket.id), code=303)
