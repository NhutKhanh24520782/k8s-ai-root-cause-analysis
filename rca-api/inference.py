"""
rca-api/inference.py

Turns a /predict request into a prediction, reusing the code handed over by ML:
    ml/src/rcaeval_loader.py   -> raw metrics -> canonical telemetry, baseline, 43 features,
                                  ranking of the most anomalous services
    ml/src/predict_xgboost.py  -> XGBoostRCAPredictor: loads the model, predicts from the features

The steps are the ones ML uses in XGBoostRCAPredictor.predict_from_parquet(),
with the API request in place of an RCAEval case folder: the healthy baseline
comes from baseline_samples instead of the rows before inject_time.

The features are service-agnostic (max / mean over services, plus the ingress
service), so any service names work: the services are discovered from the
metric names in the request, as ML does for RCAEval OB, SS and TT.

The baseline shipped with the model (default_baselines.json) is not used on
purpose: it comes from the RCAEval clusters, and with it healthy windows from
another cluster come back as faults.
"""

from typing import Any, Dict, List

import pandas as pd

from predict_xgboost import XGBoostRCAPredictor
from rcaeval_loader import (
    KNOWN_METRIC_SUFFIXES,
    compute_baseline_stats,
    discover_services,
    engineer_rca_features,
    extract_canonical_telemetry,
    rank_anomalous_services,
)

# Binary model classes are "0" / "1" (see label_encoder.json). A multiclass
# model (e.g. "cpu", "mem", ..., "normal") keeps its own class names.
LABEL_NAMES = {"0": "normal", "1": "fault"}
NORMAL_CLASSES = ("0", "normal")


class InvalidWindow(ValueError):
    """The request is valid JSON but cannot be used for inference (answered with 422)."""


class RCAInference:
    def __init__(self, model_dir: str):
        # Raises FileNotFoundError if the model files are missing.
        self.predictor = XGBoostRCAPredictor(model_dir=model_dir)

    def predict(self, samples: List[Dict[str, Any]], baseline_samples: List[Dict[str, Any]]) -> Dict[str, Any]:
        """samples / baseline_samples: lists of {"time": int, "metrics": {name: value}}."""
        self._check(samples, baseline_samples)

        # Healthy rows go in front of the window, so compute_baseline_stats()
        # takes the baseline from everything before the first sample.
        raw = pd.DataFrame([{"time": s["time"], **s["metrics"]} for s in baseline_samples + samples])
        services = discover_services(raw)
        canonical = extract_canonical_telemetry(raw, services=services)
        first_sample_time = min(s["time"] for s in samples)
        baselines = compute_baseline_stats(canonical, inject_time=first_sample_time, services=services)

        features = engineer_rca_features(canonical, baselines, services=services)
        latest = len(canonical) - 1  # rows are sorted by time

        prediction = self.predictor.predict_feature_row(features.iloc[latest].to_dict())
        suspected = rank_anomalous_services(canonical.iloc[latest], baselines, services=services, top_k=3)

        probabilities = {c["fault_type"]: c["probability"] for c in prediction["top3_candidates"]}
        normal_probability = next((probabilities[c] for c in NORMAL_CLASSES if c in probabilities), 0.0)
        raw_label = prediction["predicted_fault_type"]

        return {
            "predicted_label": LABEL_NAMES.get(raw_label, raw_label),
            "confidence": prediction["confidence"],
            "fault_probability": round(1.0 - normal_probability, 4),
            "suspected_services": suspected,
            "timestamp": int(canonical.iloc[latest]["time"]),
        }

    @staticmethod
    def _check(samples: List[Dict[str, Any]], baseline_samples: List[Dict[str, Any]]) -> None:
        everything = baseline_samples + samples

        # discover_services() silently skips names it does not understand, so
        # reject them here: "<service>_<metric>" with a metric ML knows.
        names = {name for s in everything for name in s["metrics"]}
        if not names:
            raise InvalidWindow("The request contains no metrics")
        unknown = sorted(n for n in names if "_" not in n or n.rsplit("_", 1)[1] not in KNOWN_METRIC_SUFFIXES)
        if unknown:
            raise InvalidWindow(
                f"Unknown metric names: {unknown[:10]}. Expected '<service>_<metric>' "
                f"with metric in {list(KNOWN_METRIC_SUFFIXES)}"
            )

        times = [s["time"] for s in everything]
        if len(set(times)) != len(times):
            raise InvalidWindow("Each sample must have a different time")

        if max(s["time"] for s in baseline_samples) >= min(s["time"] for s in samples):
            raise InvalidWindow("All baseline_samples must be earlier than the first sample")
