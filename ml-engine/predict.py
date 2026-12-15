"""CLI and programmatic inference script for BuyerProof AI intent prediction."""

from __future__ import annotations

import json
import sys
import warnings
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from features import build_features, validate_inputs

warnings.filterwarnings("ignore", category=UserWarning)

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "intent_model.pkl"


@lru_cache(maxsize=1)
def load_model(model_path: Path = MODEL_PATH) -> Any:
    """Load and cache the trained scikit-learn pipeline."""
    if not model_path.exists():
        raise FileNotFoundError(
            f"Model file '{model_path}' not found. Run train.py first."
        )
    return joblib.load(model_path)


def _classify_segment(price_sensitivity: float) -> str:
    if price_sensitivity <= 0:
        return "Premium / Low Friction"
    if price_sensitivity < 0.15:
        return "Value-Driven Buyers"
    return "Highly Price Sensitive"


def _classify_recommendation(intent_score: int) -> str:
    if intent_score >= 70:
        return "PROCEED"
    if intent_score >= 40:
        return "VALIDATE FURTHER"
    return "RECONSIDER PRODUCT/PRICE"


def _classify_confidence(intent_prob: float) -> str:
    certainty = max(intent_prob, 1.0 - intent_prob)
    if certainty >= 0.80:
        return "High"
    if certainty >= 0.65:
        return "Medium"
    return "Low"


def predict_intent(
    expected_price: float,
    preferred_price: float,
    interest_level: int,
    timeline_days: int,
    model: Any | None = None,
) -> dict[str, Any]:
    """Run feature engineering and predict purchase intent and WTP metrics."""
    expected, preferred, interest, timeline = validate_inputs(
        expected_price, preferred_price, interest_level, timeline_days
    )

    raw_df = pd.DataFrame(
        [
            {
                "expected_price": expected,
                "preferred_price": preferred,
                "interest_level": interest,
                "timeline_days": timeline,
            }
        ]
    )
    features_df = build_features(raw_df)

    estimator = model if model is not None else load_model()
    intent_prob = float(estimator.predict_proba(features_df)[0][1])
    intent_score = int(round(intent_prob * 100))

    price_sensitivity = (expected - preferred) / expected
    wtp_score = max(0, min(100, int(round(100 - (price_sensitivity * 100)))))

    return {
        "purchase_intent_score": intent_score,
        "purchase_intent_probability": round(intent_prob, 4),
        "willingness_to_pay_score": wtp_score,
        "price_discount_pct": round(price_sensitivity * 100, 2),
        "buyer_segment": _classify_segment(price_sensitivity),
        "business_recommendation": _classify_recommendation(intent_score),
        "confidence_tier": _classify_confidence(intent_prob),
    }


def main() -> None:
    try:
        if len(sys.argv) != 5:
            raise ValueError(
                "Expected 4 arguments: expected_price, preferred_price, interest_level, timeline_days"
            )

        result = predict_intent(
            expected_price=float(sys.argv[1]),
            preferred_price=float(sys.argv[2]),
            interest_level=int(sys.argv[3]),
            timeline_days=int(sys.argv[4]),
        )
        print(json.dumps(result))
    except Exception as exc:
        print(json.dumps({"error": str(exc)}))


if __name__ == "__main__":
    main()
