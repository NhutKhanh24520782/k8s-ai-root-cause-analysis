"""Offline contract tests for RCAEval RE1 preprocessing and XGBoost training/inference."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ML_SRC = ROOT / "ml" / "src"

try:
    import numpy as np
    import pandas as pd
    import xgboost
    import sklearn

    if str(ML_SRC) not in sys.path:
        sys.path.insert(0, str(ML_SRC))

    import rcaeval_loader as loader
    import train_xgboost as trainer
    import predict_xgboost as predictor_mod

    HAS_ML_DEPS = True
except ImportError:
    HAS_ML_DEPS = False


def _make_synthetic_raw_df(batch_style: str = "new", fault: str = "cpu", n_rows: int = 80) -> tuple["pd.DataFrame", int]:
    """Create a synthetic RCAEval-like DataFrame covering both schema variants."""
    rng = np.random.default_rng(42)
    times = np.arange(1_700_000_000, 1_700_000_000 + n_rows, dtype=np.int64)
    inject_time = int(times[n_rows // 2])

    data: dict[str, np.ndarray] = {"time": times}
    for svc in loader.ONLINE_BOUTIQUE_SERVICES:
        data[f"{svc}_cpu"] = rng.normal(5.0, 0.5, size=n_rows).clip(0.5, 20.0)
        data[f"{svc}_mem"] = rng.normal(50.0, 0.5, size=n_rows) * loader.BYTES_PER_MIB
        if batch_style == "legacy":
            data[f"{svc}_latency"] = rng.normal(0.010, 0.0005, size=n_rows).clip(0.002)
            data[f"{svc}_load"] = rng.normal(50.0, 2.0, size=n_rows).clip(1.0)
        else:
            data[f"{svc}_latency-50"] = rng.normal(0.005, 0.0003, size=n_rows).clip(0.001)
            data[f"{svc}_latency-90"] = rng.normal(0.012, 0.0005, size=n_rows).clip(0.002)
            data[f"{svc}_workload"] = rng.normal(50.0, 2.0, size=n_rows).clip(1.0)

    faulty = times >= inject_time
    if fault == "cpu":
        data["adservice_cpu"][faulty] = 95.0
    elif fault == "mem":
        data["cartservice_mem"][faulty] = np.linspace(60.0, 400.0, faulty.sum()) * loader.BYTES_PER_MIB
        data["cartservice_cpu"][faulty] = 80.0
    elif fault == "delay":
        lat_key = "checkoutservice_latency" if batch_style == "legacy" else "checkoutservice_latency-90"
        data[lat_key][faulty] = 0.250
        if batch_style != "legacy":
            data["checkoutservice_latency-50"][faulty] = 0.120
    elif fault == "loss":
        lat90_key = "adservice_latency" if batch_style == "legacy" else "adservice_latency-90"
        data[lat90_key][faulty] = 0.220
        data["adservice_error"] = np.where(faulty, 0.08, 0.0)

    return pd.DataFrame(data), inject_time


@unittest.skipUnless(HAS_ML_DEPS, "Requires xgboost, pandas, and scikit-learn")
class RCAEvalXGBoostTests(unittest.TestCase):
    def test_canonical_extraction_handles_both_rcaeval_schemas(self):
        legacy_df, inj_a = _make_synthetic_raw_df(batch_style="legacy", fault="cpu")
        new_df, inj_b = _make_synthetic_raw_df(batch_style="new", fault="delay")

        canon_a = loader.extract_canonical_telemetry(legacy_df)
        canon_b = loader.extract_canonical_telemetry(new_df)

        self.assertEqual(list(canon_a.columns), list(canon_b.columns))
        base_a = loader.compute_baseline_stats(canon_a, inj_a)
        base_b = loader.compute_baseline_stats(canon_b, inj_b)

        self.assertLess(base_a["adservice__cpu"]["mean"], 15.0)
        self.assertLess(base_b["checkoutservice__latency_ms"]["mean"], 30.0)

        feats_a = loader.engineer_rca_features(canon_a, base_a)
        feats_b = loader.engineer_rca_features(canon_b, base_b)
        self.assertFalse(feats_a.isna().any().any())
        self.assertFalse(feats_b.isna().any().any())
        self.assertGreater(feats_a["max_cpu_pct"].iloc[-1], 80.0)
        self.assertGreater(feats_b["max_lat_ratio"].iloc[-1], 10.0)

    def test_case_split_prevents_leakage_and_exports_portable_model(self):
        frames = []
        for idx, (style, fault) in enumerate(
            [
                ("legacy", "cpu"),
                ("legacy", "cpu"),
                ("legacy", "mem"),
                ("legacy", "mem"),
                ("new", "delay"),
                ("new", "delay"),
                ("new", "loss"),
                ("new", "loss"),
            ]
        ):
            raw_df, inj = _make_synthetic_raw_df(batch_style=style, fault=fault, n_rows=60)
            canon = loader.extract_canonical_telemetry(raw_df)
            base = loader.compute_baseline_stats(canon, inj)
            feats = loader.engineer_rca_features(canon, base)
            feats["case_id"] = f"case_{fault}_{idx}"
            feats["time"] = canon["time"]
            feats["root_cause_service"] = "adservice"
            feats["injected_fault"] = fault
            feats["fault_type"] = np.where(canon["time"] < inj, "normal", fault)
            frames.append(feats)

        df = pd.concat(frames, ignore_index=True)
        train_df, test_df, train_cases, test_cases = trainer.split_by_case_stratified(df, test_fraction=0.5)
        self.assertTrue(set(train_cases).isdisjoint(set(test_cases)))
        self.assertTrue(set(train_df["case_id"]).isdisjoint(set(test_df["case_id"])))

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = str(Path(tmpdir) / "synthetic.csv")
            out_dir = str(Path(tmpdir) / "models")
            df.to_csv(csv_path, index=False)

            args = trainer.parse_args(
                [
                    "--data",
                    csv_path,
                    "--output-dir",
                    out_dir,
                    "--test-size",
                    "0.5",
                    "--n-estimators",
                    "25",
                    "--max-depth",
                    "3",
                ]
            )
            results = trainer.train_pipeline(args)
            self.assertGreater(results["accuracy"], 0.85)
            for key in ("accuracy", "precision", "recall", "f1_score", "tp", "tn", "fp", "fn"):
                self.assertIn(key, results)

            for fname in (
                "xgboost_rca_model.json",
                "xgboost_rca_model.ubj",
                "rca_xgboost_bundle.joblib",
                "label_encoder.json",
                "feature_names.json",
                "evaluation_report.json",
                "manifest.json",
            ):
                self.assertTrue((Path(out_dir) / fname).exists(), f"Missing {fname}")

            manifest = json.loads((Path(out_dir) / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["framework"], "xgboost")
            self.assertEqual(manifest["classes"], ["0", "1"])

            pred = predictor_mod.XGBoostRCAPredictor(model_dir=out_dir)
            cpu_row = test_df[test_df["fault_type"] == "cpu"].iloc[-1].to_dict()
            out = pred.predict_feature_row(cpu_row)
            self.assertEqual(out["predicted_fault_type"], "1")
            self.assertGreater(out["confidence"], 0.5)

    def test_binary_0_1_and_group_run_id_dataset(self):
        rng = np.random.default_rng(7)
        rows = []
        for idx in range(4):
            run_id = f"run_normal_{idx}"
            for step in range(10):
                rows.append(
                    {
                        "run_id": run_id,
                        "timestamp": f"2026-10-25T00:00:{step:02d}+00:00",
                        "fault_type": "normal",
                        "gw_request_rate": float(rng.normal(5.0, 0.3)),
                        "gw_error_rate": 0.0,
                        "order_cpu": float(rng.normal(0.01, 0.002)),
                    }
                )
        for idx in range(4):
            run_id = f"run_cpu_{idx}"
            for step in range(10):
                rows.append(
                    {
                        "run_id": run_id,
                        "timestamp": f"2026-10-25T01:00:{step:02d}+00:00",
                        "fault_type": "cpu_stress",
                        "gw_request_rate": float(rng.normal(5.0, 0.3)),
                        "gw_error_rate": 0.0,
                        "order_cpu": float(rng.normal(0.90, 0.05)),
                    }
                )

        df = pd.DataFrame(rows)
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = str(Path(tmpdir) / "group_dataset.csv")
            out_dir = str(Path(tmpdir) / "models_binary")
            df.to_csv(csv_path, index=False)

            args = trainer.parse_args(
                [
                    "--data",
                    csv_path,
                    "--output-dir",
                    out_dir,
                    "--test-size",
                    "0.25",
                    "--n-estimators",
                    "20",
                    "--max-depth",
                    "3",
                ]
            )
            results = trainer.train_pipeline(args)
            self.assertGreater(results["accuracy"], 0.9)

            labels = json.loads((Path(out_dir) / "label_encoder.json").read_text(encoding="utf-8"))
            self.assertEqual(labels["classes"], ["0", "1"])

            pred = predictor_mod.XGBoostRCAPredictor(model_dir=out_dir)
            fault_out = pred.predict_feature_row({"gw_request_rate": 5.0, "gw_error_rate": 0.0, "order_cpu": 0.92})
            self.assertEqual(fault_out["predicted_fault_type"], "1")


if __name__ == "__main__":
    unittest.main()
