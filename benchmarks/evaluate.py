"""Evaluate word-only and hybrid models on a small, synthetic, untrained fixture."""
import csv
import json
import sys
from pathlib import Path

from sklearn.metrics import accuracy_score, f1_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ai.classifier import TRAINING, predict_category  # noqa: E402
from app.workflow import REVIEW_MARGIN, REVIEW_SCORE  # noqa: E402


def main():
    path = Path(__file__).with_name("cases.csv")
    with path.open(encoding="utf-8", newline="") as handle, TRAINING.open(encoding="utf-8", newline="") as training:
        fixtures = list(csv.DictReader(handle))
        trained = {" ".join(row["text"].casefold().split()) for row in csv.DictReader(training)}
    assert not any(" ".join(row["text"].casefold().split()) in trained for row in fixtures)
    result = {"dataset": "author-labeled synthetic challenge, exact training duplicates rejected", "results": {}}
    for engine in ("word", "hybrid"):
        predictions = [predict_category(case["text"], engine) for case in fixtures]
        actual = [p["category"] for p in predictions]
        expected = [case["expected_category"] for case in fixtures]
        automatic = [i for i, p in enumerate(predictions) if p["confidence"] >= REVIEW_SCORE and p["margin"] >= REVIEW_MARGIN]
        correct = sum(actual[i] == expected[i] for i in automatic)
        result["results"][engine] = {
            "cases": len(fixtures), "accuracy": round(accuracy_score(expected, actual), 3),
            "macro_f1": round(f1_score(expected, actual, average="macro"), 3),
            "category_gate_coverage": round(len(automatic) / len(fixtures), 3),
            "category_gate_accuracy": round(correct / len(automatic), 3) if automatic else None,
            "incorrect": [{"case": c["case"], "expected": e, "predicted": a}
                          for c, e, a in zip(fixtures, expected, actual, strict=True) if a != e],
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
