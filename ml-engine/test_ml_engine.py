"""Unit and behavioral tests for the rebuilt BuyerProof ML Engine."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

import pandas as pd

ML_DIR = Path(__file__).resolve().parent
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from features import build_features, validate_inputs
from predict import load_model, predict_intent


class TestFeatureEngineering(unittest.TestCase):
    def test_validate_inputs_rejects_invalid_values(self) -> None:
        with self.assertRaises(ValueError):
            validate_inputs(0, 100, 3, 14)
        with self.assertRaises(ValueError):
            validate_inputs(1000, -10, 3, 14)
        with self.assertRaises(ValueError):
            validate_inputs(1000, 900, 0, 14)
        with self.assertRaises(ValueError):
            validate_inputs(1000, 900, 6, 14)
        with self.assertRaises(ValueError):
            validate_inputs(1000, 900, 3, -1)

    def test_build_features_computes_relative_discount(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "expected_price": 2000.0,
                    "preferred_price": 1700.0,
                    "interest_level": 4,
                    "timeline_days": 14,
                }
            ]
        )
        feats = build_features(df)
        self.assertAlmostEqual(float(feats.loc[0, "discount_pct"]), 0.15, places=6)
        self.assertAlmostEqual(float(feats.loc[0, "price_ratio"]), 0.85, places=6)
        self.assertAlmostEqual(float(feats.loc[0, "price_gap"]), 300.0, places=6)


class TestRebuiltModel(unittest.TestCase):
    def test_metrics_outperform_baseline(self) -> None:
        metrics_path = ML_DIR / "model_metrics.json"
        self.assertTrue(metrics_path.exists(), "model_metrics.json should exist")
        data = json.loads(metrics_path.read_text(encoding="utf-8"))

        base = data["baseline_cv"]
        sel = data["selected_cv"]
        self.assertGreater(sel["cv_accuracy"], base["cv_accuracy"])
        self.assertGreater(sel["cv_roc_auc"], base["cv_roc_auc"])
        self.assertLess(sel["cv_brier_score"], base["cv_brier_score"])
        self.assertLess(sel["cv_log_loss"], base["cv_log_loss"])
        self.assertGreater(sel["cv_f1"], base["cv_f1"])

    def test_scale_invariance_across_order_sizes(self) -> None:
        model = load_model()
        small = predict_intent(1000, 800, 3, 14, model=model)
        large = predict_intent(100000, 80000, 3, 14, model=model)
        self.assertEqual(
            small["purchase_intent_probability"],
            large["purchase_intent_probability"],
        )
        self.assertEqual(small["willingness_to_pay_score"], large["willingness_to_pay_score"])

    def test_monotonicity_with_interest_and_discount(self) -> None:
        model = load_model()
        low_i = predict_intent(5000, 4500, 1, 14, model=model)
        mid_i = predict_intent(5000, 4500, 3, 14, model=model)
        high_i = predict_intent(5000, 4500, 5, 14, model=model)
        self.assertLess(low_i["purchase_intent_score"], mid_i["purchase_intent_score"])
        self.assertLess(mid_i["purchase_intent_score"], high_i["purchase_intent_score"])

        no_disc = predict_intent(5000, 5000, 3, 14, model=model)
        mid_disc = predict_intent(5000, 4250, 3, 14, model=model)
        steep_disc = predict_intent(5000, 3500, 3, 14, model=model)
        self.assertGreater(no_disc["purchase_intent_score"], mid_disc["purchase_intent_score"])
        self.assertGreater(mid_disc["purchase_intent_score"], steep_disc["purchase_intent_score"])

    def test_segmentation_and_recommendations(self) -> None:
        model = load_model()
        premium = predict_intent(5000, 5200, 5, 7, model=model)
        self.assertEqual(premium["buyer_segment"], "Premium / Low Friction")
        self.assertEqual(premium["willingness_to_pay_score"], 100)
        self.assertEqual(premium["business_recommendation"], "PROCEED")

        sensitive = predict_intent(5000, 3500, 1, 30, model=model)
        self.assertEqual(sensitive["buyer_segment"], "Highly Price Sensitive")
        self.assertEqual(sensitive["business_recommendation"], "RECONSIDER PRODUCT/PRICE")


class TestPredictCLI(unittest.TestCase):
    def test_cli_works_from_workspace_root(self) -> None:
        repo_root = ML_DIR.parent
        proc = subprocess.run(
            [sys.executable, str(ML_DIR / "predict.py"), "5000", "4500", "4", "14"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(proc.stdout.strip())
        for key in (
            "purchase_intent_score",
            "purchase_intent_probability",
            "willingness_to_pay_score",
            "price_discount_pct",
            "buyer_segment",
            "business_recommendation",
            "confidence_tier",
        ):
            self.assertIn(key, payload)

    def test_cli_returns_json_error_for_bad_args(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ML_DIR / "predict.py"), "5000", "4500", "9", "14"],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(proc.stdout.strip())
        self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
