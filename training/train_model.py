"""Reproduce the runtime training pipeline, with an optional local export."""
import argparse
import sys
from pathlib import Path

import joblib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ai.classifier import get_model  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=["word", "hybrid"], default="hybrid")
    parser.add_argument("--output", type=Path, help="Optional output path; runtime does not load pickle files.")
    args = parser.parse_args()
    model = get_model(args.engine)
    if args.output:
        joblib.dump(model, args.output)
    print("Trained categories:", ", ".join(model.classes_))
