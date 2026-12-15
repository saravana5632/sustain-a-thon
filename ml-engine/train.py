"""Training, cross-validation, and model selection pipeline for BuyerProof AI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    GradientBoostingClassifier,
    RandomForestClassifier,
    VotingClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, cross_validate, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from features import build_features

BASE_DIR = Path(__file__).resolve().parent
DATASET_PATH = BASE_DIR / "dataset" / "payment_intent_dataset_1000_60_40.csv"
MODEL_PATH = BASE_DIR / "intent_model.pkl"
METRICS_PATH = BASE_DIR / "model_metrics.json"

CORE_COLS = ["interest_level", "discount_pct", "timeline_days"]
INTERACTION_COLS = ["interest_level", "discount_pct", "timeline_days", "interest_x_discount"]


def _select(cols: list[str], scale: bool = True) -> ColumnTransformer:
    """Create a ColumnTransformer selecting the requested feature subset."""
    transformer = StandardScaler() if scale else "passthrough"
    return ColumnTransformer(
        transformers=[("features", transformer, cols)],
        remainder="drop",
    )


def build_candidate_models() -> dict[str, Pipeline]:
    """Return candidate classification pipelines ordered for evaluation."""
    return {
        "logistic_core_c025": Pipeline(
            [
                ("select", _select(CORE_COLS, scale=True)),
                ("clf", LogisticRegression(C=0.25, solver="newton-cg", max_iter=1000)),
            ]
        ),
        "logistic_core_c050": Pipeline(
            [
                ("select", _select(CORE_COLS, scale=True)),
                ("clf", LogisticRegression(C=0.5, solver="newton-cg", max_iter=1000)),
            ]
        ),
        "logistic_core_c100": Pipeline(
            [
                ("select", _select(CORE_COLS, scale=True)),
                ("clf", LogisticRegression(C=1.0, solver="newton-cg", max_iter=1000)),
            ]
        ),
        "logistic_interaction_c050": Pipeline(
            [
                ("select", _select(INTERACTION_COLS, scale=True)),
                ("clf", LogisticRegression(C=0.5, solver="newton-cg", max_iter=1000)),
            ]
        ),
        "gradient_boosting_core": Pipeline(
            [
                ("select", _select(CORE_COLS, scale=False)),
                (
                    "clf",
                    GradientBoostingClassifier(
                        n_estimators=100,
                        learning_rate=0.05,
                        max_depth=2,
                        min_samples_leaf=15,
                        random_state=42,
                    ),
                ),
            ]
        ),
        "random_forest_tuned": Pipeline(
            [
                ("select", _select(CORE_COLS, scale=False)),
                (
                    "clf",
                    RandomForestClassifier(
                        n_estimators=300,
                        max_depth=5,
                        min_samples_leaf=8,
                        random_state=42,
                    ),
                ),
            ]
        ),
        "voting_lr_gb": VotingClassifier(
            estimators=[
                (
                    "lr",
                    Pipeline(
                        [
                            ("select", _select(CORE_COLS, scale=True)),
                            ("clf", LogisticRegression(C=0.5, solver="newton-cg", max_iter=1000)),
                        ]
                    ),
                ),
                (
                    "gb",
                    Pipeline(
                        [
                            ("select", _select(CORE_COLS, scale=False)),
                            (
                                "clf",
                                GradientBoostingClassifier(
                                    n_estimators=100,
                                    learning_rate=0.05,
                                    max_depth=2,
                                    min_samples_leaf=15,
                                    random_state=42,
                                ),
                            ),
                        ]
                    ),
                ),
            ],
            voting="soft",
            weights=[2, 1],
        ),
    }


def evaluate_cv(estimator: Any, X: pd.DataFrame, y: pd.Series, cv: StratifiedKFold) -> dict[str, float]:
    """Run stratified k-fold cross-validation and return averaged metrics."""
    scoring = ["accuracy", "roc_auc", "neg_brier_score", "neg_log_loss", "f1"]
    res = cross_validate(estimator, X, y, cv=cv, scoring=scoring)
    return {
        "cv_accuracy": round(float(res["test_accuracy"].mean()), 4),
        "cv_accuracy_std": round(float(res["test_accuracy"].std()), 4),
        "cv_roc_auc": round(float(res["test_roc_auc"].mean()), 4),
        "cv_brier_score": round(float(-res["test_neg_brier_score"].mean()), 4),
        "cv_log_loss": round(float(-res["test_neg_log_loss"].mean()), 4),
        "cv_f1": round(float(res["test_f1"].mean()), 4),
    }


def evaluate_holdout(
    estimator: Any,
    X_train: pd.DataFrame,
    X_test: pd.DataFrame,
    y_train: pd.Series,
    y_test: pd.Series,
) -> tuple[dict[str, float], pd.Series, Any]:
    """Fit on train split and evaluate on holdout test split."""
    estimator.fit(X_train, y_train)
    y_pred = estimator.predict(X_test)
    y_prob = estimator.predict_proba(X_test)[:, 1]
    metrics = {
        "holdout_accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
        "holdout_roc_auc": round(float(roc_auc_score(y_test, y_prob)), 4),
        "holdout_brier_score": round(float(brier_score_loss(y_test, y_prob)), 4),
        "holdout_log_loss": round(float(log_loss(y_test, y_prob)), 4),
        "holdout_f1": round(float(f1_score(y_test, y_pred)), 4),
    }
    return metrics, y_pred, y_prob


def main() -> None:
    print("Initializing BuyerProof Rebuilt ML Training Pipeline...")

    if not DATASET_PATH.exists():
        raise FileNotFoundError(f"Dataset not found at {DATASET_PATH}")

    df = pd.read_csv(DATASET_PATH)
    y = df["will_pay"].astype(int)
    X_eng = build_features(df)
    X_legacy = X_eng[["interest_level", "price_gap", "timeline_days"]]

    cv = StratifiedKFold(n_splits=10, shuffle=True, random_state=42)

    # 1. Benchmark Legacy Baseline
    legacy_rf = RandomForestClassifier(
        n_estimators=100,
        max_depth=6,
        random_state=42,
        class_weight="balanced",
    )
    baseline_cv = evaluate_cv(legacy_rf, X_legacy, y, cv)

    # 2. Evaluate Rebuilt Candidates via 10-Fold Stratified CV
    candidates = build_candidate_models()
    leaderboard: list[dict[str, Any]] = []
    for name, pipeline in candidates.items():
        metrics = evaluate_cv(pipeline, X_eng, y, cv)
        leaderboard.append({"model": name, **metrics})

    # Rank by lowest log-loss (best calibrated probability), then highest ROC-AUC
    leaderboard.sort(key=lambda row: (row["cv_log_loss"], -row["cv_roc_auc"]))
    winner_name = leaderboard[0]["model"]
    winner_pipeline = candidates[winner_name]

    print("\n10-Fold Stratified CV Leaderboard:")
    print(
        f"  {'legacy_rf_baseline':26s} | Acc={baseline_cv['cv_accuracy']:.4f} "
        f"| AUC={baseline_cv['cv_roc_auc']:.4f} | Brier={baseline_cv['cv_brier_score']:.4f} "
        f"| LogLoss={baseline_cv['cv_log_loss']:.4f}"
    )
    for row in leaderboard:
        print(
            f"  {row['model']:26s} | Acc={row['cv_accuracy']:.4f} "
            f"| AUC={row['cv_roc_auc']:.4f} | Brier={row['cv_brier_score']:.4f} "
            f"| LogLoss={row['cv_log_loss']:.4f}"
        )

    # 3. Stratified 80/20 Holdout Validation
    X_train_eng, X_test_eng, y_train, y_test = train_test_split(
        X_eng, y, test_size=0.2, stratify=y, random_state=42
    )
    X_train_leg = X_legacy.loc[X_train_eng.index]
    X_test_leg = X_legacy.loc[X_test_eng.index]

    baseline_holdout, _, _ = evaluate_holdout(
        legacy_rf, X_train_leg, X_test_leg, y_train, y_test
    )
    winner_holdout, y_pred_holdout, _ = evaluate_holdout(
        winner_pipeline, X_train_eng, X_test_eng, y_train, y_test
    )

    print("\n" + "=" * 56)
    print(f"SELECTED MODEL: {winner_name}")
    print(
        f"Holdout Accuracy: {winner_holdout['holdout_accuracy'] * 100:.2f}% "
        f"(vs baseline {baseline_holdout['holdout_accuracy'] * 100:.2f}%)"
    )
    print(
        f"Holdout ROC-AUC:  {winner_holdout['holdout_roc_auc']:.4f} "
        f"(vs baseline {baseline_holdout['holdout_roc_auc']:.4f})"
    )
    print(
        f"Holdout Log-Loss: {winner_holdout['holdout_log_loss']:.4f} "
        f"(vs baseline {baseline_holdout['holdout_log_loss']:.4f})"
    )
    print("=" * 56)
    print("\nHoldout Classification Report:")
    print(classification_report(y_test, y_pred_holdout))
    print("Holdout Confusion Matrix:")
    print(confusion_matrix(y_test, y_pred_holdout))

    # 4. Refit Winning Model on 100% of Dataset for Production Inference
    winner_pipeline.fit(X_eng, y)
    joblib.dump(winner_pipeline, MODEL_PATH)

    summary_payload = {
        "selected_model": winner_name,
        "dataset_rows": int(len(df)),
        "positive_rate": round(float(y.mean()), 4),
        "features_used": list(X_eng.columns),
        "baseline_cv": baseline_cv,
        "baseline_holdout": baseline_holdout,
        "selected_cv": leaderboard[0],
        "selected_holdout": winner_holdout,
        "cv_leaderboard": leaderboard,
    }
    METRICS_PATH.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

    print(f"\nSaved rebuilt model to {MODEL_PATH}")
    print(f"Saved evaluation report to {METRICS_PATH}")


if __name__ == "__main__":
    main()
