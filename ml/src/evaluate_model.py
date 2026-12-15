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

from rcaeval_loader import build_rcaeval_dataset

matplotlib.use("Agg")
import matplotlib.pyplot as plt

NORMAL_LABEL_TOKENS = {"0", "0.0", "normal", "healthy", "ok", "none", "false"}
METRIC_KEYS = ("accuracy", "precision", "recall", "f1_score")


def encode_binary_labels(series: pd.Series) -> np.ndarray:
    tokens = series.astype(str).str.strip().str.lower()
    return np.where(tokens.isin(NORMAL_LABEL_TOKENS), 0, 1).astype(int)


def load_test_dataset(
    test_data: str,
    test_dataset: str,
    cases_per_fault: int,
    max_samples: int,
    data_dir: str,
    force_fetch: bool = False,
) -> pd.DataFrame:
    if test_data and (not force_fetch and os.path.exists(test_data)):
        return pd.read_csv(test_data)

    output_csv = test_data if test_data else os.path.join(data_dir, "rcaeval_test.csv")
    df, _ = build_rcaeval_dataset(
        dataset=test_dataset,
        cases_per_fault=cases_per_fault,
        max_samples=max_samples,
        data_dir=data_dir,
        output_csv=output_csv,
    )
    return df


def load_trained_model(model_dir: str) -> Tuple[xgb.XGBClassifier, List[str], List[str], str]:
    """Load saved XGBoost model, feature names, and class labels from model_dir."""
    bundle_path = os.path.join(model_dir, "rca_xgboost_bundle.joblib")
    json_model_path = os.path.join(model_dir, "xgboost_rca_model.json")
    ubj_model_path = os.path.join(model_dir, "xgboost_rca_model.ubj")
    features_path = os.path.join(model_dir, "feature_names.json")
    labels_path = os.path.join(model_dir, "label_encoder.json")
    train_meta_path = os.path.join(model_dir, "train_metadata.json")

    train_dataset_name = "unknown"
    if os.path.exists(train_meta_path):
        with open(train_meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
            train_dataset_name = str(meta.get("train_dataset", "unknown"))

    if os.path.exists(bundle_path):
        bundle = joblib.load(bundle_path)
        model: xgb.XGBClassifier = bundle["model"]
        feature_names: List[str] = list(bundle["feature_names"])
        le: Optional[LabelEncoder] = bundle.get("label_encoder")
        class_names = [str(c) for c in le.classes_] if le is not None and hasattr(le, "classes_") else ["0", "1"]
        return model, feature_names, class_names, train_dataset_name

    model_file = json_model_path if os.path.exists(json_model_path) else ubj_model_path
    if not os.path.exists(model_file):
        raise FileNotFoundError(
            f"No saved XGBoost model found in '{model_dir}' "
            f"(expected rca_xgboost_bundle.joblib, xgboost_rca_model.json, or xgboost_rca_model.ubj)."
        )

    model = xgb.XGBClassifier()
    model.load_model(model_file)

    if os.path.exists(features_path):
        with open(features_path, "r", encoding="utf-8") as f:
            feature_names = json.load(f)
    else:
        feature_names = list(model.feature_names_in_) if getattr(model, "feature_names_in_", None) is not None else []

    if os.path.exists(labels_path):
        with open(labels_path, "r", encoding="utf-8") as f:
            class_names = [str(c) for c in json.load(f).get("classes", ["0", "1"])]
    else:
        class_names = ["0", "1"]

    return model, feature_names, class_names, train_dataset_name


def prepare_test_features(test_df: pd.DataFrame, feature_names: Sequence[str]) -> pd.DataFrame:
    """Align test DataFrame columns to exact training feature order; fill missing features with 0.0."""
    if not feature_names:
        raise ValueError("Feature names list is empty; cannot prepare test features.")

    X_test = pd.DataFrame(index=test_df.index)
    missing_cols: List[str] = []
    for col in feature_names:
        if col in test_df.columns:
            X_test[col] = pd.to_numeric(test_df[col], errors="coerce").fillna(0.0)
        else:
            X_test[col] = 0.0
            missing_cols.append(col)

    if missing_cols:
        print(f"[WARN] {len(missing_cols)} training features missing in test data; filled with 0.0: {missing_cols[:8]}")
    return X_test


def _compute_tp_tn_fp_fn(cm: np.ndarray, class_names: Sequence[str]) -> Dict[str, Dict[str, int]]:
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
        ax1.text(
            bar.get_x() + bar.get_width() / 2.0,
            val + 0.02,
            f"{val:.4f}",
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
        )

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


def _save_statistics_table_image(
    stats_table_df: pd.DataFrame,
    output_path: str,
    title: str = "Bảng Thống Kê Các Chỉ Số Qua Nhiều Lần Chạy",
) -> None:
    """Render the metric statistics DataFrame directly as a clean PNG table image."""
    if stats_table_df.empty:
        return

    n_rows, n_cols = stats_table_df.shape
    fig_w = max(10.5, n_cols * 1.45)
    fig_h = max(3.6, 1.4 + n_rows * 0.65)

    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    ax.axis("off")

    col_labels = list(stats_table_df.columns)
    cell_text = [
        [f"{val:.4f}" if isinstance(val, (float, np.floating)) else str(val) for val in row]
        for row in stats_table_df.itertuples(index=False, name=None)
    ]

    table = ax.table(
        cellText=cell_text,
        colLabels=col_labels,
        cellLoc="center",
        loc="center",
        bbox=[0.0, 0.02, 1.0, 0.86],
    )
    table.auto_set_font_size(False)
    table.set_fontsize(9)

    summary_col_indices = {
        idx for idx, col in enumerate(col_labels) if col in {"Metric", "Mean", "Std", "Min", "Max", "Median"}
    }

    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#cbd5e1")
        cell.set_linewidth(0.8)
        if r == 0:
            cell.set_facecolor("#1e3a8a")
            cell.set_text_props(color="white", fontweight="bold")
        else:
            if c in summary_col_indices:
                cell.set_facecolor("#eff6ff" if r % 2 == 1 else "#dbeafe")
                cell.set_text_props(color="#0f172a", fontweight="bold" if c in {0, 1} else "normal")
            else:
                cell.set_facecolor("#ffffff" if r % 2 == 1 else "#f8fafc")
                cell.set_text_props(color="#334155")

    ax.set_title(title, fontsize=12, fontweight="bold", pad=12, color="#0f172a")
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def _save_mean_std_bar_plot(
    agg_metrics: Dict[str, Dict[str, float]],
    output_path: str,
    title: str = "Trung Bình & Độ Lệch Chuẩn (Mean ± Std) Các Chỉ Số",
) -> None:
    """Save a bar chart with error bars showing Mean and Std across runs."""
    if not agg_metrics:
        return

    keys = [k for k in METRIC_KEYS if k in agg_metrics]
    labels = [k.replace("_", " ").title() for k in keys]
    means = [float(agg_metrics[k]["mean"]) for k in keys]
    stds = [float(agg_metrics[k]["std"]) for k in keys]
    colors = ["#2b6cb0", "#2f855a", "#d69e2e", "#805ad5"][: len(keys)]

    x = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(8.2, 5.0))
    bars = ax.bar(x, means, yerr=stds, capsize=6, color=colors, width=0.52, error_kw={"elinewidth": 1.4, "ecolor": "#1e293b"})

    ax.set_ylim(0.0, 1.20)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10)
    ax.set_ylabel("Score")
    ax.set_title(title, fontsize=12, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.4)

    for bar, m, s in zip(bars, means, stds):
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            min(1.13, m + s + 0.03),
            f"{m:.4f} ± {s:.4f}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
        )

    fig.tight_layout()
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)


def _build_statistics_table_df(summary_df: pd.DataFrame, agg_metrics: Dict[str, Dict[str, float]]) -> pd.DataFrame:
    rows: List[Dict[str, object]] = []
    for key in METRIC_KEYS:
        series = summary_df[key].astype(float)
        row: Dict[str, object] = {
            "Metric": key,
            "Mean": round(float(series.mean()), 4),
            "Std": round(float(series.std(ddof=0)), 4),
            "Min": round(float(series.min()), 4),
            "Max": round(float(series.max()), 4),
            "Median": round(float(series.median()), 4),
        }
        for idx, s_row in summary_df.iterrows():
            row[f"Run_{idx + 1}"] = round(float(s_row[key]), 4)
        rows.append(row)
        agg_metrics[key] = {
            "mean": row["Mean"],
            "std": row["Std"],
            "min": row["Min"],
            "max": row["Max"],
            "median": row["Median"],
        }
    return pd.DataFrame(rows)


def evaluate_model_on_test(
    args: argparse.Namespace,
    bootstrap_seed: Optional[int] = None,
    sample_frac: float = 1.0,
) -> Dict[str, object]:
    model, feature_names, class_names, train_dataset_name = load_trained_model(args.model_dir)
    test_df = load_test_dataset(
        test_data=args.test_data,
        test_dataset=args.test_dataset,
        cases_per_fault=args.cases_per_fault,
        max_samples=args.max_samples,
        data_dir=args.data_dir,
        force_fetch=args.fetch,
    )

    if bootstrap_seed is not None and 0.0 < sample_frac <= 1.0 and len(test_df) > 1:
        test_df = test_df.sample(frac=sample_frac, replace=True, random_state=bootstrap_seed).reset_index(drop=True)

    target_col = "fault_type" if "fault_type" in test_df.columns else "label"
    if target_col not in test_df.columns:
        raise ValueError(f"Test dataset must contain '{target_col}' column for evaluation.")

    X_test = prepare_test_features(test_df, feature_names)
    y_test = encode_binary_labels(test_df[target_col])
    y_pred = model.predict(X_test)
    probs = model.predict_proba(X_test)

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

    test_dataset_name = (
        ",".join(sorted(test_df["dataset"].astype(str).unique()))
        if "dataset" in test_df.columns
        else (args.test_dataset or args.test_data)
    )
    eval_title = f"Train: {train_dataset_name} | Test: {test_dataset_name}"

    os.makedirs(args.output_dir, exist_ok=True)
    _save_confusion_matrix_plot(
        cm,
        class_names,
        os.path.join(args.output_dir, "confusion_matrix.png"),
        title=eval_title,
    )
    _save_evaluation_metrics_plot(
        summary_metrics,
        report_dict,
        class_names,
        os.path.join(args.output_dir, "evaluation_metrics.png"),
        title=f"XGBoost RCA Evaluation Metrics ({eval_title})",
    )
    ranked_features = _save_feature_importance_plot(
        list(X_test.columns),
        model.feature_importances_,
        os.path.join(args.output_dir, "feature_importance.png"),
    )

    pred_labels = [class_names[int(i)] for i in y_pred]
    true_labels = [class_names[int(i)] for i in y_test]

    preview_cols = [
        c
        for c in ("case_id", "dataset", "run_id", "time", "timestamp", "root_cause_service", "injected_fault")
        if c in test_df.columns
    ]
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

    full_report = {
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_dir": args.model_dir,
        "train_dataset": train_dataset_name,
        "test_dataset": test_dataset_name,
        "n_test_rows": int(len(X_test)),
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
    report_path = os.path.join(args.output_dir, "evaluation_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(full_report, f, indent=2)

    print("\n" + "=" * 64)
    print(f"  XGBOOST RCAEVAL BINARY EVALUATION ({eval_title})")
    print("=" * 64)
    print(f"Accuracy   : {full_report['accuracy'] * 100:.2f}% ({full_report['accuracy']:.4f})")
    print(f"Precision  : {full_report['precision']:.4f}")
    print(f"Recall     : {full_report['recall']:.4f}")
    print(f"F1-score   : {full_report['f1_score']:.4f}")
    print(
        f"Confusion  : TP={full_report['tp']} | TN={full_report['tn']} | "
        f"FP={full_report['fp']} | FN={full_report['fn']}"
    )
    print("-" * 64)
    for cls in class_names:
        m = report_dict[cls]
        t = tp_tn_fp_fn[cls]
        print(
            f"  [{cls:8s}] F1={m['f1-score']:.3f} | P={m['precision']:.3f} | R={m['recall']:.3f} | "
            f"TP={t['TP']} FP={t['FP']} FN={t['FN']} TN={t['TN']}"
        )
    print("-" * 64)
    print(f"Saved evaluation report & plots to: {args.output_dir}")
    print("=" * 64 + "\n")
    return full_report


def run_multi_evaluations(args: argparse.Namespace) -> List[Dict[str, object]]:
    """Run evaluation multiple times across datasets, files, or bootstrap repeat counts."""
    run_configs: List[Tuple[str, argparse.Namespace, Optional[int]]] = []

    if args.test_files.strip():
        file_list = [p.strip() for p in args.test_files.split(",") if p.strip()]
        for idx, csv_path in enumerate(file_list, start=1):
            sub_args = argparse.Namespace(**vars(args))
            sub_args.test_data = csv_path
            sub_args.output_dir = os.path.join(args.output_dir, f"run_{idx}_{os.path.splitext(os.path.basename(csv_path))[0]}")
            run_configs.append((f"file_{idx}:{csv_path}", sub_args, None))
    elif args.test_datasets.strip():
        dataset_groups = [g.strip() for g in args.test_datasets.split(";") if g.strip()]
        for idx, ds_group in enumerate(dataset_groups, start=1):
            safe_name = ds_group.replace(",", "_").replace(" ", "")
            sub_args = argparse.Namespace(**vars(args))
            sub_args.test_dataset = ds_group
            sub_args.test_data = os.path.join(args.data_dir, f"rcaeval_test_{safe_name}.csv")
            sub_args.output_dir = os.path.join(args.output_dir, f"run_{idx}_{safe_name}")
            run_configs.append((f"dataset_{idx}:{ds_group}", sub_args, None))
    else:
        n_runs = max(1, int(args.runs))
        for idx in range(1, n_runs + 1):
            sub_args = argparse.Namespace(**vars(args))
            sub_args.output_dir = os.path.join(args.output_dir, f"run_{idx}") if n_runs > 1 else args.output_dir
            seed = (42 + idx) if n_runs > 1 else None
            run_configs.append((f"repeat_{idx}", sub_args, seed))

    all_reports: List[Dict[str, object]] = []
    summary_rows: List[Dict[str, object]] = []

    for tag, sub_args, seed in run_configs:
        print(f"\n>>> Running evaluation [{tag}] -> {sub_args.output_dir}")
        rep = evaluate_model_on_test(sub_args, bootstrap_seed=seed, sample_frac=args.sample_frac)
        rep["run_tag"] = tag
        all_reports.append(rep)
        summary_rows.append({
            "run_tag": tag,
            "test_dataset": rep.get("test_dataset", ""),
            "n_test_rows": rep.get("n_test_rows", 0),
            "accuracy": rep.get("accuracy", 0.0),
            "precision": rep.get("precision", 0.0),
            "recall": rep.get("recall", 0.0),
            "f1_score": rep.get("f1_score", 0.0),
            "tp": rep.get("tp", 0),
            "tn": rep.get("tn", 0),
            "fp": rep.get("fp", 0),
            "fn": rep.get("fn", 0),
            "output_dir": sub_args.output_dir,
        })

    os.makedirs(args.output_dir, exist_ok=True)
    summary_df = pd.DataFrame(summary_rows)
    agg_metrics: Dict[str, Dict[str, float]] = {}
    stats_table_df = _build_statistics_table_df(summary_df, agg_metrics)

    summary_csv = os.path.join(args.output_dir, "summary_all_runs.csv")
    stats_csv = os.path.join(args.output_dir, "metrics_statistics_table.csv")
    summary_json = os.path.join(args.output_dir, "summary_all_runs.json")
    table_img_path = os.path.join(args.output_dir, "metrics_statistics_table.png")
    bar_img_path = os.path.join(args.output_dir, "multi_run_mean_std.png")

    summary_df.to_csv(summary_csv, index=False)
    stats_table_df.to_csv(stats_csv, index=False)
    _save_statistics_table_image(stats_table_df, table_img_path)
    _save_mean_std_bar_plot(agg_metrics, bar_img_path)

    with open(summary_json, "w", encoding="utf-8") as f:
        json.dump(
            {
                "n_runs": len(all_reports),
                "aggregate": agg_metrics,
                "statistics_table": stats_table_df.to_dict(orient="records"),
                "runs": all_reports,
            },
            f,
            indent=2,
        )

    print("\n" + "=" * 72)
    print(f"  MULTI-RUN EVALUATION SUMMARY ({len(all_reports)} runs)")
    print("=" * 72)
    print(stats_table_df.to_string(index=False))
    print("-" * 72)
    print(f"  Summary CSV : {summary_csv}")
    print(f"  Stats CSV   : {stats_csv}")
    print(f"  Table PNG   : {table_img_path}")
    print(f"  Mean±Std PNG: {bar_img_path}")
    print("=" * 72 + "\n")
    return all_reports


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load trained XGBoost RCA model and evaluate on test dataset.")
    parser.add_argument("--model-dir", default="ml/models/xgboost_tt_ss_to_ob_binary", help="Directory containing saved model artifacts")
    parser.add_argument("--test-data", default="ml/data/rcaeval_test_ob.csv", help="Test dataset CSV path (e.g., Online Boutique OB)")
    parser.add_argument("--test-dataset", default="RE1-OB,RE2-OB", help="RCAEval test subsets (used if fetching --test-data)")
    parser.add_argument("--test-datasets", default="", help="Semicolon-separated dataset groups to test in sequence, e.g. 'RE1-OB;RE2-OB;RE1-OB,RE2-OB'")
    parser.add_argument("--test-files", default="", help="Comma-separated test CSV paths to evaluate in sequence")
    parser.add_argument("--cases-per-fault", type=int, default=5, help="Cases per fault per dataset when fetching (0 = all)")
    parser.add_argument("--max-samples", type=int, default=2000, help="Approx max rows when fetching (0 = all)")
    parser.add_argument("--data-dir", default="ml/data/rcaeval", help="Parquet cache directory")
    parser.add_argument("--fetch", action="store_true", help="Force re-download/rebuild test dataset CSV")
    parser.add_argument("--output-dir", default="ml/models/xgboost_tt_ss_to_ob_binary/eval", help="Directory to save evaluation outputs")
    parser.add_argument("--runs", type=int, default=1, help="Number of evaluation runs when using a single test target")
    parser.add_argument("--sample-frac", type=float, default=0.8, help="Bootstrap sample fraction per run when --runs > 1")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    has_multi_target = bool(args.test_datasets.strip() or args.test_files.strip() or args.runs > 1)
    if has_multi_target:
        run_multi_evaluations(args)
    else:
        evaluate_model_on_test(args)


if __name__ == "__main__":
    main()