import io
import os
import re
import unittest
from datetime import timedelta

from werkzeug.security import generate_password_hash

from app import create_app, db
from app.ai.similarity import find_similar_tickets
from app.ai.urgency import urgency_signals
from app.models.ticket import Ticket, TicketEvent
from app.workflow import now_utc, recommend, sla

PASSWORD = "correct test passphrase"
WEBHOOK = "mock-webhook-not-for-real-use"
HASH = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
ABC = "Production dashboard is down after deploy. Multiple customers cannot log in."


def csrf(client, path="/"):
    match = re.search(r'name="_csrf" value="([^"]+)"', client.get(path).text)
    return match[1]


class Demo(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "TRIAGEFLOW_MODE": "demo",
                               "SQLALCHEMY_DATABASE_URI": "postgresql://unused.example/do-not-connect"})
        self.client = self.app.test_client()

    def test_demo_uses_isolated_database_and_does_not_store_visitors_text(self):
        self.assertEqual(self.app.config["SQLALCHEMY_DATABASE_URI"], "sqlite://")
        response = self.client.post("/analyze", data={"_csrf": csrf(self.client), "email": "Private synthetic marker ZX713"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("ZX713", self.client.get("/dashboard").text)
        with self.app.app_context():
            self.assertEqual(Ticket.query.count(), 6)
            self.assertEqual(TicketEvent.query.count(), 0)

    def test_demo_shows_related_report_and_priority_evidence(self):
        response = self.client.post("/analyze", data={"_csrf": csrf(self.client), "sample": 0})
        self.assertIn("Critical", response.text)
        self.assertIn("dashboard is down", response.text)
        self.assertIn("% similar", response.text)
        self.assertIn("Manual review", response.text)

    def test_demo_disables_bulk_real_webhook_and_review(self):
        self.assertEqual(self.client.get("/bulk").status_code, 403)
        self.assertEqual(self.client.post("/tickets/1/review").status_code, 403)
        self.assertEqual(self.client.post("/api/integrations/google-sheets/tickets",
                                         json={"source_id": "row-1", "email": ABC}).status_code, 503)

    def test_demo_filters_and_ticket_pages(self):
        self.assertEqual(self.client.get("/dashboard?queue=overdue").status_code, 200)
        self.assertIn("Overdue", self.client.get("/dashboard?queue=overdue").text)
        self.assertIn("Change category", self.client.get("/tickets/1").text)
        self.assertEqual(self.client.get("/tickets/999").status_code, 404)

    def test_demo_rejects_csrf_and_oversized_input(self):
        self.assertEqual(self.client.post("/analyze", data={"sample": 0}).status_code, 400)
        r = self.client.post("/analyze", data={"_csrf": csrf(self.client), "email": "x" * 20001}, follow_redirects=True)
        self.assertIn("20,000 characters", r.text)

    def test_no_external_frontend_dependency(self):
        r = self.client.get("/")
        self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])
        self.assertNotIn("cdn.tailwind", r.text)
        self.assertEqual(r.headers["Cache-Control"], "no-store")


class Workspace(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True, "TRIAGEFLOW_MODE": "workspace",
            "SQLALCHEMY_DATABASE_URI": os.environ.get("TEST_DATABASE_URL", "sqlite://"),
            "SECRET_KEY": "test-secret", "TRIAGEFLOW_OWNER_HASH": HASH,
            "TRIAGEFLOW_WEBHOOK_TOKEN": WEBHOOK,
        })
        self.client = self.app.test_client()
        with self.app.app_context():
            TicketEvent.query.delete()
            from app.models.ticket import IngestionEvent
            IngestionEvent.query.delete()
            Ticket.query.delete()
            db.session.commit()

    def login(self):
        r = self.client.post("/login", data={"_csrf": csrf(self.client, "/login"), "password": PASSWORD})
        self.assertEqual(r.status_code, 303)

    def create(self, message=ABC):
        r = self.client.post("/analyze", data={"_csrf": csrf(self.client), "email": message})
        self.assertEqual(r.status_code, 303)
        return int(r.location.rsplit("/", 1)[-1])

    def test_workspace_hides_queue_ticket_and_export_until_signed_in(self):
        for path in ("/dashboard", "/tickets/1", "/bulk"):
            self.assertEqual(self.client.get(path).location, "/login")
        self.assertEqual(self.client.post("/bulk-report.csv").location, "/login")
        wrong = self.client.post("/login", data={"_csrf": csrf(self.client, "/login"), "password": "wrong"})
        self.assertEqual(wrong.status_code, 401)
        self.login()
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

    def test_review_reroutes_resolves_and_keeps_original_recommendation(self):
        self.login()
        ticket_id = self.create()
        url = f"/tickets/{ticket_id}/review"
        data = {"category": "Billing", "urgency": "High", "assigned_team": "Finance Team",
                "status": "Resolved", "note": "Verified with incident owner."}
        self.assertEqual(self.client.post(url, data=data).status_code, 400)
        data["_csrf"] = csrf(self.client)
        self.assertEqual(self.client.post(url, data=data).status_code, 303)
        with self.app.app_context():
            ticket = db.session.get(Ticket, ticket_id)
            events = TicketEvent.query.filter_by(ticket_id=ticket_id).order_by(TicketEvent.id).all()
            self.assertEqual((ticket.urgency, ticket.status), ("High", "Resolved"))
            self.assertEqual((ticket.category, ticket.assigned_team), ("Billing", "Finance Team"))
            self.assertEqual(events[0].details["category"], "Bug Report")
            self.assertEqual(events[0].details["urgency"], "Critical")
            self.assertEqual(events[1].details["changes"]["category"], {"from": "Bug Report", "to": "Billing"})
            self.assertEqual(events[1].details["changes"]["status"], {"from": "Open", "to": "Resolved"})
        self.assertIn("Verified with incident owner.", self.client.get(f"/tickets/{ticket_id}").text)

    def test_invalid_review_does_not_mutate_ticket(self):
        self.login()
        ticket_id = self.create()
        bad = {"_csrf": csrf(self.client), "urgency": "Invalid"}
        self.assertEqual(self.client.post(f"/tickets/{ticket_id}/review", data=bad).status_code, 400)
        with self.app.app_context():
            self.assertEqual(TicketEvent.query.filter_by(ticket_id=ticket_id).count(), 1)

    def test_csv_import_keeps_one_exact_duplicate_and_escapes_spreadsheet_formulas(self):
        self.login()
        blob = io.BytesIO(b'email\n"=1+1"\n"=1+1"\n')
        r = self.client.post("/bulk-analyze", data={"_csrf": csrf(self.client), "skip_duplicates": "on",
                                                   "file": (blob, "synthetic.csv")})
        self.assertEqual(r.status_code, 200)
        self.assertIn("1 imported", r.text)
        with self.app.app_context():
            t = Ticket.query.one()
            ticket_id = t.id
        result = self.client.post("/bulk-report.csv", data={"_csrf": csrf(self.client), "ticket_ids": ticket_id})
        self.assertIn("'=1+1", result.text)

    def test_sheets_auth_and_retry_idempotency(self):
        url = "/api/integrations/google-sheets/tickets"
        data = {"source_id": "sheet:1", "email": ABC}
        headers = {"X-Webhook-Token": WEBHOOK}
        self.assertEqual(self.client.post(url, json=data).status_code, 401)
        self.assertEqual(self.client.post(url, json=["bad"], headers=headers).status_code, 400)
        first = self.client.post(url, json=data, headers=headers)
        retry = self.client.post(url, json=data, headers=headers)
        self.assertEqual((first.status_code, retry.status_code), (201, 200))
        self.assertEqual(first.json["ticket_id"], retry.json["ticket_id"])
        with self.app.app_context():
            self.assertEqual(Ticket.query.count(), 1)
            self.assertEqual(TicketEvent.query.count(), 1)

    def test_workspace_fails_closed_without_credentials(self):
        with self.assertRaisesRegex(RuntimeError, "stable"):
            create_app({"TRIAGEFLOW_MODE": "workspace", "TRIAGEFLOW_OWNER_HASH": ""})


class Signals(unittest.TestCase):
    def test_urgency_only_escalates_on_impact(self):
        self.assertEqual(urgency_signals("urgent question about exports")["level"], "Low")
        self.assertEqual(urgency_signals("The production dashboard is down.")["level"], "Critical")
        self.assertNotEqual(urgency_signals("The dashboard is not down, just slow.")["level"], "Critical")

    def test_corpus_comparison_handles_empty_vocab_and_sorts(self):
        self.assertEqual(find_similar_tickets("!", ["?"]), [])
        hits = find_similar_tickets("production dashboard down", ["billing problem", "production dashboard down"])
        self.assertEqual(hits[0], {"index": 1, "similarity": 100.0})

    def test_deadline_and_manual_review(self):
        now = now_utc()
        ticket = Ticket(urgency="Critical", status="Open", created_at=now - timedelta(hours=2))
        self.assertEqual(sla(ticket, now)["state"], "Overdue")
        self.assertIn("Critical impact needs confirmation", recommend(ABC)["review_reasons"])
        ticket.status = "Resolved"
        self.assertEqual(sla(ticket, now)["state"], "Resolved")
