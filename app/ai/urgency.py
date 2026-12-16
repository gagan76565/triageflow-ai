"""Explainable urgency signals: incident impact is stronger than emphasis."""
import re

RULES = (
    ("Critical", "Service outage", r"\b(?:production|service|system|server|dashboard|platform|api)\s+(?:(?:is|are|has been)\s+)?(?:down|offline|unavailable)\b"),
    ("Critical", "Broad sign-in outage", r"\b(?:all|many|multiple) (?:users|customers|employees)\b.{0,50}\b(?:cannot|can.t|unable to) (?:log\s*in|sign\s*in)\b"),
    ("Critical", "Possible security incident", r"\b(?:data breach|unauthorized access|account takeover|credentials leaked|active security incident)\b"),
    ("High", "Blocking error or failed action", r"\b(?:failed|failing|error|crashes?|not working|blocked|cannot log\s*in|unable to sign\s*in)\b"),
    ("High", "Payment or access disruption", r"\b(?:charged twice|duplicate charge|locked out|payment declined)\b"),
    ("Medium", "Degraded or reported issue", r"\b(?:slow|degraded|intermittent|issue|problem|delay|delayed)\b"),
)
NEGATION = re.compile(r"\b(?:not|no|never|isn.t|aren.t|wasn.t|weren.t)\b(?:\s+\w+){0,3}\s*$")


def urgency_signals(text):
    normalized = " ".join(text.lower().replace("’", "'").split())
    for level, label, pattern in RULES:
        for match in re.finditer(pattern, normalized):
            before = normalized[max(0, match.start() - 55):match.start()]
            if NEGATION.search(before) or re.search(r"\b(?:false alarm|not an outage)\b", normalized):
                continue
            return {"level": level, "label": label, "match": match.group()}
    return {"level": "Low", "label": "No defined impact signal found", "match": None}


def detect_urgency(text):
    return urgency_signals(text)["level"]
