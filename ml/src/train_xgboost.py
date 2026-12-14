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
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.preprocessing import LabelEncoder
from sklearn.utils.class_weight import compute_sample_weight

from rcaeval_loader import ONLINE_BOUTIQUE_SERVICES, build_rcaeval_dataset

matplotlib.use("Agg")
import matplotlib.pyplot as plt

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
    test_fraction: float = 0.34,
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


def _compute_tp_tn_fp_fn(cm: np.ndarray, class_names: Sequence[str]) -> Dict[str, Dict[str, int]]:
    """Compute TP, TN, FP, FN per class (one-vs-rest) from a confusion matrix."""
    total = int(cm.sum())
    result: Dict[str, Dict[str, int]] = {}
    for idx, cls_name in enumerate(class_names):
        tp = int(cm[idx, idx])
        fp = int(cm[:, idx].sum() - tp)
        fn = int(cm[idx, :].sum() - tp)
        tn = int(total - tp - fp - fn)
        result[str(cls_name)] = {"TP": tp, "TN": tn, "FP": fp, "FN": fn}
    return result


def _save_confusion_matrix_plot(
    cm: np.ndarray,
    class_names: Sequence[str],
    output_path: str,
    title: str = "XGBoost RCA Confusion Matrix (Test on Online Boutique)",
) -> None:
    n_cls = len(class_names)
    fig_size = max(7, n_cls * 1.15)
    fig, ax = plt.subplots(figsize=(fig_size, fig_size * 0.86))
    im = ax.imshow(cm, interpolation="nearest", cmap="Blues")
    fig.colorbar(im, ax=ax)

    display_names = ["Normal (0)" if str(c) == "0" else "Fault (1)" for c in class_names]
    tick_marks = np.arange(n_cls)
    ax.set_xticks(tick_marks)
    ax.set_xticklabels(display_names, rotation=0, ha="center")
    ax.set_yticks(tick_marks)
    ax.set_yticklabels(display_names)

    row_sums = cm.sum(axis=1, keepdims=True)
    thresh = cm.max() / 2.0 if cm.size else 0.0
    is_binary = n_cls == 2
    binary_tags = {
        (0, 0): "TN",
        (0, 1): "FP",
        (1, 0): "FN",
        (1, 1): "TP",
    }

    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            count = int(cm[i, j])
            pct = (count / row_sums[i, 0] * 100.0) if row_sums[i, 0] > 0 else 0.0
            if is_binary:
                label_text = f"{binary_tags[(i, j)]}\n{count}\n({pct:.1f}%)"
            else:
                label_text = f"{count}\n({pct:.1f}%)"
            ax.text(
                j,
                i,
                label_text,
                ha="center",
                va="center",
                fontsize=9 if n_cls > 4 else 11,
                fontweight="bold" if i == j else "normal",
                color="white" if cm[i, j] > thresh else "black",
            )

    ax.set_ylabel("Actual (Thực tế)")
    ax.set_xlabel("Predicted (Dự đoán)")
    ax.set_title(f"XGBoost RCA Confusion Matrix\n({title})", fontsize=11, fontweight="bold", pad=10)
    fig.tight_layout()
    fig.savefig(output_path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def _save_evaluation_metrics_plot(
    summary_metrics: Dict[str, float],
    report_dict: Dict[str, object],
    class_names: Sequence[str],
    output_path: str,
    title: str = "XGBoost RCA Evaluation Metrics",
) -> None:
    """Save a combined summary + per-class Precision/Recall/F1 bar chart."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5.4), gridspec_kw={"width_ratios": [1.0, 1.35]})

    overall_labels = ["Accuracy", "Precision", "Recall", "F1-score"]
    overall_values = [
        summary_metrics["accuracy"],
        summary_metrics["precision"],
        summary_metrics["recall"],
        summary_metrics["f1_score"],
    ]
    colors = ["#2b6cb0", "#2f855a", "#d69e2e", "#805ad5"]
    bars = ax1.bar(overall_labels, overall_values, color=colors, width=0.55)
    ax1.set_ylim(0.0, 1.12)
    ax1.set_ylabel("Score")
    ax1.set_title("Binary Evaluation Metrics")
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    for bar, val in zip(bars, overall_values):
        ax1.text(bar.get_x() + bar.get_width() / 2.0, val + 0.02, f"{val:.4f}", ha="center", va="bottom", fontsize=9, fontweight="bold")

    x = np.arange(len(class_names))
    w = 0.25
    prec = [float(report_dict[c]["precision"]) for c in class_names]
    rec = [float(report_dict[c]["recall"]) for c in class_names]
    f1s = [float(report_dict[c]["f1-score"]) for c in class_names]
    display_names = ["Normal (0)" if str(c) == "0" else "Fault (1)" for c in class_names]

    b1 = ax2.bar(x - w, prec, w, label="Precision", color="#2f855a")
    b2 = ax2.bar(x, rec, w, label="Recall", color="#d69e2e")
    b3 = ax2.bar(x + w, f1s, w, label="F1-score", color="#805ad5")

    ax2.set_ylim(0.0, 1.22)
    ax2.set_xticks(x)
    ax2.set_xticklabels(display_names, rotation=0, ha="center")
    ax2.set_ylabel("Score")
    ax2.set_title("Per-Class Precision / Recall / F1-score")
    ax2.legend(loc="upper center", ncol=3, frameon=True, fontsize=9)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    for group in (b1, b2, b3):
        for bar in group:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width() / 2.0, h + 0.015, f"{h:.2f}", ha="center", va="bottom", fontsize=7)

    fig.suptitle(title, fontsize=13, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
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
    eval_title: str = "Held-Out Test Set",
) -> Dict[str, object]:
    y_pred = model.predict(X_test)

    acc = float(accuracy_score(y_test, y_pred))
    precision = float(precision_score(y_test, y_pred, pos_label=1, zero_division=0))
    recall = float(recall_score(y_test, y_pred, pos_label=1, zero_division=0))
    f1 = float(f1_score(y_test, y_pred, pos_label=1, zero_division=0))

    labels_idx = [0, 1]
    report_dict = classification_report(
        y_test,
        y_pred,
        labels=labels_idx,
        target_names=list(class_names),
        output_dict=True,
        zero_division=0,
    )
    cm = confusion_matrix(y_test, y_pred, labels=labels_idx)
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    tp_tn_fp_fn = _compute_tp_tn_fp_fn(cm, class_names)

    summary_metrics = {
        "accuracy": round(acc, 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_score": round(f1, 4),
    }

    _save_confusion_matrix_plot(
        cm,
        class_names,
        os.path.join(output_dir, "confusion_matrix.png"),
        title=eval_title,
    )
    _save_evaluation_metrics_plot(
        summary_metrics,
        report_dict,
        class_names,
        os.path.join(output_dir, "evaluation_metrics.png"),
        title=f"XGBoost RCA Evaluation Metrics ({eval_title})",
    )
    ranked_features = _save_feature_importance_plot(
        list(X_test.columns),
        model.feature_importances_,
        os.path.join(output_dir, "feature_importance.png"),
    )

    return {
        **summary_metrics,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "confusion_matrix": cm.tolist(),
        "per_class_tp_tn_fp_fn": tp_tn_fp_fn,
        "classification_report": report_dict,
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
    train_dataset_name: str,
    test_dataset_name: str,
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
        "train_dataset": train_dataset_name,
        "test_dataset": test_dataset_name,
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
        "dataset_source": f"phamquiluan/RCAEval (train={train_dataset_name} | test={test_dataset_name})",
        "target": "fault_type",
        "classes": class_names,
        "n_features": len(feature_names),
        "metrics": {
            "accuracy": eval_results["accuracy"],
            "precision": eval_results["precision"],
            "recall": eval_results["recall"],
            "f1_score": eval_results["f1_score"],
            "tp": eval_results["tp"],
            "tn": eval_results["tn"],
            "fp": eval_results["fp"],
            "fn": eval_results["fn"],
        },
        "artifacts": {
            "native_json": "xgboost_rca_model.json",
            "native_ubj": "xgboost_rca_model.ubj",
            "python_bundle": "rca_xgboost_bundle.joblib",
            "labels": "label_encoder.json",
            "features": "feature_names.json",
            "baselines": "default_baselines.json",
            "evaluation_report": "evaluation_report.json",
            "confusion_matrix_plot": "confusion_matrix.png",
            "evaluation_metrics_plot": "evaluation_metrics.png",
            "feature_importance_plot": "feature_importance.png",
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
            for artifact in (
                "evaluation_report.json",
                "confusion_matrix.png",
                "evaluation_metrics.png",
                "feature_importance.png",
            ):
                path = os.path.join(output_dir, artifact)
                if os.path.exists(path):
                    mlflow.log_artifact(path)
        print(f"[OK] Logged experiment to MLflow ({tracking_uri})")
    except Exception as exc:
        print(f"[WARN] Skipped MLflow logging: {exc}")


def train_pipeline(args: argparse.Namespace) -> Dict[str, object]:
    train_df_raw, default_baselines = load_or_build_dataset(
        data_path=args.data,
        dataset=args.dataset,
        cases_per_fault=args.cases_per_fault,
        max_samples=args.max_samples,
        data_dir=args.data_dir,
        force_fetch=args.fetch,
    )

    if args.test_data:
        test_df_raw, _ = load_or_build_dataset(
            data_path=args.test_data,
            dataset=args.test_dataset or args.dataset,
            cases_per_fault=args.cases_per_fault,
            max_samples=args.max_samples,
            data_dir=args.data_dir,
            force_fetch=args.fetch,
        )
        train_df = train_df_raw.reset_index(drop=True)
        test_df = test_df_raw.reset_index(drop=True)
        group_col = "case_id" if "case_id" in train_df.columns else "run_id"
        train_cases = sorted(train_df[group_col].astype(str).unique().tolist()) if group_col in train_df.columns else []
        test_cases = sorted(test_df[group_col].astype(str).unique().tolist()) if group_col in test_df.columns else []
        train_dataset_name = (
            ",".join(sorted(train_df["dataset"].astype(str).unique())) if "dataset" in train_df.columns else args.dataset
        )
        test_dataset_name = (
            ",".join(sorted(test_df["dataset"].astype(str).unique()))
            if "dataset" in test_df.columns
            else (args.test_dataset or args.test_data)
        )
        eval_title = f"Train: {train_dataset_name} | Test: {test_dataset_name}"
        feature_cols = [c for c in train_df.columns if c not in METADATA_COLUMNS and c in test_df.columns]
    else:
        feature_cols = [c for c in train_df_raw.columns if c not in METADATA_COLUMNS]
        train_df, test_df, train_cases, test_cases = split_by_case_stratified(train_df_raw, test_fraction=args.test_size)
        train_dataset_name = args.dataset
        test_dataset_name = f"{args.dataset} (held-out cases)"
        eval_title = f"Held-Out Cases ({args.dataset})"

    target_col = "fault_type" if "fault_type" in train_df.columns else "label"
    le = LabelEncoder()
    le.fit(["0", "1"])
    class_names = ["0", "1"]
    y_train = _encode_binary_labels(train_df[target_col])
    y_test = _encode_binary_labels(test_df[target_col])
    if len(np.unique(y_train)) < 2:
        raise ValueError(f"Training target '{target_col}' must contain both Normal (0) and Fault (1) classes.")

    objective = "binary:logistic"
    eval_metric = "logloss"

    X_train = train_df[feature_cols]
    X_test = test_df[feature_cols]

    sample_weights = compute_sample_weight(class_weight="balanced", y=y_train)
    n_train_0 = int((y_train == 0).sum())
    n_train_1 = int((y_train == 1).sum())
    n_test_0 = int((y_test == 0).sum())
    n_test_1 = int((y_test == 1).sum())

    print(
        f"[*] Training XGBoost ({objective}) on {len(X_train)} rows ({len(train_cases)} cases; "
        f"0={n_train_0}, 1={n_train_1}) | Evaluating on {len(X_test)} rows ({len(test_cases)} unseen cases; "
        f"0={n_test_0}, 1={n_test_1})"
    )
    print(f"[*] Classes (2): {class_names} (0=Normal, 1=Fault) | Features: {len(feature_cols)}")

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

    model = xgb.XGBClassifier(**xgb_params)
    model.fit(X_train, y_train, sample_weight=sample_weights, eval_set=[(X_test, y_test)], verbose=False)

    os.makedirs(args.output_dir, exist_ok=True)
    eval_results = evaluate_xgboost(model, X_test, y_test, class_names, args.output_dir, eval_title=eval_title)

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
        train_dataset_name=train_dataset_name,
        test_dataset_name=test_dataset_name,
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
                "precision": float(eval_results["precision"]),
                "recall": float(eval_results["recall"]),
                "f1_score": float(eval_results["f1_score"]),
            },
            output_dir=args.output_dir,
            model=model,
        )

    print("\n" + "=" * 64)
    print(f"  XGBOOST RCAEVAL BINARY EVALUATION ({eval_title})")
    print("=" * 64)
    print(f"Accuracy   : {eval_results['accuracy'] * 100:.2f}% ({eval_results['accuracy']:.4f})")
    print(f"Precision  : {eval_results['precision']:.4f}")
    print(f"Recall     : {eval_results['recall']:.4f}")
    print(f"F1-score   : {eval_results['f1_score']:.4f}")
    print(
        f"Confusion  : TP={eval_results['tp']} | TN={eval_results['tn']} | "
        f"FP={eval_results['fp']} | FN={eval_results['fn']}"
    )
    print("-" * 64)
    report = eval_results["classification_report"]
    tp_stats = eval_results["per_class_tp_tn_fp_fn"]
    for cls in class_names:
        m = report[cls]
        t = tp_stats[cls]
        print(
            f"  [{cls:8s}] F1={m['f1-score']:.3f} | P={m['precision']:.3f} | R={m['recall']:.3f} | "
            f"TP={t['TP']} FP={t['FP']} FN={t['FN']} TN={t['TN']}"
        )
    print("-" * 64)
    print("Exported model artifacts:")
    for key, val in paths.items():
        print(f"  - {key:12s}: {val}")
    print("=" * 64 + "\n")

    return eval_results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train XGBoost RCA classifier on RCAEval (TT+SS train, OB test).")
    parser.add_argument("--data", default="ml/data/rcaeval_train_tt_ss.csv", help="Training dataset CSV path (e.g., TT + SS)")
    parser.add_argument("--dataset", default="RE1-TT,RE1-SS,RE2-TT,RE2-SS", help="RCAEval training dataset subsets (comma-separated)")
    parser.add_argument("--test-data", default="", help="Optional separate test dataset CSV path (e.g., Online Boutique OB)")
    parser.add_argument("--test-dataset", default="RE1-OB,RE2-OB", help="RCAEval test dataset subsets (used if fetching --test-data)")
    parser.add_argument("--cases-per-fault", type=int, default=5, help="Cases per fault per dataset when fetching (0 = all)")
    parser.add_argument("--max-samples", type=int, default=2000, help="Approx max rows when fetching (0 = all)")
    parser.add_argument("--data-dir", default="ml/data/rcaeval", help="Parquet cache directory")
    parser.add_argument("--fetch", action="store_true", help="Force re-download/rebuild dataset CSV")
    parser.add_argument("--output-dir", default="ml/models/xgboost_tt_ss_to_ob_binary", help="Directory for exported model artifacts")
    parser.add_argument("--test-size", type=float, default=0.25, help="Fraction of cases held out (used only when --test-data is omitted)")
    parser.add_argument("--n-estimators", type=int, default=250, help="Number of XGBoost trees")
    parser.add_argument("--max-depth", type=int, default=6, help="Max tree depth")
    parser.add_argument("--learning-rate", type=float, default=0.08, help="Boosting learning rate")
    parser.add_argument("--mlflow", action="store_true", help="Log run & artifacts to MLflow")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    train_pipeline(args)


if __name__ == "__main__":
    main()
