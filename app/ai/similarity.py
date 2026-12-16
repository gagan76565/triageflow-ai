from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


def find_similar_tickets(new_ticket, existing_tickets, limit=5):
    """Return corpus indices and scores, best first. Never auto-merge."""
    if not existing_tickets:
        return []
    try:
        vectors = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True).fit_transform(
            [new_ticket, *existing_tickets]
        )
    except ValueError:
        return []
    scores = cosine_similarity(vectors[0:1], vectors[1:])[0]
    return [
        {"index": index, "similarity": round(100 * float(score), 1)}
        for index, score in sorted(enumerate(scores), key=lambda item: (-item[1], item[0]))
        if score >= 0.30
    ][:limit]
