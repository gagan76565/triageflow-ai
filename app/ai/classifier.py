"""Small deterministic classifier, trained once per process from the checked-in CSV."""
import csv
from functools import lru_cache
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

TRAINING = Path(__file__).resolve().parents[2] / "training" / "dataset.csv"


@lru_cache(maxsize=2)
def get_model(engine="hybrid"):
    with TRAINING.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    word = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), max_features=5000)
    features = word if engine == "word" else FeatureUnion([
        ("word", word),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), max_features=8000)),
    ], transformer_weights={"word": 1, "char": 0.45})
    return Pipeline([
        ("tfidf", features), ("classifier", LogisticRegression(C=2, max_iter=2000, random_state=0)),
    ]).fit([row["text"] for row in rows], [row["category"] for row in rows])


def predict_category(text, engine="hybrid"):
    model = get_model(engine)
    features = model.named_steps["tfidf"].transform([text])
    estimator = model.named_steps["classifier"]
    scores = estimator.predict_proba(features)[0]
    ranked = sorted(enumerate(scores), key=lambda item: -item[1])
    winner, top_score = ranked[0]
    # Show the strongest positive *word* contributions to the winning class.
    # Character features still affect the model, but partial character strings aren't useful explanations.
    names = model.named_steps["tfidf"].get_feature_names_out()
    factors = sorted(
        ((float(value * estimator.coef_[winner, col]), names[col].split("__", 1)[-1])
         for col, value in zip(features.indices, features.data, strict=True)
         if not names[col].startswith("char__") and estimator.coef_[winner, col] > 0),
        reverse=True,
    )
    terms = list(dict.fromkeys(term for _, term in factors))[:5]
    margin = (top_score - ranked[1][1]) * 100
    return {
        "category": str(estimator.classes_[winner]),
        "confidence": round(float(top_score) * 100, 2),
        "margin": round(float(margin), 2),
        "terms": terms,
        "alternatives": [{"label": str(estimator.classes_[i]), "score": round(float(score) * 100, 1)}
                         for i, score in ranked[:3]],
    }
