"""Shared feature engineering and input validation for BuyerProof ML Engine."""

from __future__ import annotations

import numpy as np
import pandas as pd

REQUIRED_RAW_COLUMNS = (
    "expected_price",
    "preferred_price",
    "interest_level",
    "timeline_days",
)

ENGINEERED_COLUMNS = (
    "interest_level",
    "discount_pct",
    "price_ratio",
    "price_gap",
    "timeline_days",
    "log_timeline_days",
    "interest_x_discount",
)


def validate_inputs(
    expected_price: float,
    preferred_price: float,
    interest_level: int,
    timeline_days: int,
) -> tuple[float, float, int, int]:
    """Validate and coerce raw buyer prediction inputs."""
    expected = float(expected_price)
    preferred = float(preferred_price)
    interest = int(interest_level)
    timeline = int(timeline_days)

    if expected <= 0:
        raise ValueError("expected_price must be greater than 0.")
    if preferred < 0:
        raise ValueError("preferred_price cannot be negative.")
    if not 1 <= interest <= 5:
        raise ValueError("interest_level must be between 1 and 5.")
    if timeline < 0:
        raise ValueError("timeline_days cannot be negative.")

    return expected, preferred, interest, timeline


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Transform raw buyer records into scale-invariant engineered features.

    Relative price gap (discount_pct) outperforms absolute currency gap because
    a given price difference means very different concessions at different
    order sizes.
    """
    missing = [col for col in REQUIRED_RAW_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    expected = df["expected_price"].astype(float)
    if (expected <= 0).any():
        raise ValueError("expected_price must be positive for all rows.")

    preferred = df["preferred_price"].astype(float)
    interest = df["interest_level"].astype(float)
    timeline = np.maximum(df["timeline_days"].astype(float), 0.0)

    price_gap = expected - preferred
    discount_pct = price_gap / expected
    price_ratio = preferred / expected

    return pd.DataFrame(
        {
            "interest_level": interest,
            "discount_pct": discount_pct,
            "price_ratio": price_ratio,
            "price_gap": price_gap,
            "timeline_days": timeline,
            "log_timeline_days": np.log1p(timeline),
            "interest_x_discount": interest * discount_pct,
        },
        index=df.index,
    )
