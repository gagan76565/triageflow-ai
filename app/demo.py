"""Fictional examples; no production database is ever opened in demo mode."""
from datetime import timedelta

from app import db
from app.models.ticket import Ticket
from app.workflow import now_utc, recommend

SAMPLES = (
    ("Incident", "The production dashboard is down. Multiple customers cannot log in after this morning's deployment."),
    ("Related report", "The production dashboard is down after deployment and customers cannot log in."),
    ("Billing", "I was charged twice for the same subscription renewal. Could you refund the duplicate charge?"),
    ("Feature", "Could you add dark mode and let us export our reports to an Excel spreadsheet?"),
    ("Ambiguous", "Can someone check this for me? It changed this morning and I am not sure what to do."),
    ("How-to", "How do I configure notification preferences for my team?"),
)


def seed_demo():
    if Ticket.query.first() is not None:
        return
    for index, (_, message) in enumerate(SAMPLES):
        result = recommend(message)
        db.session.add(Ticket(email=message, category=result["category"], confidence=result["confidence"],
                              urgency=result["urgency"], assigned_team=result["team"],
                              status="Resolved" if index == 5 else "Open",
                              created_at=now_utc() - timedelta(minutes=(95, 20, 55, 130, 80, 60)[index])))
    db.session.commit()
