from datetime import datetime, timedelta, timezone

from app.ai.assigner import assign_team
from app.ai.classifier import predict_category
from app.ai.urgency import urgency_signals

SLA_HOURS = {"Critical": 1, "High": 4, "Medium": 24, "Low": 72}
URGENCIES = tuple(SLA_HOURS)
STATUSES = ("Open", "In progress", "Resolved")
TEAMS = ("Engineering Team", "Finance Team", "Support Team", "Product Team", "Customer Success")
REVIEW_SCORE = 45
REVIEW_MARGIN = 12


def now_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def recommend(text):
    prediction = predict_category(text)
    urgency = urgency_signals(text)
    reasons = []
    if prediction["confidence"] < REVIEW_SCORE:
        reasons.append("Low category score")
    if prediction["margin"] < REVIEW_MARGIN:
        reasons.append("Top categories are close")
    if urgency["level"] == "Critical":
        reasons.append("Critical impact needs confirmation")
    return {**prediction, "urgency": urgency["level"], "signal": urgency,
            "team": assign_team(prediction["category"]), "review_reasons": reasons}


def sla(ticket, now=None):
    if ticket.status == "Resolved":
        return {"state": "Resolved", "due": None, "hours": None}
    if ticket.created_at is None:
        return {"state": "No target", "due": None, "hours": None}
    hours = SLA_HOURS.get(ticket.urgency, SLA_HOURS["Low"])
    now = now or now_utc()
    due = ticket.created_at + timedelta(hours=hours)
    return {"state": "Overdue" if now >= due else "Due soon" if due - now <= timedelta(hours=1) else "On track",
            "due": due, "hours": hours}
