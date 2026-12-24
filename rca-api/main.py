"""
rca-api/main.py
Endpoints:
    GET  /health   -> is the service up, and which model version is loaded
    POST /predict  -> window of per-service metrics in, fault / normal + suspected services out
    POST /alertmanager -> Alertmanager webhook: triggers RCA prediction in background
    GET  /metrics  -> Prometheus metrics about the API itself

Run locally (from the rca-api/ directory, with the model in ml/models/xgboost/):
    uvicorn main:app --port 8000
"""

import json
import math
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

from schemas import (
    AlertmanagerPayload,
    AlertmanagerAlert,
    HealthCheckResponse,
    PredictRequest,
    PredictResponse,
)

# Where the inference code and the exported model live. The defaults work when
# running from a clone of the repo; the Docker image overrides them with env vars.
REPO_ROOT = Path(__file__).resolve().parent.parent
ML_SRC_DIR = os.getenv("ML_SRC_DIR", str(REPO_ROOT / "ml" / "src"))
MODEL_DIR = os.getenv("MODEL_DIR", str(REPO_ROOT / "ml" / "models" / "xgboost"))
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.monitoring.svc.cluster.local:9090")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")
BEYLA_LATENCY_UNIT = os.getenv("BEYLA_LATENCY_UNIT", "s")

_LATENCY_UNIT_SCALES: Dict[str, float] = {
    "s": 1.0,
    "sec": 1.0,
    "seconds": 1.0,
    "ms": 1e-3,
    "milliseconds": 1e-3,
    "us": 1e-6,
    "microseconds": 1e-6,
}


def default_model_version() -> str:
    """When the model was trained (manifest.json written by ML), else the folder name."""
    try:
        with open(Path(MODEL_DIR) / "manifest.json", encoding="utf-8") as f:
            return json.load(f)["created_at_utc"]
    except (OSError, ValueError, KeyError):
        return Path(MODEL_DIR).name


MODEL_VERSION = os.getenv("MODEL_VERSION") or default_model_version()

# Reuse the inference modules handed over by ML (ml/src/predict_xgboost.py, rcaeval_loader.py).
sys.path.insert(0, ML_SRC_DIR)
from inference import InvalidWindow, RCAInference  # noqa: E402

# Metric names match the queries in
# monitoring/grafana-dashboards/rca-model-monitoring.json
INFERENCE_REQUESTS = Counter(
    "rca_inference_requests_total",
    "Total number of /predict requests received",
)
INFERENCE_DURATION = Histogram(
    "rca_inference_duration_seconds",
    "Time spent running model inference, in seconds",
)
MODEL_ERRORS = Counter(
    "rca_model_errors_total",
    "Total number of /predict requests that failed inside the model",
)
PREDICTIONS = Counter(
    "rca_predictions_total",
    "Total number of predictions, by predicted label (normal / fault)",
    ["root_cause"],
)
PREDICTION_CONFIDENCE = Gauge(
    "rca_prediction_confidence",
    "Confidence of the most recent prediction (0.0 to 1.0)",
)
FAULT_PROBABILITY = Gauge(
    "rca_fault_probability",
    "Fault probability of the most recent prediction (0.0 to 1.0)",
)

# Alertmanager webhook metrics
ALERTMANAGER_WEBHOOKS = Counter(
    "rca_alertmanager_webhooks_total",
    "Total number of Alertmanager webhook payloads received",
    ["status"],
)
ALERTMANAGER_DEDUP_SKIPPED = Counter(
    "rca_alertmanager_dedup_skipped_total",
    "Total number of Alertmanager alerts skipped due to deduplication",
)
ALERTMANAGER_PROCESSING_ERRORS = Counter(
    "rca_alertmanager_processing_errors_total",
    "Total number of errors during Alertmanager-triggered RCA processing",
)

# Deduplication cache: fingerprint -> timestamp of last processing
_DEDUP_CACHE: Dict[str, float] = {}
_DEDUP_TTL_SECONDS = 600  # 10 minutes


def _is_duplicate(fingerprint: str) -> bool:
    """Check if a fingerprint was processed within the TTL window."""
    now = time.time()
    if fingerprint in _DEDUP_CACHE:
        if now - _DEDUP_CACHE[fingerprint] < _DEDUP_TTL_SECONDS:
            return True
        # Expired, remove
        del _DEDUP_CACHE[fingerprint]
    return False


def _mark_processed(key: str) -> None:
    """Mark an alert key as processed."""
    _DEDUP_CACHE[key] = time.time()


def _parse_starts_at(starts_at: str) -> datetime:
    """Parse Alertmanager startsAt timestamp."""
    # Alertmanager sends RFC3339/ISO8601 timestamps
    try:
        return datetime.fromisoformat(starts_at.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return datetime.now(timezone.utc)


def _wait_for_starts_at(starts_at: str, min_wait: int = 30, max_wait: int = 60) -> None:
    """Wait until startsAt + min_wait has passed, up to max_wait seconds."""
    try:
        starts_at_dt = _parse_starts_at(starts_at)
        now = datetime.now(timezone.utc)
        target = starts_at_dt + timedelta(seconds=min_wait)
        wait_seconds = (target - now).total_seconds()
        if wait_seconds > 0:
            wait_seconds = min(wait_seconds, max_wait)
            print(f"   [INFO] Waiting {wait_seconds:.0f}s after startsAt before querying metrics")
            time.sleep(wait_seconds)
    except Exception as e:
        print(f"   [WARN] Could not parse startsAt '{starts_at}': {e}, proceeding immediately")


def _query_prometheus_range(prom_url: str, promql: str, start: int, end: int, step: int = 15) -> dict:
    """Query Prometheus /api/v1/query_range."""
    import urllib.parse
    import urllib.request

    params = urllib.parse.urlencode({
        "query": promql,
        "start": start,
        "end": end,
        "step": f"{step}s",
    })
    url = f"{prom_url.rstrip('/')}/api/v1/query_range?{params}"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            if body.get("status") != "success":
                raise RuntimeError(f"Prometheus query failed: {body}")
            return body
    except Exception as e:
        raise RuntimeError(f"Prometheus query error: {e}")


_POD_HASH_RE = re.compile(r"-[a-z0-9]{5,10}-[a-z0-9]{5}$")


def _pod_to_service(pod: str) -> str:
    """Strip Kubernetes pod hash suffix (e.g. `-abc12345de-x7y8z`) to get service name."""
    return _POD_HASH_RE.sub("", pod)


def _is_valid_namespace(ns: str) -> bool:
    """Validate Kubernetes namespace name (DNS-1123 label subset)."""
    return bool(re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", ns))


def _extract_series(
    body: dict,
    label_key: str = "pod",
    agg: str = "sum",
    scale: float = 1.0,
    min_value: Optional[float] = 0.0,
    max_value: Optional[float] = None,
) -> dict[str, dict[int, float]]:
    """Convert Prometheus query_range matrix result to {service: {ts: value}}.

    - Resolves Deployment name from `label_key`, falling back across
      `k8s_deployment_name`, `deployment`, `k8s_pod_name`, and `pod` (stripping pod hashes).
    - Skips `load-generator`, `rca-api`, and non-finite (`NaN`/`Inf`) samples so
      carry-forward preserves the last valid observation.
    - Combines multiple series for the same (service, timestamp) with `sum` (for
      additive replica metrics like CPU, Memory, Load) or `max` (for quantiles/ratios).
    """
    series_map: dict[str, dict[int, float]] = {}
    for item in body.get("data", {}).get("result", []):
        metric_labels = item.get("metric", {})
        raw_label = metric_labels.get(label_key, "")
        effective_key = label_key
        if not raw_label:
            for candidate in ("k8s_deployment_name", "deployment", "k8s_pod_name", "pod"):
                if metric_labels.get(candidate):
                    raw_label = metric_labels[candidate]
                    effective_key = candidate
                    break
        if not raw_label:
            continue

        service = (
            _pod_to_service(raw_label)
            if effective_key in ("pod", "k8s_pod_name")
            else raw_label
        )
        if service in ("load-generator", "rca-api"):
            continue

        ts_values = series_map.setdefault(service, {})
        for ts, val in item.get("values", []):
            try:
                ts_int = int(float(ts))
                fval = float(val) * scale
            except (ValueError, TypeError):
                continue
            if not math.isfinite(fval):
                continue
            if min_value is not None and fval < min_value:
                fval = min_value
            if max_value is not None and fval > max_value:
                fval = max_value

            if ts_int in ts_values:
                if agg == "max":
                    ts_values[ts_int] = max(ts_values[ts_int], fval)
                else:
                    ts_values[ts_int] = ts_values[ts_int] + fval
            else:
                ts_values[ts_int] = fval
    return series_map


def _build_samples_from_prometheus(
    prom_url: str,
    namespace: str,
    start: int,
    end: int,
    step: int = 15,
    metric_keys: Optional[List[str]] = None,
    latency_unit: Optional[str] = None,
) -> tuple[List[Dict[str, Any]], List[str]]:
    """Build RCA API MetricSample list from cAdvisor, kube-state-metrics, and Beyla HTTP/gRPC metrics.

    Units match `rca-api/schemas.py` and `ml/src/rcaeval_loader.py`:
      - `<service>_cpu`: % of one core (100.0 == 1 core), summed across replicas
      - `<service>_mem`: bytes, summed across replicas
      - `<service>_latency`: p90 server latency in seconds
      - `<service>_latency-50`: p50 server latency in seconds
      - `<service>_load`: request rate in requests/second, summed across replicas
      - `<service>_error`: error ratio in [0.0, 1.0] (max of HTTP 5xx / gRPC != OK ratio and deployment unavailability)
    """
    if not _is_valid_namespace(namespace):
        raise ValueError(f"Invalid namespace: {namespace!r}")

    unit_key = (latency_unit or BEYLA_LATENCY_UNIT or "s").strip().lower()
    if unit_key not in _LATENCY_UNIT_SCALES:
        raise ValueError(f"Unsupported latency_unit: {latency_unit!r}. Expected one of {sorted(_LATENCY_UNIT_SCALES)}")
    latency_scale = _LATENCY_UNIT_SCALES[unit_key]

    # 1. Container CPU (% of one core) & Memory (bytes) from cAdvisor — unchanged
    cpu_q = (
        f'sum by (pod) (rate(container_cpu_usage_seconds_total'
        f'{{namespace="{namespace}",container!="",container!="POD"}}[1m])) * 100'
    )
    mem_q = (
        f'sum by (pod) (container_memory_working_set_bytes'
        f'{{namespace="{namespace}",container!="",container!="POD"}})'
    )

    # 2. HTTP & gRPC server p90 / p50 latency (seconds), load (req/s), and error ratio (0..1) from Grafana Beyla
    lat90_q = (
        f'histogram_quantile(0.90, '
        f'sum by (k8s_deployment_name, le) (rate(http_server_request_duration_seconds_bucket'
        f'{{k8s_namespace_name="{namespace}"}}[1m])) '
        f'or '
        f'sum by (k8s_deployment_name, le) (rate(rpc_server_call_duration_seconds_bucket'
        f'{{k8s_namespace_name="{namespace}"}}[1m])))'
    )
    lat50_q = (
        f'histogram_quantile(0.50, '
        f'sum by (k8s_deployment_name, le) (rate(http_server_request_duration_seconds_bucket'
        f'{{k8s_namespace_name="{namespace}"}}[1m])) '
        f'or '
        f'sum by (k8s_deployment_name, le) (rate(rpc_server_call_duration_seconds_bucket'
        f'{{k8s_namespace_name="{namespace}"}}[1m])))'
    )
    load_q = (
        f'sum by (k8s_deployment_name) (rate(http_server_request_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}"}}[1m])) '
        f'or '
        f'sum by (k8s_deployment_name) (rate(rpc_server_call_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}"}}[1m]))'
    )
    http_rpc_err_q = (
        f'((sum by (k8s_deployment_name) (rate(http_server_request_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}",http_response_status_code=~"5.."}}[1m])) '
        f'or 0 * sum by (k8s_deployment_name) (rate(http_server_request_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}"}}[1m]))) '
        f'/ (sum by (k8s_deployment_name) (rate(http_server_request_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}"}}[1m])) > 0)) '
        f'or '
        f'((sum by (k8s_deployment_name) (rate(rpc_server_call_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}",rpc_response_status_code!="OK"}}[1m])) '
        f'or 0 * sum by (k8s_deployment_name) (rate(rpc_server_call_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}"}}[1m]))) '
        f'/ (sum by (k8s_deployment_name) (rate(rpc_server_call_duration_seconds_count'
        f'{{k8s_namespace_name="{namespace}"}}[1m])) > 0))'
    )
    avail_err_q = (
        f'1 - clamp_max(max by (deployment) (kube_deployment_status_replicas_available'
        f'{{namespace="{namespace}"}}), 1)'
    )

    cpu_data = _extract_series(_query_prometheus_range(prom_url, cpu_q, start, end, step), label_key="pod", agg="sum")
    mem_data = _extract_series(_query_prometheus_range(prom_url, mem_q, start, end, step), label_key="pod", agg="sum")
    lat90_data = _extract_series(
        _query_prometheus_range(prom_url, lat90_q, start, end, step),
        label_key="k8s_deployment_name",
        agg="max",
        scale=latency_scale,
    )
    lat50_data = _extract_series(
        _query_prometheus_range(prom_url, lat50_q, start, end, step),
        label_key="k8s_deployment_name",
        agg="max",
        scale=latency_scale,
    )
    load_data = _extract_series(
        _query_prometheus_range(prom_url, load_q, start, end, step),
        label_key="k8s_deployment_name",
        agg="sum",
    )
    http_rpc_err_data = _extract_series(
        _query_prometheus_range(prom_url, http_rpc_err_q, start, end, step),
        label_key="k8s_deployment_name",
        agg="max",
        min_value=0.0,
        max_value=1.0,
    )
    avail_err_data = _extract_series(
        _query_prometheus_range(prom_url, avail_err_q, start, end, step),
        label_key="deployment",
        agg="max",
        min_value=0.0,
        max_value=1.0,
    )

    all_data = (cpu_data, mem_data, lat90_data, lat50_data, load_data, http_rpc_err_data, avail_err_data)
    timestamps = sorted({ts for data in all_data for svc in data.values() for ts in svc.keys()})
    if not timestamps:
        raise RuntimeError(f"No Prometheus samples found in namespace '{namespace}' for {start}..{end}.")

    services = sorted({svc for data in all_data for svc in data.keys()})
    if metric_keys is None:
        metric_keys = (
            [f"{svc}_cpu" for svc in services]
            + [f"{svc}_mem" for svc in services]
            + [f"{svc}_latency" for svc in services]
            + [f"{svc}_latency-50" for svc in services]
            + [f"{svc}_load" for svc in services]
            + [f"{svc}_error" for svc in services]
        )

    # Build carry-forward lookup: for each service, sorted list of (ts, value).
    # Missing samples use the last known value instead of 0.0 to avoid false anomalies.
    cpu_series = {svc: sorted(data.items()) for svc, data in cpu_data.items()}
    mem_series = {svc: sorted(data.items()) for svc, data in mem_data.items()}
    lat90_series = {svc: sorted(data.items()) for svc, data in lat90_data.items()}
    lat50_series = {svc: sorted(data.items()) for svc, data in lat50_data.items()}
    load_series = {svc: sorted(data.items()) for svc, data in load_data.items()}
    http_rpc_err_series = {svc: sorted(data.items()) for svc, data in http_rpc_err_data.items()}
    avail_err_series = {svc: sorted(data.items()) for svc, data in avail_err_data.items()}

    def _carry_forward(series: dict[str, list[tuple[int, float]]], svc: str, ts: int) -> float:
        points = series.get(svc, [])
        if not points:
            return 0.0
        lo, hi = 0, len(points)
        while lo < hi:
            mid = (lo + hi) // 2
            if points[mid][0] <= ts:
                lo = mid + 1
            else:
                hi = mid
        return points[lo - 1][1] if lo > 0 else 0.0

    series_by_suffix = {
        "cpu": cpu_series,
        "mem": mem_series,
        "latency": lat90_series,
        "latency-50": lat50_series,
        "load": load_series,
    }

    samples = []
    for ts in timestamps:
        metrics: dict = {}
        for key in metric_keys:
            if "_" not in key:
                continue
            svc, suffix = key.rsplit("_", 1)
            if suffix in series_by_suffix:
                metrics[key] = _carry_forward(series_by_suffix[suffix], svc, ts)
            elif suffix == "error":
                metrics[key] = min(
                    1.0,
                    max(
                        _carry_forward(http_rpc_err_series, svc, ts),
                        _carry_forward(avail_err_series, svc, ts),
                    ),
                )
        samples.append({"time": ts, "metrics": metrics})

    return samples, metric_keys


def _post_slack(webhook_url: str, text: str) -> None:
    """Send a plain-text Slack message (no Block Kit, no color coding)."""
    import urllib.request

    payload = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        method="POST",
    )
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"   [OK] Slack error message sent (Status: {resp.status})")
    except Exception as exc:
        print(f"   [WARN] Slack error message failed: {exc}")


def _send_slack_notification(
    webhook_url: str,
    alert_name: str,
    service: str,
    namespace: str,
    env: str,
    predicted_rca: str,
    confidence: float,
    fault_probability: float,
    suspected_services: List[Dict[str, Any]],
    timestamp: int,
    prom_url: str,
) -> None:
    """Send Slack notification with RCA analysis results."""
    import urllib.request

    percentage = round(confidence * 100, 1)

    if predicted_rca == "fault":
        emoji = "🔴"
        severity = "critical"
    elif predicted_rca == "warning":
        emoji = "🟡"
        severity = "warning"
    else:
        emoji = "🟢"
        severity = "good"

    candidate_text = "\n".join([
        f"• *{c.get('service', 'unknown')}* — {c.get('primary_metric', '?')}: z={round(c.get('anomaly_z', 0), 1)}"
        for c in suspected_services[:3]
    ])

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{emoji} AIOps RCA Analysis Result",
                "emoji": True
            }
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*🚨 Alert:* `{alert_name}`"},
                {"type": "mrkdwn", "text": f"*📦 Service:* `{service}`"},
                {"type": "mrkdwn", "text": f"*🏷️ Namespace:* `{namespace}`"},
                {"type": "mrkdwn", "text": f"*🌍 Env:* `{env}`"},
                {"type": "mrkdwn", "text": f"*🔍 RCA Result:* `{predicted_rca}`"},
                {"type": "mrkdwn", "text": f"*📊 Confidence:* `{percentage}%`"},
                {"type": "mrkdwn", "text": f"*⏱ Time:* `{time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}`"},
            ]
        },
        {
            "type": "divider"
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Top Root Causes:*\n{candidate_text}"
            }
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "🔍 Mở Prometheus"},
                    "url": prom_url,
                }
            ]
        },
        {
            "type": "context",
            "elements": [
                {"type": "plain_text", "text": "Generated by RCA API (not raw Alertmanager alert)", "emoji": True}
            ]
        }
    ]

    payload = json.dumps({
        "blocks": blocks,
        "username": "AIOps-RCA-Bot",
        "icon_emoji": "🤖"
    }).encode("utf-8")

    req = urllib.request.Request(
        webhook_url,
        data=payload,
        method="POST",
    )
    req.add_header("Content-Type", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"   [OK] Slack notification sent (Status: {resp.status})")
    except Exception as exc:
        print(f"   [WARN] Slack notification failed (non-fatal): {exc}")


def _process_alertmanager_alert(
    alert: AlertmanagerAlert,
    inference: RCAInference,
    prom_url: str,
    slack_webhook_url: str,
) -> None:
    """Process a single Alertmanager alert: wait, query metrics, predict, send Slack."""
    # Default values so the except block can reference them safely
    namespace = "microservices-dev"
    service = "unknown"
    env = "dev"
    alert_name = "unknown"

    try:
        status = alert.status
        if status != "firing":
            print(f"   [INFO] Skipping alert {alert.fingerprint[:8]}... status={status}")
            return

        # Extract alert info inside try so errors are caught by the except block
        labels = alert.labels
        namespace = labels.namespace or "microservices-dev"
        service = labels.service or (_pod_to_service(labels.pod) if labels.pod else "") or "unknown"
        env = labels.env or "dev"
        alert_name = labels.alertname or "unknown"
        starts_at = alert.startsAt

        # Dedup key by alertname/namespace/service so distinct services are never skipped
        dedup_key = f"{alert_name}/{namespace}/{service}"
        if _is_duplicate(dedup_key):
            ALERTMANAGER_DEDUP_SKIPPED.inc()
            print(f"   [INFO] Skipping duplicate alert {dedup_key} (within {_DEDUP_TTL_SECONDS}s)")
            return

        # Mark as processed BEFORE waiting, so repeated webhooks during the wait are skipped
        _mark_processed(dedup_key)
        ALERTMANAGER_WEBHOOKS.labels(status="processing").inc()

        print(f"   [INFO] Processing alert: {alert_name} (service={service}, namespace={namespace}, env={env})")

        # Wait for startsAt + 30s (up to 60s max) so metrics are available in Prometheus
        _wait_for_starts_at(starts_at, min_wait=30, max_wait=60)

        # Determine time window: baseline before startsAt, fault window after
        starts_at_dt = _parse_starts_at(starts_at)
        starts_at_ts = int(starts_at_dt.timestamp())

        # Baseline: 30 minutes to 10 minutes before startsAt (avoids the fault window itself)
        baseline_start = starts_at_ts - 1800
        baseline_end = starts_at_ts - 600

        # Fault window: last 3 minutes up to startsAt (avoids future timestamps)
        fault_end = starts_at_ts
        fault_start = starts_at_ts - 180

        print(f"   [INFO] Collecting baseline metrics ({baseline_start}..{baseline_end})")
        try:
            baseline_samples, metric_keys = _build_samples_from_prometheus(
                prom_url, namespace, baseline_start, baseline_end
            )
        except RuntimeError as exc:
            if "No Prometheus samples found" not in str(exc):
                raise
            # Freshly booted Prometheus (<10m uptime): fall back to pre-fault window (10m..3m15s ago)
            fallback_start = starts_at_ts - 600
            fallback_end = fault_start - 15
            print(
                f"   [WARN] Baseline window {baseline_start}..{baseline_end} empty; "
                f"falling back to {fallback_start}..{fallback_end}"
            )
            baseline_samples, metric_keys = _build_samples_from_prometheus(
                prom_url, namespace, fallback_start, fallback_end
            )
        print(f"   [OK] Collected {len(baseline_samples)} baseline samples")

        print(f"   [INFO] Collecting fault window metrics ({fault_start}..{fault_end})")
        fault_samples, _ = _build_samples_from_prometheus(
            prom_url, namespace, fault_start, fault_end, metric_keys=metric_keys
        )
        print(f"   [OK] Collected {len(fault_samples)} fault window samples")

        # Call RCA prediction: (samples, baseline_samples)
        print(f"   [INFO] Calling RCA prediction...")
        result = inference.predict(fault_samples, baseline_samples)

        print(f"   [OK] RCA prediction: {result['predicted_label']} (confidence: {result['confidence']:.4f})")
        suspected = [s.get("service", "?") for s in result["suspected_services"]]
        print(f"   [INFO] Suspected services: {suspected}")

        # Update Prometheus metrics for the alert path
        PREDICTIONS.labels(root_cause=result["predicted_label"]).inc()
        PREDICTION_CONFIDENCE.set(result["confidence"])
        FAULT_PROBABILITY.set(result["fault_probability"])

        # Send Slack notification
        if slack_webhook_url:
            _send_slack_notification(
                webhook_url=slack_webhook_url,
                alert_name=alert_name,
                service=service,
                namespace=namespace,
                env=env,
                predicted_rca=result["predicted_label"],
                confidence=result["confidence"],
                fault_probability=result["fault_probability"],
                suspected_services=result["suspected_services"],
                timestamp=result["timestamp"],
                prom_url=prom_url,
            )
        else:
            print("   [WARN] SLACK_WEBHOOK_URL not set, skipping Slack notification")

        ALERTMANAGER_WEBHOOKS.labels(status="success").inc()

    except Exception as e:
        ALERTMANAGER_PROCESSING_ERRORS.inc()
        ALERTMANAGER_WEBHOOKS.labels(status="error").inc()
        print(f"   [ERR] Error processing alert {alert.fingerprint[:8]}...: {e}", file=sys.stderr)
        # Send a plain-text Slack error message so the user is not left in silence
        if slack_webhook_url:
            _post_slack(
                slack_webhook_url,
                f":warning: RCA API không xử lý được alert `{alert_name}` (service={service}, namespace={namespace}): {e}",
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the model once at startup and keep it in memory. If the model files
    # are missing the service refuses to start, which is what we want.
    app.state.inference = RCAInference(model_dir=MODEL_DIR)
    yield


app = FastAPI(title="RCA API", lifespan=lifespan)


@app.get("/health", response_model=HealthCheckResponse)
def health():
    return HealthCheckResponse(status="ok", model_version=MODEL_VERSION)


@app.post("/predict", response_model=PredictResponse)
def predict(body: PredictRequest, request: Request):
    INFERENCE_REQUESTS.inc()
    started = time.perf_counter()

    data = body.model_dump()
    try:
        result = request.app.state.inference.predict(data["samples"], data["baseline_samples"])
    except InvalidWindow as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        MODEL_ERRORS.inc()
        raise HTTPException(status_code=500, detail="Model inference failed") from exc
    finally:
        INFERENCE_DURATION.observe(time.perf_counter() - started)

    PREDICTIONS.labels(root_cause=result["predicted_label"]).inc()
    PREDICTION_CONFIDENCE.set(result["confidence"])
    FAULT_PROBABILITY.set(result["fault_probability"])
    return PredictResponse(**result, model_version=MODEL_VERSION)


@app.post("/alertmanager")
def alertmanager_webhook(
    payload: AlertmanagerPayload,
    background_tasks: BackgroundTasks,
    request: Request,
):
    """Alertmanager webhook endpoint. Receives alerts and triggers RCA prediction in background."""
    ALERTMANAGER_WEBHOOKS.labels(status="received").inc()

    firing_alerts = [a for a in payload.alerts if a.status == "firing"]
    print(f"   [INFO] Received Alertmanager webhook: {len(payload.alerts)} total, {len(firing_alerts)} firing")

    for alert in firing_alerts:
        background_tasks.add_task(
            _process_alertmanager_alert,
            alert,
            request.app.state.inference,
            PROMETHEUS_URL,
            SLACK_WEBHOOK_URL,
        )

    return {"status": "accepted", "firing_alerts": len(firing_alerts)}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
