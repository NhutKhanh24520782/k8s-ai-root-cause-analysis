"""Dataset downloader and feature preprocessor for phamquiluan/RCAEval (RE1)."""

from __future__ import annotations

import argparse
import json
import os
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from huggingface_hub import hf_hub_download

HF_REPO_ID = "phamquiluan/RCAEval"

ONLINE_BOUTIQUE_SERVICES: Tuple[str, ...] = (
    "adservice",
    "cartservice",
    "checkoutservice",
    "currencyservice",
    "emailservice",
    "frontend",
    "main",
    "paymentservice",
    "productcatalogservice",
    "recommendationservice",
    "redis",
    "shippingservice",
)

INGRESS_SERVICE_CANDIDATES: Tuple[str, ...] = (
    "frontend",
    "front-end",
    "ts-ui-dashboard",
)

KNOWN_METRIC_SUFFIXES: Tuple[str, ...] = (
    "cpu",
    "mem",
    "latency",
    "latency-50",
    "latency-90",
    "load",
    "workload",
    "error",
    "diskio",
    "socket",
)

EXCLUDED_SERVICES = {"PassthroughCluster", "frontend-external"}

CANONICAL_METRICS: Tuple[str, ...] = (
    "cpu",
    "mem_mib",
    "latency_ms",
    "latency50_ms",
    "load_rps",
    "error_rate",
)

METRIC_MIN_SCALES: Dict[str, float] = {
    "cpu": 1.0,
    "mem_mib": 1.0,
    "latency_ms": 0.25,
    "latency50_ms": 0.25,
    "load_rps": 1.0,
    "error_rate": 0.005,
}

BYTES_PER_MIB = 1024.0 * 1024.0


def ensure_cases_index(data_dir: str = "ml/data/rcaeval") -> pd.DataFrame:
    """Download (if missing) and load the RCAEval cases.parquet index."""
    os.makedirs(data_dir, exist_ok=True)
    index_path = os.path.join(data_dir, "cases.parquet")
    if not os.path.exists(index_path):
        hf_hub_download(
            repo_id=HF_REPO_ID,
            repo_type="dataset",
            filename="cases.parquet",
            local_dir=data_dir,
        )
    return pd.read_parquet(index_path)


def select_cases(
    cases_df: pd.DataFrame,
    dataset: str = "RE1-OB",
    cases_per_fault: int = 3,
    faults: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """Select balanced cases across fault types and distinct services.

    ``dataset`` may be a single subset (e.g. ``"RE1-OB"``) or comma-separated
    subsets (e.g. ``"RE1-OB,RE2-OB"``).
    """
    datasets = [d.strip() for d in dataset.split(",") if d.strip()]
    subset = cases_df[cases_df["dataset"].isin(datasets)].copy()
    if faults:
        subset = subset[subset["fault"].isin(faults)]
    if subset.empty:
        raise ValueError(f"No cases found for dataset={dataset!r}, faults={faults!r}")

    subset = subset.sort_values(by=["repetition", "root_cause_service", "case"])
    if cases_per_fault <= 0:
        return subset.reset_index(drop=True)

    selected_parts = []
    for _, grp in subset.groupby(["dataset", "fault"], sort=True):
        selected_parts.append(grp.head(cases_per_fault))
    return pd.concat(selected_parts, ignore_index=True)


def download_case_files(case_name: str, data_dir: str = "ml/data/rcaeval") -> Tuple[str, str]:
    """Ensure metrics.parquet and inject_time.txt exist locally for one case."""
    case_dir = os.path.join(data_dir, case_name)
    metrics_path = os.path.join(case_dir, "metrics.parquet")
    inject_path = os.path.join(case_dir, "inject_time.txt")

    if not os.path.exists(metrics_path):
        hf_hub_download(
            repo_id=HF_REPO_ID,
            repo_type="dataset",
            filename=f"{case_name}/metrics.parquet",
            local_dir=data_dir,
        )
    if not os.path.exists(inject_path):
        hf_hub_download(
            repo_id=HF_REPO_ID,
            repo_type="dataset",
            filename=f"{case_name}/inject_time.txt",
            local_dir=data_dir,
        )
    return metrics_path, inject_path


def _pick_first_series(df: pd.DataFrame, candidates: Sequence[str], scale: float = 1.0) -> np.ndarray:
    for col in candidates:
        if col in df.columns:
            series = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=np.float64)
            return series * scale
    return np.zeros(len(df), dtype=np.float64)


def discover_services(raw_df: pd.DataFrame) -> List[str]:
    """Discover service names dynamically from an RCAEval metrics DataFrame (OB, TT, SS)."""
    services = set()
    for col in raw_df.columns:
        if col == "time" or "_" not in col:
            continue
        svc, suffix = col.rsplit("_", 1)
        if suffix in KNOWN_METRIC_SUFFIXES and svc and svc not in EXCLUDED_SERVICES:
            services.add(svc)
    return sorted(services) if services else list(ONLINE_BOUTIQUE_SERVICES)


def infer_services_from_canonical(columns: Sequence[str]) -> List[str]:
    """Recover the list of service names from canonical telemetry column names."""
    services = [col[:-5] for col in columns if col.endswith("__cpu")]
    return services if services else list(ONLINE_BOUTIQUE_SERVICES)


def resolve_ingress_service(
    services: Sequence[str],
    canonical_df: Optional[pd.DataFrame] = None,
) -> str:
    """Resolve the ingress/frontend service name for OB, SS, or TT."""
    for candidate in INGRESS_SERVICE_CANDIDATES:
        if candidate in services:
            return candidate
    if canonical_df is not None and len(services) > 0:
        best_svc = services[0]
        best_load = -1.0
        for svc in services:
            col = f"{svc}__load_rps"
            if col in canonical_df.columns:
                mean_load = float(np.nanmean(canonical_df[col].to_numpy(dtype=np.float64)))
                if mean_load > best_load:
                    best_load = mean_load
                    best_svc = svc
        return best_svc
    return services[0] if services else "frontend"


def extract_canonical_telemetry(
    raw_df: pd.DataFrame,
    services: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """Normalize schema differences across RCAEval apps (OB, TT, SS) into canonical metrics."""
    resolved_services = list(services) if services is not None else discover_services(raw_df)
    df = raw_df.sort_values("time").reset_index(drop=True).ffill().bfill().fillna(0.0)
    data: Dict[str, np.ndarray] = {"time": df["time"].to_numpy(dtype=np.int64)}

    for svc in resolved_services:
        data[f"{svc}__cpu"] = _pick_first_series(df, [f"{svc}_cpu"], scale=1.0)
        data[f"{svc}__mem_mib"] = _pick_first_series(df, [f"{svc}_mem"], scale=1.0 / BYTES_PER_MIB)
        data[f"{svc}__latency_ms"] = _pick_first_series(
            df,
            [f"{svc}_latency", f"{svc}_latency-90", f"{svc}_latency-50"],
            scale=1000.0,
        )
        data[f"{svc}__latency50_ms"] = _pick_first_series(
            df,
            [f"{svc}_latency-50", f"{svc}_latency", f"{svc}_latency-90"],
            scale=1000.0,
        )
        data[f"{svc}__load_rps"] = _pick_first_series(
            df,
            [f"{svc}_load", f"{svc}_workload"],
            scale=1.0,
        )
        data[f"{svc}__error_rate"] = _pick_first_series(df, [f"{svc}_error"], scale=1.0)

    if "frontend-external_error" in df.columns:
        ext_err = _pick_first_series(df, ["frontend-external_error"], scale=1.0)
        ingress_svc = resolve_ingress_service(resolved_services)
        err_key = f"{ingress_svc}__error_rate"
        if err_key in data:
            data[err_key] = np.maximum(data[err_key], ext_err)
    return pd.DataFrame(data)


def compute_baseline_stats(
    canonical_df: pd.DataFrame,
    inject_time: int,
    services: Optional[Sequence[str]] = None,
    max_baseline_rows: int = 120,
) -> Dict[str, Dict[str, float]]:
    """Compute per-service healthy baseline mean and std strictly from pre-injection prefix."""
    resolved_services = (
        list(services) if services is not None else infer_services_from_canonical(list(canonical_df.columns))
    )
    normal_df = canonical_df[canonical_df["time"] < inject_time]
    if normal_df.empty:
        normal_df = canonical_df.iloc[: max(1, min(60, len(canonical_df) // 4))]
    else:
        normal_df = normal_df.iloc[:max_baseline_rows]

    stats: Dict[str, Dict[str, float]] = {}
    for svc in resolved_services:
        for metric in CANONICAL_METRICS:
            col = f"{svc}__{metric}"
            vals = normal_df[col].to_numpy(dtype=np.float64)
            mean_val = float(np.nanmean(vals)) if len(vals) else 0.0
            std_val = float(np.nanstd(vals)) if len(vals) else 0.0
            stats[col] = {
                "mean": mean_val,
                "std": max(std_val, METRIC_MIN_SCALES[metric]),
            }
    return stats


def _safe_quantile_top(arr: np.ndarray, k: int = 2) -> np.ndarray:
    """Return the k-th largest value per row (1-indexed)."""
    if arr.shape[1] < k:
        return arr[:, -1]
    return np.partition(arr, -k, axis=1)[:, -k]


def engineer_rca_features(
    canonical_df: pd.DataFrame,
    baseline_stats: Dict[str, Dict[str, float]],
    services: Optional[Sequence[str]] = None,
    rolling_window: int = 10,
) -> pd.DataFrame:
    """Build service-agnostic and ingress anomaly features from canonical telemetry."""
    resolved_services = (
        list(services) if services is not None else infer_services_from_canonical(list(canonical_df.columns))
    )
    n = len(canonical_df)
    n_svc = len(resolved_services)

    cpu_raw = np.zeros((n, n_svc), dtype=np.float64)
    cpu_z = np.zeros((n, n_svc), dtype=np.float64)
    cpu_ratio = np.zeros((n, n_svc), dtype=np.float64)

    mem_delta = np.zeros((n, n_svc), dtype=np.float64)
    mem_z = np.zeros((n, n_svc), dtype=np.float64)
    mem_ratio = np.zeros((n, n_svc), dtype=np.float64)
    mem_growth = np.zeros((n, n_svc), dtype=np.float64)

    lat_raw = np.zeros((n, n_svc), dtype=np.float64)
    lat_z = np.zeros((n, n_svc), dtype=np.float64)
    lat_ratio = np.zeros((n, n_svc), dtype=np.float64)
    lat50_ratio = np.zeros((n, n_svc), dtype=np.float64)
    lat_tail_vs_base = np.zeros((n, n_svc), dtype=np.float64)
    lat_jitter = np.zeros((n, n_svc), dtype=np.float64)

    load_z = np.zeros((n, n_svc), dtype=np.float64)
    load_ratio = np.zeros((n, n_svc), dtype=np.float64)
    load_drop_ratio = np.zeros((n, n_svc), dtype=np.float64)

    err_raw = np.zeros((n, n_svc), dtype=np.float64)
    err_z = np.zeros((n, n_svc), dtype=np.float64)

    for idx, svc in enumerate(resolved_services):
        cpu_col = f"{svc}__cpu"
        cpu_s = canonical_df[cpu_col].rolling(rolling_window, min_periods=1).mean()
        b_cpu = baseline_stats[cpu_col]
        cpu_raw[:, idx] = cpu_s.to_numpy(dtype=np.float64)
        cpu_z[:, idx] = np.clip((cpu_raw[:, idx] - b_cpu["mean"]) / b_cpu["std"], -20.0, 50.0)
        cpu_ratio[:, idx] = np.clip(
            (cpu_raw[:, idx] + METRIC_MIN_SCALES["cpu"]) / (b_cpu["mean"] + METRIC_MIN_SCALES["cpu"]),
            0.0,
            50.0,
        )

        mem_col = f"{svc}__mem_mib"
        mem_s = canonical_df[mem_col]
        b_mem = baseline_stats[mem_col]
        mem_vals = mem_s.to_numpy(dtype=np.float64)
        mem_delta[:, idx] = mem_vals - b_mem["mean"]
        mem_z[:, idx] = np.clip(mem_delta[:, idx] / b_mem["std"], -20.0, 50.0)
        mem_ratio[:, idx] = np.clip(
            (mem_vals + METRIC_MIN_SCALES["mem_mib"]) / (b_mem["mean"] + METRIC_MIN_SCALES["mem_mib"]),
            0.0,
            50.0,
        )
        mem_prev = mem_s.shift(rolling_window).bfill().to_numpy(dtype=np.float64)
        mem_growth[:, idx] = mem_vals - mem_prev

        lat_col = f"{svc}__latency_ms"
        lat_s = canonical_df[lat_col].rolling(rolling_window, min_periods=1).mean()
        lat_std_s = canonical_df[lat_col].rolling(rolling_window, min_periods=1).std().fillna(0.0)
        b_lat = baseline_stats[lat_col]
        lat_raw[:, idx] = lat_s.to_numpy(dtype=np.float64)
        lat_z[:, idx] = np.clip((lat_raw[:, idx] - b_lat["mean"]) / b_lat["std"], -20.0, 50.0)
        lat_ratio[:, idx] = np.clip(
            (lat_raw[:, idx] + METRIC_MIN_SCALES["latency_ms"]) / (b_lat["mean"] + METRIC_MIN_SCALES["latency_ms"]),
            0.0,
            50.0,
        )
        lat_jitter[:, idx] = lat_std_s.to_numpy(dtype=np.float64)

        lat50_col = f"{svc}__latency50_ms"
        b_lat50 = baseline_stats.get(lat50_col, b_lat)
        lat50_vals = canonical_df[lat50_col].rolling(rolling_window, min_periods=1).mean().to_numpy(dtype=np.float64)
        lat50_ratio[:, idx] = np.clip(
            (lat50_vals + METRIC_MIN_SCALES["latency50_ms"]) / (b_lat50["mean"] + METRIC_MIN_SCALES["latency50_ms"]),
            0.0,
            50.0,
        )
        cur_tail = (lat_raw[:, idx] + 0.5) / (lat50_vals + 0.5)
        base_tail = (b_lat["mean"] + 0.5) / (b_lat50["mean"] + 0.5)
        lat_tail_vs_base[:, idx] = np.clip(cur_tail / max(base_tail, 1e-3), 0.0, 50.0)

        load_col = f"{svc}__load_rps"
        load_s = canonical_df[load_col].rolling(rolling_window, min_periods=1).mean()
        b_load = baseline_stats[load_col]
        load_vals = load_s.to_numpy(dtype=np.float64)
        load_z[:, idx] = np.clip((load_vals - b_load["mean"]) / b_load["std"], -20.0, 50.0)
        load_ratio[:, idx] = np.clip(
            (load_vals + METRIC_MIN_SCALES["load_rps"]) / (b_load["mean"] + METRIC_MIN_SCALES["load_rps"]),
            0.0,
            50.0,
        )
        load_drop_ratio[:, idx] = np.clip(
            (b_load["mean"] - load_vals) / (b_load["mean"] + METRIC_MIN_SCALES["load_rps"]),
            -10.0,
            1.0,
        )

        err_col = f"{svc}__error_rate"
        err_vals = canonical_df[err_col].rolling(rolling_window, min_periods=1).mean().to_numpy(dtype=np.float64)
        b_err = baseline_stats[err_col]
        err_raw[:, idx] = err_vals
        err_z[:, idx] = np.clip((err_vals - b_err["mean"]) / b_err["std"], -20.0, 50.0)

    ingress_svc = resolve_ingress_service(resolved_services, canonical_df)
    frontend_idx = resolved_services.index(ingress_svc)

    max_cpu_z = np.max(cpu_z, axis=1)
    max_mem_z = np.max(mem_z, axis=1)
    max_lat_z = np.max(lat_z, axis=1)
    sum_err = np.sum(err_raw, axis=1)

    features = pd.DataFrame(
        {
            "max_cpu_pct": np.max(cpu_raw, axis=1),
            "mean_cpu_pct": np.mean(cpu_raw, axis=1),
            "max_cpu_z": max_cpu_z,
            "second_cpu_z": _safe_quantile_top(cpu_z, 2),
            "mean_cpu_z": np.mean(cpu_z, axis=1),
            "max_cpu_ratio": np.max(cpu_ratio, axis=1),
            "n_svc_cpu_z_gt3": np.sum(cpu_z > 3.0, axis=1).astype(np.float64),
            "max_mem_delta_mib": np.max(mem_delta, axis=1),
            "mean_mem_delta_mib": np.mean(mem_delta, axis=1),
            "max_mem_z": max_mem_z,
            "second_mem_z": _safe_quantile_top(mem_z, 2),
            "mean_mem_z": np.mean(mem_z, axis=1),
            "max_mem_ratio": np.max(mem_ratio, axis=1),
            "max_mem_growth_mib": np.max(mem_growth, axis=1),
            "n_svc_mem_z_gt3": np.sum(mem_z > 3.0, axis=1).astype(np.float64),
            "max_lat_ms": np.max(lat_raw, axis=1),
            "mean_lat_ms": np.mean(lat_raw, axis=1),
            "max_lat_z": max_lat_z,
            "second_lat_z": _safe_quantile_top(lat_z, 2),
            "mean_lat_z": np.mean(lat_z, axis=1),
            "max_lat_ratio": np.max(lat_ratio, axis=1),
            "max_lat50_ratio": np.max(lat50_ratio, axis=1),
            "max_lat_tail_vs_base": np.max(lat_tail_vs_base, axis=1),
            "max_lat_jitter_ms": np.max(lat_jitter, axis=1),
            "n_svc_lat_z_gt3": np.sum(lat_z > 3.0, axis=1).astype(np.float64),
            "max_load_ratio": np.max(load_ratio, axis=1),
            "min_load_ratio": np.min(load_ratio, axis=1),
            "max_load_drop_ratio": np.max(load_drop_ratio, axis=1),
            "mean_load_z": np.mean(load_z, axis=1),
            "max_error_rate": np.max(err_raw, axis=1),
            "sum_error_rate": sum_err,
            "max_error_z": np.max(err_z, axis=1),
            "n_svc_with_errors": np.sum(err_raw > 1e-4, axis=1).astype(np.float64),
            "frontend_cpu_z": cpu_z[:, frontend_idx],
            "frontend_mem_z": mem_z[:, frontend_idx],
            "frontend_lat_ms": lat_raw[:, frontend_idx],
            "frontend_lat_z": lat_z[:, frontend_idx],
            "frontend_load_ratio": load_ratio[:, frontend_idx],
            "frontend_error_rate": err_raw[:, frontend_idx],
            "cpu_to_mem_z_ratio": np.clip((np.maximum(max_cpu_z, 0.0) + 0.1) / (np.maximum(max_mem_z, 0.0) + 0.1), 0.0, 100.0),
            "lat_to_cpu_z_ratio": np.clip((np.maximum(max_lat_z, 0.0) + 0.1) / (np.maximum(max_cpu_z, 0.0) + 0.1), 0.0, 100.0),
            "lat_to_mem_z_ratio": np.clip((np.maximum(max_lat_z, 0.0) + 0.1) / (np.maximum(max_mem_z, 0.0) + 0.1), 0.0, 100.0),
            "error_to_lat_ratio": np.clip((sum_err * 100.0) / (np.maximum(max_lat_z, 0.0) + 0.5), 0.0, 100.0),
        }
    )

    return features.replace([np.inf, -np.inf], 0.0).fillna(0.0)


def rank_anomalous_services(
    canonical_row: pd.Series,
    baseline_stats: Dict[str, Dict[str, float]],
    services: Optional[Sequence[str]] = None,
    top_k: int = 3,
) -> List[Dict[str, float | str]]:
    """Rank services by maximum positive baseline z-score for localization evidence."""
    resolved_services = (
        list(services) if services is not None else infer_services_from_canonical(list(canonical_row.index))
    )
    scores = []
    for svc in resolved_services:
        best_metric = "cpu"
        best_z = -999.0
        for metric in ("cpu", "mem_mib", "latency_ms", "error_rate"):
            col = f"{svc}__{metric}"
            val = float(canonical_row.get(col, 0.0))
            base = baseline_stats[col]
            z = (val - base["mean"]) / base["std"]
            if z > best_z:
                best_z = z
                best_metric = metric
        scores.append(
            {
                "service": svc,
                "anomaly_z": round(float(best_z), 3),
                "primary_metric": best_metric,
            }
        )
    scores.sort(key=lambda item: float(item["anomaly_z"]), reverse=True)
    return scores[:top_k]


def _evenly_spaced_sample(df: pd.DataFrame, n_rows: int) -> pd.DataFrame:
    if n_rows <= 0 or len(df) <= n_rows:
        return df
    indices = np.linspace(0, len(df) - 1, num=n_rows, dtype=int)
    return df.iloc[indices]


def build_rcaeval_dataset(
    dataset: str = "RE1-OB",
    cases_per_fault: int = 5,
    max_samples: int = 2000,
    data_dir: str = "ml/data/rcaeval",
    output_csv: str = "ml/data/rcaeval_re1_ob_sample.csv",
    skip_post_inject_sec: int = 5,
    rolling_window: int = 10,
    balance_classes: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, float]]]:
    """Download selected RCAEval cases, engineer features, and export a binary (0/1) CSV."""
    cases_df = ensure_cases_index(data_dir=data_dir)
    selected = select_cases(cases_df, dataset=dataset, cases_per_fault=cases_per_fault)
    n_cases = len(selected)
    per_case_cap = max(20, max_samples // n_cases) if max_samples > 0 else 0

    frames = []
    baseline_snapshots: List[Dict[str, Dict[str, float]]] = []

    print(f"[*] Preparing {n_cases} cases from {dataset} (max_samples={max_samples})...")
    for _, row in selected.iterrows():
        case_name = str(row["case"])
        case_dataset = str(row["dataset"])
        fault_type = str(row["fault"])
        root_svc = str(row["root_cause_service"])

        metrics_path, inject_path = download_case_files(case_name, data_dir=data_dir)
        raw_df = pd.read_parquet(metrics_path)
        with open(inject_path, "r", encoding="utf-8") as f:
            inject_time = int(f.read().strip())

        services = discover_services(raw_df)
        canonical_df = extract_canonical_telemetry(raw_df, services=services)
        baseline_stats = compute_baseline_stats(canonical_df, inject_time, services=services)
        baseline_snapshots.append(baseline_stats)

        feat_df = engineer_rca_features(
            canonical_df,
            baseline_stats,
            services=services,
            rolling_window=rolling_window,
        )

        times = canonical_df["time"].to_numpy()
        feat_df["case_id"] = case_name
        feat_df["dataset"] = case_dataset
        feat_df["time"] = times
        feat_df["root_cause_service"] = root_svc
        feat_df["injected_fault"] = fault_type
        feat_df["fault_type"] = np.where(times < inject_time, 0, 1).astype(int)
        is_normal = feat_df["fault_type"] == 0

        valid_mask = (times < inject_time) | (times >= inject_time + skip_post_inject_sec)
        feat_df = feat_df[valid_mask]
        is_normal = is_normal[valid_mask]

        if per_case_cap > 0:
            norm_part = _evenly_spaced_sample(
                feat_df[is_normal], per_case_cap // 2
            )
            fault_part = _evenly_spaced_sample(
                feat_df[~is_normal], per_case_cap - (per_case_cap // 2)
            )
            feat_df = pd.concat([norm_part, fault_part], ignore_index=True)
        elif balance_classes:
            norm_df = feat_df[is_normal]
            fault_df = feat_df[~is_normal]
            min_len = min(len(norm_df), len(fault_df))
            if min_len > 0 and len(norm_df) != len(fault_df):
                norm_df = _evenly_spaced_sample(norm_df, min_len)
                fault_df = _evenly_spaced_sample(fault_df, min_len)
                feat_df = pd.concat([norm_df, fault_df], ignore_index=True)

        frames.append(feat_df)
        print(
            f"    + {case_name:32s} -> {len(feat_df):4d} rows "
            f"(dataset={case_dataset}, services={len(services)}, root={root_svc}, fault={fault_type})"
        )

    full_df = pd.concat(frames, ignore_index=True)
    os.makedirs(os.path.dirname(os.path.abspath(output_csv)), exist_ok=True)
    full_df.to_csv(output_csv, index=False)

    default_baselines: Dict[str, Dict[str, float]] = {}
    if baseline_snapshots:
        all_cols = sorted({col for snap in baseline_snapshots for col in snap})
        for col in all_cols:
            means = [snap[col]["mean"] for snap in baseline_snapshots if col in snap]
            stds = [snap[col]["std"] for snap in baseline_snapshots if col in snap]
            default_baselines[col] = {
                "mean": float(np.median(means)),
                "std": float(np.median(stds)),
            }

    baseline_path = os.path.splitext(output_csv)[0] + "_baselines.json"
    with open(baseline_path, "w", encoding="utf-8") as f:
        json.dump(default_baselines, f, indent=2)

    print(f"[OK] Saved processed dataset ({len(full_df)} rows, {full_df.shape[1]} cols) -> {output_csv}")
    print(f"[OK] Saved default service baselines -> {baseline_path}")
    return full_df, default_baselines


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Download & preprocess phamquiluan/RCAEval RE1 dataset.")
    parser.add_argument("--dataset", default="RE1-OB", help="RCAEval dataset subset (default: RE1-OB)")
    parser.add_argument("--cases-per-fault", type=int, default=5, help="Cases per fault class (0 = all)")
    parser.add_argument("--max-samples", type=int, default=2000, help="Approx max total rows (0 = all rows)")
    parser.add_argument("--data-dir", default="ml/data/rcaeval", help="Cache directory for parquet files")
    parser.add_argument("--output", default="ml/data/rcaeval_re1_ob_sample.csv", help="Output CSV path")
    parser.add_argument(
        "--no-balance",
        action="store_true",
        help="Disable per-case 1:1 normal/fault balancing when --max-samples is 0",
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    df, _ = build_rcaeval_dataset(
        dataset=args.dataset,
        cases_per_fault=args.cases_per_fault,
        max_samples=args.max_samples,
        data_dir=args.data_dir,
        output_csv=args.output,
        balance_classes=not args.no_balance,
    )
    print("\nClass distribution:")
    print(df["fault_type"].value_counts().to_string())


if __name__ == "__main__":
    main()
