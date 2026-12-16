from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.preprocessing import LabelEncoder
from sklearn.utils.class_weight import compute_sample_weight

from rcaeval_loader import ONLINE_BOUTIQUE_SERVICES, build_rcaeval_dataset

METADATA_COLUMNS = (
    "case_id",
    "dataset",
    "run_id",
    "time",
    "timestamp",
    "root_cause_service",
    "injected_fault",
    "fault_type",
    "label",
)

NORMAL_LABEL_TOKENS = {"0", "0.0", "normal", "healthy", "ok", "none", "false"}


def encode_binary_labels(series: pd.Series) -> np.ndarray:
    tokens = series.astype(str).str.strip().str.lower()
    return np.where(tokens.isin(NORMAL_LABEL_TOKENS), 0, 1).astype(int)


def load_or_build_dataset(
    data_path: str,
    dataset: str,
    cases_per_fault: int,
    max_samples: int,
    data_dir: str,
    force_fetch: bool = False,
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, float]]]:
    baseline_path = os.path.splitext(data_path)[0] + "_baselines.json"
    if not force_fetch and os.path.exists(data_path):
        df = pd.read_csv(data_path)
        baselines: Dict[str, Dict[str, float]] = {}
        if os.path.exists(baseline_path):
            with open(baseline_path, "r", encoding="utf-8") as f:
                baselines = json.load(f)
        return df, baselines

    return build_rcaeval_dataset(
        dataset=dataset,
        cases_per_fault=cases_per_fault,
        max_samples=max_samples,
        data_dir=data_dir,
        output_csv=data_path,
    )


def split_by_case_stratified(
    df: pd.DataFrame,
    val_fraction: float = 0.20,
) -> Tuple[pd.DataFrame, pd.DataFrame, List[str], List[str]]:
    group_col = "case_id" if "case_id" in df.columns else "run_id"
    if group_col not in df.columns:
        raise ValueError("Dataset must contain a 'case_id' or 'run_id' column for leakage-free splitting.")

    strat_col = "injected_fault" if "injected_fault" in df.columns else "fault_type"
    case_meta = (
        df[[group_col, strat_col]]
        .drop_duplicates()
        .sort_values([strat_col, group_col])
    )

    train_cases: List[str] = []
    val_cases: List[str] = []

    for _, grp in case_meta.groupby(strat_col, sort=True):
        cases = grp[group_col].astype(str).tolist()
        if len(cases) <= 1 or val_fraction <= 0.0:
            train_cases.extend(cases)
            continue
        n_val = max(1, int(round(len(cases) * val_fraction)))
        n_val = min(n_val, len(cases) - 1)
        val_cases.extend(cases[-n_val:])
        train_cases.extend(cases[:-n_val])

    group_series = df[group_col].astype(str)
    train_df = df[group_series.isin(train_cases)].reset_index(drop=True)
    val_df = df[group_series.isin(val_cases)].reset_index(drop=True) if val_cases else pd.DataFrame()
    return train_df, val_df, train_cases, val_cases


def export_model_artifacts(
    model: xgb.XGBClassifier,
    label_encoder: LabelEncoder,
    feature_names: List[str],
    default_baselines: Dict[str, Dict[str, float]],
    train_cases: List[str],
    val_cases: List[str],
    n_train: int,
    n_val: int,
    train_dataset_name: str,
    xgb_params: Dict[str, object],
    output_dir: str,
) -> Dict[str, str]:
    os.makedirs(output_dir, exist_ok=True)
    class_names = [str(c) for c in label_encoder.classes_]

    json_model_path = os.path.join(output_dir, "xgboost_rca_model.json")
    ubj_model_path = os.path.join(output_dir, "xgboost_rca_model.ubj")
    bundle_path = os.path.join(output_dir, "rca_xgboost_bundle.joblib")
    labels_path = os.path.join(output_dir, "label_encoder.json")
    features_path = os.path.join(output_dir, "feature_names.json")
    baselines_path = os.path.join(output_dir, "default_baselines.json")
    train_meta_path = os.path.join(output_dir, "train_metadata.json")
    manifest_path = os.path.join(output_dir, "manifest.json")

    model.save_model(json_model_path)
    model.save_model(ubj_model_path)

    bundle = {
        "model": model,
        "label_encoder": label_encoder,
        "feature_names": feature_names,
        "services": list(ONLINE_BOUTIQUE_SERVICES),
        "default_baselines": default_baselines,
        "xgboost_version": xgb.__version__,
    }
    joblib.dump(bundle, bundle_path)

    with open(labels_path, "w", encoding="utf-8") as f:
        json.dump({"classes": class_names}, f, indent=2)
    with open(features_path, "w", encoding="utf-8") as f:
        json.dump(feature_names, f, indent=2)
    with open(baselines_path, "w", encoding="utf-8") as f:
        json.dump(default_baselines, f, indent=2)

    train_meta = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "train_dataset": train_dataset_name,
        "classes": class_names,
        "n_train_rows": n_train,
        "n_val_rows": n_val,
        "train_cases": train_cases,
        "val_cases": val_cases,
        "xgb_params": xgb_params,
    }
    with open(train_meta_path, "w", encoding="utf-8") as f:
        json.dump(train_meta, f, indent=2)

    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "framework": "xgboost",
        "xgboost_version": xgb.__version__,
        "dataset_source": f"phamquiluan/RCAEval (train={train_dataset_name})",
        "target": "fault_type",
        "classes": class_names,
        "n_features": len(feature_names),
        "artifacts": {
            "native_json": "xgboost_rca_model.json",
            "native_ubj": "xgboost_rca_model.ubj",
            "python_bundle": "rca_xgboost_bundle.joblib",
            "labels": "label_encoder.json",
            "features": "feature_names.json",
            "baselines": "default_baselines.json",
            "train_metadata": "train_metadata.json",
        },
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    return {
        "native_json": json_model_path,
        "native_ubj": ubj_model_path,
        "bundle": bundle_path,
        "labels": labels_path,
        "features": features_path,
        "baselines": baselines_path,
        "train_metadata": train_meta_path,
        "manifest": manifest_path,
    }


def _log_mlflow_run(
    params: Dict[str, object],
    output_dir: str,
    model: xgb.XGBClassifier,
) -> None:
    try:
        import mlflow
        import mlflow.xgboost

        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
        tracking_uri = os.getenv("MLFLOW_TRACKING_URI", "file:./mlruns")
        mlflow.set_tracking_uri(tracking_uri)
        mlflow.set_experiment("rca-rcaeval-xgboost")
        with mlflow.start_run(run_name="xgboost-train-only"):
            mlflow.log_params(params)
            mlflow.xgboost.log_model(model, name="rca-xgboost")
            for artifact in ("manifest.json", "train_metadata.json", "feature_names.json"):
                path = os.path.join(output_dir, artifact)
                if os.path.exists(path):
                    mlflow.log_artifact(path)
        print(f"[OK] Logged training run to MLflow ({tracking_uri})")
    except Exception as exc:
        print(f"[WARN] Skipped MLflow logging: {exc}")


def train_pipeline(args: argparse.Namespace) -> Dict[str, str]:
    train_df_raw, default_baselines = load_or_build_dataset(
        data_path=args.data,
        dataset=args.dataset,
        cases_per_fault=args.cases_per_fault,
        max_samples=args.max_samples,
        data_dir=args.data_dir,
        force_fetch=args.fetch,
    )

    feature_cols = [c for c in train_df_raw.columns if c not in METADATA_COLUMNS]
    if not feature_cols:
        raise ValueError("No feature columns found after excluding metadata columns.")

    if args.val_data:
        val_df, _ = load_or_build_dataset(
            data_path=args.val_data,
            dataset=args.val_dataset or args.dataset,
            cases_per_fault=args.cases_per_fault,
            max_samples=args.max_samples,
            data_dir=args.data_dir,
            force_fetch=args.fetch,
        )
        train_df = train_df_raw.reset_index(drop=True)
        val_df = val_df.reset_index(drop=True)
        group_col = "case_id" if "case_id" in train_df.columns else "run_id"
        train_cases = sorted(train_df[group_col].astype(str).unique().tolist()) if group_col in train_df.columns else []
        val_cases = sorted(val_df[group_col].astype(str).unique().tolist()) if group_col in val_df.columns else []
    else:
        train_df, val_df, train_cases, val_cases = split_by_case_stratified(
            train_df_raw,
            val_fraction=args.val_size,
        )

    train_dataset_name = (
        ",".join(sorted(train_df["dataset"].astype(str).unique()))
        if "dataset" in train_df.columns
        else args.dataset
    )

    target_col = "fault_type" if "fault_type" in train_df.columns else "label"
    le = LabelEncoder()
    le.fit(["0", "1"])

    y_train = encode_binary_labels(train_df[target_col])
    if len(np.unique(y_train)) < 2:
        raise ValueError(f"Training target '{target_col}' must contain both Normal (0) and Fault (1) classes.")

    X_train = train_df[feature_cols]
    sample_weights = compute_sample_weight(class_weight="balanced", y=y_train)

    objective = "binary:logistic"
    eval_metric = "logloss"
    xgb_params: Dict[str, object] = {
        "n_estimators": args.n_estimators,
        "max_depth": args.max_depth,
        "learning_rate": args.learning_rate,
        "subsample": 0.85,
        "colsample_bytree": 0.85,
        "reg_lambda": 1.0,
        "objective": objective,
        "eval_metric": eval_metric,
        "random_state": 42,
        "n_jobs": -1,
    }

    eval_set = []
    y_val = None
    if not val_df.empty and target_col in val_df.columns:
        missing_val_cols = [c for c in feature_cols if c not in val_df.columns]
        if missing_val_cols:
            raise ValueError(f"Validation set missing feature columns: {missing_val_cols[:10]}")
        X_val = val_df[feature_cols]
        y_val = encode_binary_labels(val_df[target_col])
        eval_set = [(X_val, y_val)]

    print(
        f"[*] Training XGBoost ({objective}) on {len(X_train)} rows ({len(train_cases)} cases; "
        f"0={int((y_train == 0).sum())}, 1={int((y_train == 1).sum())}) | Features: {len(feature_cols)}"
    )
    if eval_set:
        print(f"[*] Using {len(eval_set[0][0])} validation rows ({len(val_cases)} cases) for early/eval tracking.")

    model = xgb.XGBClassifier(**xgb_params)
    model.fit(
        X_train,
        y_train,
        sample_weight=sample_weights,
        eval_set=eval_set if eval_set else None,
        verbose=False,
    )

    paths = export_model_artifacts(
        model=model,
        label_encoder=le,
        feature_names=feature_cols,
        default_baselines=default_baselines,
        train_cases=train_cases,
        val_cases=val_cases,
        n_train=len(X_train),
        n_val=len(eval_set[0][0]) if eval_set else 0,
        train_dataset_name=train_dataset_name,
        xgb_params=xgb_params,
        output_dir=args.output_dir,
    )

    if args.mlflow:
        _log_mlflow_run(
            params={
                "dataset": train_dataset_name,
                "n_train": len(X_train),
                "n_val": len(eval_set[0][0]) if eval_set else 0,
                "n_estimators": args.n_estimators,
                "max_depth": args.max_depth,
                "learning_rate": args.learning_rate,
            },
            output_dir=args.output_dir,
            model=model,
        )

    print("\n" + "=" * 64)
    print("  XGBOOST RCA TRAINING COMPLETED")
    print("=" * 64)
    for key, val in paths.items():
        print(f"  - {key:14s}: {val}")
    print("=" * 64 + "\n")
    return paths


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train XGBoost RCA binary classifier and export model artifacts.")
    parser.add_argument("--data", default="ml/data/rcaeval_train_tt_ss.csv", help="Training dataset CSV path")
    parser.add_argument("--dataset", default="RE1-TT,RE1-SS,RE2-TT,RE2-SS", help="RCAEval training subsets (comma-separated)")
    parser.add_argument("--val-data", default="", help="Optional validation dataset CSV path")
    parser.add_argument("--val-dataset", default="", help="Optional RCAEval validation subsets (if fetching --val-data)")
    parser.add_argument("--val-size", type=float, default=0.0, help="Fraction of train cases held out for validation (0 = use all train)")
    parser.add_argument("--cases-per-fault", type=int, default=5, help="Cases per fault per dataset when fetching (0 = all)")
    parser.add_argument("--max-samples", type=int, default=2000, help="Approx max rows when fetching (0 = all)")
    parser.add_argument("--data-dir", default="ml/data/rcaeval", help="Parquet cache directory")
    parser.add_argument("--fetch", action="store_true", help="Force re-download/rebuild dataset CSV")
    parser.add_argument("--output-dir", default="ml/models/xgboost_tt_ss_to_ob_binary", help="Directory for exported model artifacts")
    parser.add_argument("--n-estimators", type=int, default=250, help="Number of XGBoost trees")
    parser.add_argument("--max-depth", type=int, default=6, help="Max tree depth")
    parser.add_argument("--learning-rate", type=float, default=0.08, help="Boosting learning rate")
    parser.add_argument("--mlflow", action="store_true", help="Log training run & artifacts to MLflow")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    train_pipeline(args)


if __name__ == "__main__":
    main()