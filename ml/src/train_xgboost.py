"""Train and export an XGBoost Root Cause Analysis model on RCAEval RE1 telemetry."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import joblib
import matplotlib
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score, roc_auc_score
from sklearn.preprocessing import LabelEncoder
from sklearn.utils.class_weight import compute_sample_weight

from rcaeval_loader import ONLINE_BOUTIQUE_SERVICES, build_rcaeval_dataset

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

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


def _encode_binary_labels(series: pd.Series) -> np.ndarray:
    """Map normal/0 labels to 0 and all fault labels to 1."""
    tokens = series.astype(str).str.strip().str.lower()
    return np.where(tokens.isin(NORMAL_LABEL_TOKENS), 0, 1).astype(int)


def load_or_build_dataset(
    data_path: str,
    dataset: str,
    cases_per_fault: int,
    max_samples: int,
    data_dir: str,
    force_fetch: bool = False,
    label_mode: str = "binary",
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, float]]]:
    """Load preprocessed CSV or fetch/build from Hugging Face RCAEval if needed."""
    baseline_path = os.path.splitext(data_path)[0] + "_baselines.json"
    if not force_fetch and os.path.exists(data_path):
        df = pd.read_csv(data_path)
        baselines: Dict[str, Dict[str, float]] = {}
        if os.path.exists(baseline_path):
            with open(baseline_path, "r", encoding="utf-8") as f:
                baselines = json.load(f)
        return df, baselines

    loader_mode = "multiclass" if label_mode == "multiclass" else "binary"
    return build_rcaeval_dataset(
        dataset=dataset,
        cases_per_fault=cases_per_fault,
        max_samples=max_samples,
        data_dir=data_dir,
        output_csv=data_path,
        label_mode=loader_mode,
    )


def split_by_case_stratified(
    df: pd.DataFrame,
    test_fraction: float = 0.34,
) -> Tuple[pd.DataFrame, pd.DataFrame, List[str], List[str]]:
    """Split train/test strictly by case_id/run_id to prevent temporal leakage."""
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
    test_cases: List[str] = []

    for _, grp in case_meta.groupby(strat_col, sort=True):
        cases = grp[group_col].astype(str).tolist()
        if len(cases) == 1:
            train_cases.extend(cases)
            continue
        n_test = max(1, int(round(len(cases) * test_fraction)))
        n_test = min(n_test, len(cases) - 1)
        test_cases.extend(cases[-n_test:])
        train_cases.extend(cases[:-n_test])

    if not test_cases:
        raise ValueError("Need at least 2 cases/runs for at least one fault type to create a held-out test split.")

    group_series = df[group_col].astype(str)
    train_df = df[group_series.isin(train_cases)].reset_index(drop=True)
    test_df = df[group_series.isin(test_cases)].reset_index(drop=True)
    return train_df, test_df, train_cases, test_cases


def _save_confusion_matrix_plot(
    cm: np.ndarray,
    class_names: Sequence[str],
    output_path: str,
) -> None:
    fig, ax = plt.subplots(figsize=(7, 6))
    im = ax.imshow(cm, interpolation="nearest", cmap="Blues")
    fig.colorbar(im, ax=ax)

    tick_marks = np.arange(len(class_names))
    ax.set_xticks(tick_marks)
    ax.set_xticklabels(class_names, rotation=35, ha="right")
    ax.set_yticks(tick_marks)
    ax.set_yticklabels(class_names)

    thresh = cm.max() / 2.0 if cm.size else 0.0
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(
                j,
                i,
                format(cm[i, j], "d"),
                ha="center",
                va="center",
                color="white" if cm[i, j] > thresh else "black",
            )

    ax.set_ylabel("True Fault")
    ax.set_xlabel("Predicted Fault")
    ax.set_title("XGBoost RCA Confusion Matrix (Held-Out Cases)")
    fig.tight_layout()
    fig.savefig(output_path, dpi=160)
    plt.close(fig)


def _save_feature_importance_plot(
    feature_names: Sequence[str],
    importances: np.ndarray,
    output_path: str,
    top_n: int = 15,
) -> List[Dict[str, float | str]]:
    order = np.argsort(importances)[::-1]
    ranked = [
        {"feature": str(feature_names[i]), "importance": round(float(importances[i]), 6)}
        for i in order
    ]
    top_items = ranked[:top_n][::-1]

    fig, ax = plt.subplots(figsize=(8, 5))
    ax.barh([x["feature"] for x in top_items], [x["importance"] for x in top_items], color="#2b6cb0")
    ax.set_xlabel("XGBoost Gain/Importance")
    ax.set_title(f"Top {len(top_items)} RCA Features (XGBoost)")
    fig.tight_layout()
    fig.savefig(output_path, dpi=160)
    plt.close(fig)
    return ranked


def evaluate_xgboost(
    model: xgb.XGBClassifier,
    X_test: pd.DataFrame,
    y_test: np.ndarray,
    class_names: Sequence[str],
    output_dir: str,
) -> Dict[str, object]:
    """Evaluate XGBoost classifier on held-out cases and write plots + metrics."""
    y_pred = model.predict(X_test)
    probs = model.predict_proba(X_test)

    acc = float(accuracy_score(y_test, y_pred))
    macro_f1 = float(f1_score(y_test, y_pred, average="macro", zero_division=0))

    k = min(2, probs.shape[1])
    top2_pred = np.argsort(probs, axis=1)[:, -k:]
    top2_acc = float(np.mean([yt in top_row for yt, top_row in zip(y_test, top2_pred)]))

    labels_idx = list(range(len(class_names)))
    report_dict = classification_report(
        y_test,
        y_pred,
        labels=labels_idx,
        target_names=list(class_names),
        output_dict=True,
        zero_division=0,
    )
    cm = confusion_matrix(y_test, y_pred, labels=labels_idx)

    _save_confusion_matrix_plot(cm, class_names, os.path.join(output_dir, "confusion_matrix.png"))
    ranked_features = _save_feature_importance_plot(
        list(X_test.columns),
        model.feature_importances_,
        os.path.join(output_dir, "feature_importance.png"),
    )

    roc_auc: Optional[float] = None
    if len(class_names) == 2 and len(np.unique(y_test)) == 2:
        roc_auc = round(float(roc_auc_score(y_test, probs[:, 1])), 4)

    return {
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "top2_accuracy": round(top2_acc, 4),
        "roc_auc": roc_auc,
        "classification_report": report_dict,
        "confusion_matrix": cm.tolist(),
        "top_features": ranked_features[:20],
    }


def export_model_artifacts(
    model: xgb.XGBClassifier,
    label_encoder: LabelEncoder,
    feature_names: List[str],
    default_baselines: Dict[str, Dict[str, float]],
    eval_results: Dict[str, object],
    train_cases: List[str],
    test_cases: List[str],
    n_train: int,
    n_test: int,
    dataset_name: str,
    output_dir: str,
) -> Dict[str, str]:
    """Export native XGBoost files, joblib bundle, metadata, and AWS packaging manifest."""
    os.makedirs(output_dir, exist_ok=True)
    class_names = [str(c) for c in label_encoder.classes_]

    json_model_path = os.path.join(output_dir, "xgboost_rca_model.json")
    ubj_model_path = os.path.join(output_dir, "xgboost_rca_model.ubj")
    bundle_path = os.path.join(output_dir, "rca_xgboost_bundle.joblib")
    labels_path = os.path.join(output_dir, "label_encoder.json")
    features_path = os.path.join(output_dir, "feature_names.json")
    baselines_path = os.path.join(output_dir, "default_baselines.json")
    report_path = os.path.join(output_dir, "evaluation_report.json")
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

    full_report = {
        **eval_results,
        "dataset": dataset_name,
        "classes": class_names,
        "n_train_rows": n_train,
        "n_test_rows": n_test,
        "train_cases": train_cases,
        "test_cases": test_cases,
    }
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(full_report, f, indent=2)

    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "framework": "xgboost",
        "xgboost_version": xgb.__version__,
        "dataset_source": f"phamquiluan/RCAEval ({dataset_name})",
        "target": "fault_type",
        "classes": class_names,
        "n_features": len(feature_names),
        "metrics": {
            "accuracy": eval_results["accuracy"],
            "macro_f1": eval_results["macro_f1"],
            "top2_accuracy": eval_results["top2_accuracy"],
        },
        "artifacts": {
            "native_json": "xgboost_rca_model.json",
            "native_ubj": "xgboost_rca_model.ubj",
            "python_bundle": "rca_xgboost_bundle.joblib",
            "labels": "label_encoder.json",
            "features": "feature_names.json",
            "baselines": "default_baselines.json",
            "evaluation_report": "evaluation_report.json",
        },
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    return {
        "native_json": json_model_path,
        "native_ubj": ubj_model_path,
        "bundle": bundle_path,
        "report": report_path,
        "manifest": manifest_path,
    }


def _log_mlflow_run(
    params: Dict[str, object],
    metrics: Dict[str, float],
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
        with mlflow.start_run(run_name="xgboost-re1-ob"):
            mlflow.log_params(params)
            mlflow.log_metrics(metrics)
            mlflow.xgboost.log_model(model, name="rca-xgboost")
            for artifact in ("evaluation_report.json", "confusion_matrix.png", "feature_importance.png"):
                path = os.path.join(output_dir, artifact)
                if os.path.exists(path):
                    mlflow.log_artifact(path)
        print(f"[OK] Logged experiment to MLflow ({tracking_uri})")
    except Exception as exc:
        print(f"[WARN] Skipped MLflow logging: {exc}")


def train_pipeline(args: argparse.Namespace) -> Dict[str, object]:
    """Run dataset load -> split -> XGBoost fit -> evaluation -> artifact export."""
    df, default_baselines = load_or_build_dataset(
        data_path=args.data,
        dataset=args.dataset,
        cases_per_fault=args.cases_per_fault,
        max_samples=args.max_samples,
        data_dir=args.data_dir,
        force_fetch=args.fetch,
        label_mode=args.label_mode,
    )

    feature_cols = [c for c in df.columns if c not in METADATA_COLUMNS]
    train_df, test_df, train_cases, test_cases = split_by_case_stratified(df, test_fraction=args.test_size)

    target_col = "fault_type" if "fault_type" in df.columns else "label"
    raw_unique = set(df[target_col].astype(str).str.strip().unique())
    use_binary = args.label_mode == "binary" or (
        args.label_mode == "auto" and raw_unique.issubset({"0", "1", "0.0", "1.0"})
    )

    le = LabelEncoder()
    if use_binary:
        le.fit(["0", "1"])
        class_names = ["0", "1"]
        y_train = _encode_binary_labels(train_df[target_col])
        y_test = _encode_binary_labels(test_df[target_col])
        objective = "binary:logistic"
        eval_metric = "logloss"
    else:
        le.fit(df[target_col].astype(str))
        class_names = [str(c) for c in le.classes_]
        y_train = le.transform(train_df[target_col].astype(str))
        y_test = le.transform(test_df[target_col].astype(str))
        objective = "multi:softprob"
        eval_metric = "mlogloss"

    X_train = train_df[feature_cols]
    X_test = test_df[feature_cols]

    sample_weights = compute_sample_weight(class_weight="balanced", y=y_train)

    print(
        f"[*] Training XGBoost ({objective}) on {len(X_train)} rows ({len(train_cases)} cases) | "
        f"Evaluating on {len(X_test)} rows ({len(test_cases)} unseen cases)"
    )
    print(f"[*] Classes ({len(class_names)}): {class_names} | Features: {len(feature_cols)}")

    xgb_params = {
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
    model = xgb.XGBClassifier(**xgb_params)
    model.fit(X_train, y_train, sample_weight=sample_weights, eval_set=[(X_test, y_test)], verbose=False)

    os.makedirs(args.output_dir, exist_ok=True)
    eval_results = evaluate_xgboost(model, X_test, y_test, class_names, args.output_dir)

    # Export held-out test predictions CSV for easy inspection in Excel / pandas.
    y_pred_idx = model.predict(X_test)
    probs = model.predict_proba(X_test)
    pred_labels = [class_names[int(i)] for i in y_pred_idx]
    true_labels = [class_names[int(i)] for i in y_test]

    preview_cols = [c for c in ("case_id", "dataset", "run_id", "time", "timestamp", "root_cause_service", "injected_fault") if c in test_df.columns]
    preview_df = test_df[preview_cols].copy()
    preview_df["true_label"] = true_labels
    preview_df["predicted_label"] = pred_labels
    for idx, cls_name in enumerate(class_names):
        preview_df[f"prob_{cls_name}"] = np.round(probs[:, idx], 4)
    preview_df["correct"] = preview_df["true_label"].astype(str) == preview_df["predicted_label"].astype(str)
    preview_csv = os.path.join(args.output_dir, "predictions_test_rows.csv")
    preview_df.to_csv(preview_csv, index=False)

    group_col = "case_id" if "case_id" in preview_df.columns else ("run_id" if "run_id" in preview_df.columns else None)
    if group_col:
        summary_cols = [c for c in (group_col, "dataset", "root_cause_service", "injected_fault") if c in preview_df.columns]
        case_summary = (
            preview_df.groupby(summary_cols, dropna=False)
            .agg(
                n_rows=("correct", "count"),
                n_correct=("correct", "sum"),
                accuracy=("correct", "mean"),
            )
            .reset_index()
        )
        case_summary["accuracy"] = case_summary["accuracy"].round(4)
        case_summary_csv = os.path.join(args.output_dir, "case_predictions_summary.csv")
        case_summary.to_csv(case_summary_csv, index=False)

    paths = export_model_artifacts(
        model=model,
        label_encoder=le,
        feature_names=feature_cols,
        default_baselines=default_baselines,
        eval_results=eval_results,
        train_cases=train_cases,
        test_cases=test_cases,
        n_train=len(X_train),
        n_test=len(X_test),
        dataset_name=args.dataset,
        output_dir=args.output_dir,
    )

    if args.mlflow:
        _log_mlflow_run(
            params={
                "dataset": args.dataset,
                "n_train": len(X_train),
                "n_test": len(X_test),
                "n_estimators": args.n_estimators,
                "max_depth": args.max_depth,
                "learning_rate": args.learning_rate,
            },
            metrics={
                "accuracy": float(eval_results["accuracy"]),
                "macro_f1": float(eval_results["macro_f1"]),
                "top2_accuracy": float(eval_results["top2_accuracy"]),
            },
            output_dir=args.output_dir,
            model=model,
        )

    print("\n" + "=" * 60)
    print("        XGBOOST RCAEVAL EVALUATION (UNSEEN CASES)")
    print("=" * 60)
    print(f"Accuracy      : {eval_results['accuracy'] * 100:.2f}%")
    print(f"Top-2 Accuracy: {eval_results['top2_accuracy'] * 100:.2f}%")
    print(f"Macro F1      : {eval_results['macro_f1']:.4f}")
    if eval_results.get("roc_auc") is not None:
        print(f"ROC-AUC       : {eval_results['roc_auc']:.4f}")
    print("-" * 60)
    report = eval_results["classification_report"]
    for cls in class_names:
        m = report[cls]
        print(
            f"  [{cls:8s}] F1={m['f1-score']:.3f} | "
            f"P={m['precision']:.3f} | R={m['recall']:.3f} | support={int(m['support'])}"
        )
    print("-" * 60)
    print("Exported model artifacts:")
    for key, val in paths.items():
        print(f"  - {key:12s}: {val}")
    print("=" * 60 + "\n")

    return eval_results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train XGBoost RCA classifier on RCAEval RE1.")
    parser.add_argument("--data", default="ml/data/rcaeval_re1_ob_sample.csv", help="Processed dataset CSV path")
    parser.add_argument("--dataset", default="RE1-OB", help="RCAEval dataset suite (used if fetching)")
    parser.add_argument("--cases-per-fault", type=int, default=5, help="Cases per fault when fetching")
    parser.add_argument("--max-samples", type=int, default=2000, help="Approx max rows when fetching (0 = all)")
    parser.add_argument("--data-dir", default="ml/data/rcaeval", help="Parquet cache directory")
    parser.add_argument("--fetch", action="store_true", help="Force re-download/rebuild dataset CSV")
    parser.add_argument("--output-dir", default="ml/models/xgboost", help="Directory for exported model artifacts")
    parser.add_argument("--test-size", type=float, default=0.25, help="Fraction of cases held out for test")
    parser.add_argument("--n-estimators", type=int, default=200, help="Number of XGBoost trees")
    parser.add_argument("--max-depth", type=int, default=5, help="Max tree depth")
    parser.add_argument("--learning-rate", type=float, default=0.08, help="Boosting learning rate")
    parser.add_argument(
        "--label-mode",
        choices=("binary", "multiclass", "auto"),
        default="binary",
        help="Target label mode: binary (0=normal, 1=fault), multiclass, or auto",
    )
    parser.add_argument("--mlflow", action="store_true", help="Log run & artifacts to MLflow")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    train_pipeline(args)


if __name__ == "__main__":
    main()
