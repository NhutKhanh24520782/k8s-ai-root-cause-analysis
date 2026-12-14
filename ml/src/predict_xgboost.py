"""Inference helper to verify and test exported XGBoost RCA model artifacts."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pandas as pd
import xgboost as xgb

from rcaeval_loader import (
    compute_baseline_stats,
    discover_services,
    engineer_rca_features,
    extract_canonical_telemetry,
    rank_anomalous_services,
)

DEFAULT_MODEL_DIR = "ml/models/xgboost"


class XGBoostRCAPredictor:
    """Loads native XGBoost JSON model + metadata for portable inference."""

    def __init__(self, model_dir: str = DEFAULT_MODEL_DIR) -> None:
        self.model_dir = model_dir
        model_path = os.path.join(model_dir, "xgboost_rca_model.json")
        labels_path = os.path.join(model_dir, "label_encoder.json")
        features_path = os.path.join(model_dir, "feature_names.json")
        baselines_path = os.path.join(model_dir, "default_baselines.json")

        for path in (model_path, labels_path, features_path):
            if not os.path.exists(path):
                raise FileNotFoundError(
                    f"Missing exported model artifact: {path}. Run train_xgboost.py first."
                )

        self.model = xgb.XGBClassifier()
        self.model.load_model(model_path)

        with open(labels_path, "r", encoding="utf-8") as f:
            self.classes: List[str] = list(json.load(f)["classes"])
        with open(features_path, "r", encoding="utf-8") as f:
            self.feature_names: List[str] = list(json.load(f))

        self.default_baselines: Dict[str, Dict[str, float]] = {}
        if os.path.exists(baselines_path):
            with open(baselines_path, "r", encoding="utf-8") as f:
                self.default_baselines = json.load(f)

    def predict_feature_row(self, feature_row: Dict[str, Any]) -> Dict[str, Any]:
        """Predict fault type from an engineered feature dictionary."""
        ordered = {name: [float(feature_row.get(name, 0.0))] for name in self.feature_names}
        X = pd.DataFrame(ordered)
        probs = self.model.predict_proba(X)[0]
        order = np.argsort(probs)[::-1]

        top_idx = int(order[0])
        top3 = [
            {
                "fault_type": self.classes[int(i)],
                "probability": round(float(probs[int(i)]), 4),
            }
            for i in order[:3]
        ]

        return {
            "predicted_fault_type": self.classes[top_idx],
            "confidence": round(float(probs[top_idx]), 4),
            "top3_candidates": top3,
        }

    def predict_from_parquet(self, case_dir: str, row_offset: int = -10) -> Dict[str, Any]:
        """Run end-to-end inference on an RCAEval case directory (metrics.parquet + inject_time.txt)."""
        metrics_path = os.path.join(case_dir, "metrics.parquet")
        inject_path = os.path.join(case_dir, "inject_time.txt")

        raw_df = pd.read_parquet(metrics_path)
        with open(inject_path, "r", encoding="utf-8") as f:
            inject_time = int(f.read().strip())

        services = discover_services(raw_df)
        canonical_df = extract_canonical_telemetry(raw_df, services=services)
        baselines = compute_baseline_stats(canonical_df, inject_time, services=services)
        feat_df = engineer_rca_features(canonical_df, baselines, services=services)

        faulty_indices = np.where(canonical_df["time"].to_numpy() >= inject_time + 15)[0]
        if len(faulty_indices) == 0:
            target_idx = len(feat_df) - 1
        else:
            target_idx = int(faulty_indices[min(len(faulty_indices) - 1, max(0, len(faulty_indices) // 2 + row_offset))])

        prediction = self.predict_feature_row(feat_df.iloc[target_idx].to_dict())
        suspected_services = rank_anomalous_services(
            canonical_df.iloc[target_idx],
            baselines,
            services=services,
            top_k=3,
        )

        prediction["case_dir"] = case_dir
        prediction["timestamp"] = int(canonical_df.iloc[target_idx]["time"])
        prediction["suspected_services"] = suspected_services
        return prediction


def run_sample_check(model_dir: str, csv_path: str, n_rows: int = 6) -> None:
    """Verify exported model against held-out CSV rows (one per class if available)."""
    predictor = XGBoostRCAPredictor(model_dir=model_dir)
    df = pd.read_csv(csv_path)

    group_col = "case_id" if "case_id" in df.columns else "run_id"
    report_path = os.path.join(model_dir, "evaluation_report.json")
    if os.path.exists(report_path):
        with open(report_path, "r", encoding="utf-8") as f:
            test_cases = json.load(f).get("test_cases", [])
        if test_cases and group_col in df.columns:
            filtered = df[df[group_col].astype(str).isin([str(x) for x in test_cases])]
            if not filtered.empty:
                df = filtered

    samples = []
    for _, grp in df.groupby("fault_type", sort=True):
        if group_col in grp.columns:
            mid_case = grp.iloc[len(grp) // 2][group_col]
            case_grp = grp[grp[group_col] == mid_case]
            samples.append(case_grp.iloc[len(case_grp) // 2])
        else:
            samples.append(grp.iloc[len(grp) // 2])
    sample_df = pd.DataFrame(samples[:n_rows])

    print("\n--- Verification Predictions on Held-Out Samples ---")
    for _, row in sample_df.iterrows():
        pred = predictor.predict_feature_row(row.to_dict())
        case_label = str(row[group_col]) if group_col in row else "unknown"
        true_label = str(row["fault_type"])
        print(
            f"case={case_label:30s} | true={true_label:7s} | "
            f"pred={pred['predicted_fault_type']:7s} ({pred['confidence']:.3f})"
        )
    print("--------------------------------------------------\n")


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test exported XGBoost RCA model.")
    parser.add_argument("--model-dir", default=DEFAULT_MODEL_DIR, help="Exported XGBoost model directory")
    parser.add_argument("--csv", default="ml/data/rcaeval_re1_ob_sample.csv", help="CSV for sample verification")
    parser.add_argument("--case-dir", default=None, help="Optional RCAEval case folder to run end-to-end inference")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    if args.case_dir:
        predictor = XGBoostRCAPredictor(model_dir=args.model_dir)
        result = predictor.predict_from_parquet(args.case_dir)
        print(json.dumps(result, indent=2))
    else:
        run_sample_check(args.model_dir, args.csv)


if __name__ == "__main__":
    main()
