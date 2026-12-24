"""
rca-api/tests/test_alertmanager_flow.py

Unit & integration tests for the Prometheus -> RCA API -> XGBoost -> Slack flow
with Grafana Beyla HTTP/gRPC telemetry (`latency`, `latency-50`, `load`, `error`)
alongside cAdvisor CPU/Memory and kube-state-metrics availability.

Run from the repository root:
    python -m pytest rca-api/tests -v
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

import pytest
import yaml
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "rca-api"))

import main as rca_main  # noqa: E402

MIB = 1024 * 1024


def _matrix(series: List[tuple[Dict[str, str], List[tuple[int, Any]]]]) -> dict:
    """Build a Prometheus /api/v1/query_range matrix response payload."""
    return {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [
                {
                    "metric": labels,
                    "values": [[ts, str(val)] for ts, val in points],
                }
                for labels, points in series
            ],
        },
    }


def _dispatch_by_query(promql: str, table: Dict[str, dict]) -> dict:
    """Route a PromQL query string from `_build_samples_from_prometheus` to mocked results."""
    if "container_cpu_usage_seconds_total" in promql:
        return table.get("cpu", _matrix([]))
    if "container_memory_working_set_bytes" in promql:
        return table.get("mem", _matrix([]))
    if "histogram_quantile(0.90" in promql:
        return table.get("lat90", _matrix([]))
    if "histogram_quantile(0.50" in promql:
        return table.get("lat50", _matrix([]))
    if 'http_response_status_code=~"5.."' in promql or 'rpc_response_status_code!="OK"' in promql:
        return table.get("http_rpc_err", _matrix([]))
    if "_count" in promql:
        return table.get("load", _matrix([]))
    if "kube_deployment_status_replicas_available" in promql:
        return table.get("avail_err", _matrix([]))
    raise AssertionError(f"Unexpected PromQL query: {promql}")


def test_queries_cpu_mem_latency_load_error_with_verified_beyla_names(monkeypatch):
    captured_queries: List[str] = []
    ts_list = [1000, 1015]

    table = {
        "cpu": _matrix([({"pod": "frontend-54f47bbc-2t6ff"}, [(1000, 4.5), (1015, 5.0)])]),
        "mem": _matrix([({"pod": "frontend-54f47bbc-2t6ff"}, [(1000, 32 * MIB), (1015, 33 * MIB)])]),
        "lat90": _matrix([({"k8s_deployment_name": "frontend"}, [(1000, 0.042), (1015, 0.048)])]),
        "lat50": _matrix([({"k8s_deployment_name": "frontend"}, [(1000, 0.015), (1015, 0.018)])]),
        "load": _matrix([({"k8s_deployment_name": "frontend"}, [(1000, 24.5), (1015, 26.0)])]),
        "http_rpc_err": _matrix([({"k8s_deployment_name": "frontend"}, [(1000, 0.02), (1015, 0.05)])]),
        "avail_err": _matrix([({"deployment": "frontend"}, [(1000, 0.0), (1015, 0.0)])]),
    }

    def fake_query(prom_url: str, promql: str, start: int, end: int, step: int = 15) -> dict:
        captured_queries.append(promql)
        return _dispatch_by_query(promql, table)

    monkeypatch.setattr(rca_main, "_query_prometheus_range", fake_query)

    samples, keys = rca_main._build_samples_from_prometheus(
        "http://prom:9090", "microservices-dev", 1000, 1015, step=15
    )

    # All 7 telemetry queries executed with exact Beyla v3.46.0 metric & label names
    assert len(captured_queries) == 7
    joined = "\n".join(captured_queries)
    assert "http_server_request_duration_seconds_bucket" in joined
    assert "rpc_server_call_duration_seconds_bucket" in joined
    assert "http_server_request_duration_seconds_count" in joined
    assert "rpc_server_call_duration_seconds_count" in joined
    assert 'k8s_namespace_name="microservices-dev"' in joined
    assert "k8s_deployment_name" in joined
    assert 'http_response_status_code=~"5.."' in joined
    assert 'rpc_response_status_code!="OK"' in joined

    assert keys == [
        "frontend_cpu",
        "frontend_mem",
        "frontend_latency",
        "frontend_latency-50",
        "frontend_load",
        "frontend_error",
    ]
    assert [s["time"] for s in samples] == ts_list
    assert samples[1]["metrics"] == {
        "frontend_cpu": pytest.approx(5.0),
        "frontend_mem": pytest.approx(33 * MIB),
        "frontend_latency": pytest.approx(0.048),
        "frontend_latency-50": pytest.approx(0.018),
        "frontend_load": pytest.approx(26.0),
        "frontend_error": pytest.approx(0.05),
    }


def test_unit_conversion_seconds_milliseconds_and_error_ratio_clamping(monkeypatch):
    table = {
        "cpu": _matrix([({"pod": "payment-service-58974c8775-t9lt4"}, [(1000, 2.0)])]),
        "mem": _matrix([({"pod": "payment-service-58974c8775-t9lt4"}, [(1000, 28 * MIB)])]),
        # Raw values in milliseconds (240 ms p90, 85 ms p50) to verify ms -> seconds conversion
        "lat90": _matrix([({"k8s_deployment_name": "payment-service"}, [(1000, 240.0)])]),
        "lat50": _matrix([({"k8s_deployment_name": "payment-service"}, [(1000, 85.0)])]),
        "load": _matrix([({"k8s_deployment_name": "payment-service"}, [(1000, 12.5)])]),
        # Slight floating-point overshoot > 1.0 must be clamped to 1.0
        "http_rpc_err": _matrix([({"k8s_deployment_name": "payment-service"}, [(1000, 1.0004)])]),
        "avail_err": _matrix([]),
    }

    monkeypatch.setattr(
        rca_main,
        "_query_prometheus_range",
        lambda url, q, s, e, step=15: _dispatch_by_query(q, table),
    )

    samples_ms, _ = rca_main._build_samples_from_prometheus(
        "http://prom:9090", "microservices-dev", 1000, 1000, latency_unit="ms"
    )
    m = samples_ms[0]["metrics"]
    assert m["payment-service_latency"] == pytest.approx(0.240)
    assert m["payment-service_latency-50"] == pytest.approx(0.085)
    assert m["payment-service_load"] == pytest.approx(12.5)
    assert m["payment-service_error"] == pytest.approx(1.0)

    with pytest.raises(ValueError, match="Unsupported latency_unit"):
        rca_main._build_samples_from_prometheus(
            "http://prom:9090", "microservices-dev", 1000, 1000, latency_unit="hours"
        )


def test_replicas_are_summed_for_cpu_mem_and_load_and_excluded_workloads_filtered(monkeypatch):
    table = {
        "cpu": _matrix(
            [
                ({"pod": "cart-service-697f59bb6d-x1a2b"}, [(1000, 12.5)]),
                ({"pod": "cart-service-697f59bb6d-y3c4d"}, [(1000, 17.5)]),
                ({"pod": "load-generator-7d78f85fb7-lg4rh"}, [(1000, 88.0)]),
                ({"pod": "rca-api-86b78546d4-jc2b5"}, [(1000, 15.0)]),
            ]
        ),
        "mem": _matrix(
            [
                ({"pod": "cart-service-697f59bb6d-x1a2b"}, [(1000, 60 * MIB)]),
                ({"pod": "cart-service-697f59bb6d-y3c4d"}, [(1000, 70 * MIB)]),
                ({"pod": "load-generator-7d78f85fb7-lg4rh"}, [(1000, 200 * MIB)]),
                ({"pod": "rca-api-86b78546d4-jc2b5"}, [(1000, 150 * MIB)]),
            ]
        ),
        "lat90": _matrix([({"k8s_deployment_name": "cart-service"}, [(1000, 0.035)])]),
        "lat50": _matrix([({"k8s_deployment_name": "cart-service"}, [(1000, 0.012)])]),
        # Two Beyla DaemonSet nodes reporting load for two replicas of cart-service -> summed
        "load": _matrix(
            [
                ({"k8s_deployment_name": "cart-service"}, [(1000, 14.25)]),
                ({"k8s_deployment_name": "cart-service"}, [(1000, 15.75)]),
                ({"k8s_deployment_name": "load-generator"}, [(1000, 99.0)]),
                ({"k8s_deployment_name": "rca-api"}, [(1000, 5.0)]),
            ]
        ),
        "http_rpc_err": _matrix([({"k8s_deployment_name": "cart-service"}, [(1000, 0.0)])]),
        "avail_err": _matrix([({"deployment": "cart-service"}, [(1000, 0.0)])]),
    }

    monkeypatch.setattr(
        rca_main,
        "_query_prometheus_range",
        lambda url, q, s, e, step=15: _dispatch_by_query(q, table),
    )

    samples, keys = rca_main._build_samples_from_prometheus(
        "http://prom:9090", "microservices-dev", 1000, 1000
    )

    assert all("load-generator" not in k and "rca-api" not in k for k in keys)
    m = samples[0]["metrics"]
    assert m["cart-service_cpu"] == pytest.approx(30.0)
    assert m["cart-service_mem"] == pytest.approx(130 * MIB)
    assert m["cart-service_load"] == pytest.approx(30.0)
    assert m["cart-service_latency"] == pytest.approx(0.035)
    assert m["cart-service_latency-50"] == pytest.approx(0.012)


def test_missing_samples_and_nan_carry_forward_previous_values(monkeypatch):
    # frontend has all 4 timestamps [1000, 1015, 1030, 1045] to define the time grid.
    # checkout-service is missing at 1015, emits "NaN" at 1030, and updates at 1045.
    table = {
        "cpu": _matrix(
            [
                ({"pod": "frontend-54f47bbc-2t6ff"}, [(1000, 3.0), (1015, 3.1), (1030, 3.2), (1045, 3.3)]),
                ({"pod": "checkout-service-56b84c566b-ftmlw"}, [(1000, 8.0), (1045, 12.0)]),
            ]
        ),
        "mem": _matrix(
            [
                ({"pod": "frontend-54f47bbc-2t6ff"}, [(1000, 20 * MIB), (1015, 20 * MIB), (1030, 20 * MIB), (1045, 20 * MIB)]),
                ({"pod": "checkout-service-56b84c566b-ftmlw"}, [(1000, 50 * MIB), (1045, 55 * MIB)]),
            ]
        ),
        "lat90": _matrix(
            [
                ({"k8s_deployment_name": "checkout-service"}, [(1000, 0.120), (1030, "NaN"), (1045, 0.350)]),
            ]
        ),
        "lat50": _matrix(
            [
                ({"k8s_deployment_name": "checkout-service"}, [(1000, 0.045), (1030, "NaN"), (1045, 0.110)]),
            ]
        ),
        "load": _matrix(
            [
                ({"k8s_deployment_name": "checkout-service"}, [(1000, 18.0), (1045, 22.0)]),
            ]
        ),
        "http_rpc_err": _matrix(
            [
                ({"k8s_deployment_name": "checkout-service"}, [(1000, 0.15), (1030, "NaN"), (1045, 0.0)]),
            ]
        ),
        "avail_err": _matrix(
            [
                ({"deployment": "checkout-service"}, [(1000, 0.0), (1015, 0.0), (1030, 0.0), (1045, 0.0)]),
            ]
        ),
    }

    monkeypatch.setattr(
        rca_main,
        "_query_prometheus_range",
        lambda url, q, s, e, step=15: _dispatch_by_query(q, table),
    )

    samples, _ = rca_main._build_samples_from_prometheus(
        "http://prom:9090", "microservices-dev", 1000, 1045, step=15
    )

    assert [s["time"] for s in samples] == [1000, 1015, 1030, 1045]
    for s in samples:
        for val in s["metrics"].values():
            assert math.isfinite(val)

    # At ts=1015 (missing) and ts=1030 (NaN), checkout-service retains its ts=1000 values
    for idx in (1, 2):
        m = samples[idx]["metrics"]
        assert m["checkout-service_cpu"] == pytest.approx(8.0)
        assert m["checkout-service_mem"] == pytest.approx(50 * MIB)
        assert m["checkout-service_latency"] == pytest.approx(0.120)
        assert m["checkout-service_latency-50"] == pytest.approx(0.045)
        assert m["checkout-service_load"] == pytest.approx(18.0)
        assert m["checkout-service_error"] == pytest.approx(0.15)

    # At ts=1045, updated observations replace carried-forward values
    m_last = samples[3]["metrics"]
    assert m_last["checkout-service_cpu"] == pytest.approx(12.0)
    assert m_last["checkout-service_latency"] == pytest.approx(0.350)
    assert m_last["checkout-service_error"] == pytest.approx(0.0)


def test_baseline_and_fault_windows_share_identical_metric_keys_and_order(monkeypatch):
    # Baseline has both frontend and payment-service healthy.
    baseline_table = {
        "cpu": _matrix(
            [
                ({"pod": "frontend-54f47bbc-2t6ff"}, [(1000, 4.0)]),
                ({"pod": "payment-service-58974c8775-t9lt4"}, [(1000, 1.5)]),
            ]
        ),
        "mem": _matrix(
            [
                ({"pod": "frontend-54f47bbc-2t6ff"}, [(1000, 20 * MIB)]),
                ({"pod": "payment-service-58974c8775-t9lt4"}, [(1000, 26 * MIB)]),
            ]
        ),
        "lat90": _matrix(
            [
                ({"k8s_deployment_name": "frontend"}, [(1000, 0.025)]),
                ({"k8s_deployment_name": "payment-service"}, [(1000, 0.010)]),
            ]
        ),
        "lat50": _matrix(
            [
                ({"k8s_deployment_name": "frontend"}, [(1000, 0.012)]),
                ({"k8s_deployment_name": "payment-service"}, [(1000, 0.005)]),
            ]
        ),
        "load": _matrix(
            [
                ({"k8s_deployment_name": "frontend"}, [(1000, 15.0)]),
                ({"k8s_deployment_name": "payment-service"}, [(1000, 4.0)]),
            ]
        ),
        "http_rpc_err": _matrix([]),
        "avail_err": _matrix(
            [
                ({"deployment": "frontend"}, [(1000, 0.0)]),
                ({"deployment": "payment-service"}, [(1000, 0.0)]),
            ]
        ),
    }

    # In fault window, payment-service is scaled to 0 (no pod in cAdvisor/Beyla, avail_err=1.0).
    fault_table = {
        "cpu": _matrix([({"pod": "frontend-54f47bbc-2t6ff"}, [(2000, 4.2)])]),
        "mem": _matrix([({"pod": "frontend-54f47bbc-2t6ff"}, [(2000, 20 * MIB)])]),
        "lat90": _matrix([({"k8s_deployment_name": "frontend"}, [(2000, 0.850)])]),
        "lat50": _matrix([({"k8s_deployment_name": "frontend"}, [(2000, 0.420)])]),
        "load": _matrix([({"k8s_deployment_name": "frontend"}, [(2000, 14.0)])]),
        "http_rpc_err": _matrix([({"k8s_deployment_name": "frontend"}, [(2000, 0.25)])]),
        "avail_err": _matrix(
            [
                ({"deployment": "frontend"}, [(2000, 0.0)]),
                ({"deployment": "payment-service"}, [(2000, 1.0)]),
            ]
        ),
    }

    active = {"table": baseline_table}
    monkeypatch.setattr(
        rca_main,
        "_query_prometheus_range",
        lambda url, q, s, e, step=15: _dispatch_by_query(q, active["table"]),
    )

    baseline_samples, metric_keys = rca_main._build_samples_from_prometheus(
        "http://prom:9090", "microservices-dev", 1000, 1000
    )
    active["table"] = fault_table
    fault_samples, fault_keys = rca_main._build_samples_from_prometheus(
        "http://prom:9090", "microservices-dev", 2000, 2000, metric_keys=metric_keys
    )

    assert fault_keys == metric_keys
    assert list(baseline_samples[0]["metrics"].keys()) == metric_keys
    assert list(fault_samples[0]["metrics"].keys()) == metric_keys
    assert fault_samples[0]["metrics"]["payment-service_error"] == pytest.approx(1.0)
    assert fault_samples[0]["metrics"]["frontend_error"] == pytest.approx(0.25)


@pytest.mark.parametrize("bad_ns", ["", "MICROSERVICES", "-leading", "trailing-", 'dev"}\n'])
def test_namespace_validation_rejects_invalid_names(bad_ns):
    with pytest.raises(ValueError, match="Invalid namespace"):
        rca_main._build_samples_from_prometheus("http://prom:9090", bad_ns, 1000, 1015)


def test_alertmanager_webhook_end_to_end_detects_pure_latency_fault_with_real_xgboost(monkeypatch):
    """Verify that with flat CPU & Memory, a Beyla HTTP/gRPC latency spike causes
    the unmodified XGBoost model to predict `fault` and deliver the Slack RCA card.
    """
    services = ["frontend", "cart-service", "checkout-service", "payment-service", "product-catalog-service"]
    starts_at_ts = 1_735_000_000

    def build_table_for_window(start: int, end: int, is_fault: bool) -> Dict[str, dict]:
        rng = random.Random(42 if not is_fault else 99)
        times = list(range(start, end + 1, 15))
        cpu_series, mem_series, lat90_series, lat50_series, load_series, err_series = [], [], [], [], [], []
        for svc in services:
            pod = f"{svc}-697f59bb6d-x1a2b"
            cpu_pts = [(t, 4.0 * (1 + rng.gauss(0, 0.05))) for t in times]
            mem_pts = [(t, 64 * MIB * (1 + rng.gauss(0, 0.02))) for t in times]
            base_p90 = 1.850 if (is_fault and svc in ("cart-service", "frontend")) else 0.020
            base_p50 = 0.950 if (is_fault and svc in ("cart-service", "frontend")) else 0.010
            lat90_pts = [(t, base_p90 * (1 + rng.gauss(0, 0.05))) for t in times]
            lat50_pts = [(t, base_p50 * (1 + rng.gauss(0, 0.05))) for t in times]
            load_pts = [(t, 25.0 * (1 + rng.gauss(0, 0.05))) for t in times]
            err_pts = [(t, 0.18 if (is_fault and svc == "frontend") else 0.0) for t in times]

            cpu_series.append(({"pod": pod}, cpu_pts))
            mem_series.append(({"pod": pod}, mem_pts))
            lat90_series.append(({"k8s_deployment_name": svc}, lat90_pts))
            lat50_series.append(({"k8s_deployment_name": svc}, lat50_pts))
            load_series.append(({"k8s_deployment_name": svc}, load_pts))
            err_series.append(({"k8s_deployment_name": svc}, err_pts))

        return {
            "cpu": _matrix(cpu_series),
            "mem": _matrix(mem_series),
            "lat90": _matrix(lat90_series),
            "lat50": _matrix(lat50_series),
            "load": _matrix(load_series),
            "http_rpc_err": _matrix(err_series),
            "avail_err": _matrix([]),
        }

    def fake_query(prom_url: str, promql: str, start: int, end: int, step: int = 15) -> dict:
        is_fault = end >= starts_at_ts - 60
        return _dispatch_by_query(promql, build_table_for_window(start, end, is_fault))

    slack_calls: List[Dict[str, Any]] = []

    monkeypatch.setattr(rca_main, "_DEDUP_CACHE", {})
    monkeypatch.setattr(rca_main, "_wait_for_starts_at", lambda *a, **kw: None)
    monkeypatch.setattr(rca_main, "_query_prometheus_range", fake_query)
    monkeypatch.setattr(rca_main, "SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T00/B00/MOCK")
    monkeypatch.setattr(rca_main, "_send_slack_notification", lambda **kwargs: slack_calls.append(kwargs))

    payload = {
        "receiver": "rca-webhook",
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "AIOpsServiceHighLatency",
                    "service": "cart-service",
                    "namespace": "microservices-dev",
                    "env": "dev",
                    "category": "application",
                    "severity": "warning",
                },
                "annotations": {"summary": "High p90 latency"},
                "startsAt": "2024-12-24T00:53:20Z",  # 1_735_001_600 -> use matching starts_at_ts below
                "fingerprint": "latfault001",
            }
        ],
    }
    # Align startsAt ISO string with starts_at_ts
    from datetime import datetime, timezone

    payload["alerts"][0]["startsAt"] = datetime.fromtimestamp(starts_at_ts, tz=timezone.utc).isoformat()

    with TestClient(rca_main.app) as client:
        resp = client.post("/alertmanager", json=payload)
        assert resp.status_code == 200
        assert resp.json() == {"status": "accepted", "firing_alerts": 1}

    assert len(slack_calls) == 1
    sent = slack_calls[0]
    assert sent["alert_name"] == "AIOpsServiceHighLatency"
    assert sent["service"] == "cart-service"
    assert sent["predicted_rca"] == "fault"
    assert sent["confidence"] > 0.5
    top_services = [c["service"] for c in sent["suspected_services"]]
    assert "cart-service" in top_services[:2] or "frontend" in top_services[:2]
    assert sent["suspected_services"][0]["primary_metric"] == "latency_ms"


def test_helm_values_and_prometheus_rules_manifests_are_valid():
    beyla_values = yaml.safe_load((REPO_ROOT / "monitoring/helm-values/beyla-values.yaml").read_text(encoding="utf-8"))
    assert beyla_values["serviceMonitor"]["enabled"] is True
    assert beyla_values["serviceMonitor"]["additionalLabels"]["release"] == "kube-prometheus-stack"
    assert beyla_values["config"]["data"]["attributes"]["kubernetes"]["enable"] is True
    instrument_rules = beyla_values["config"]["data"]["discovery"]["instrument"]
    exclude_rules = beyla_values["config"]["data"]["discovery"]["exclude_instrument"]
    assert instrument_rules == [{"k8s_namespace": "microservices-dev"}]
    assert exclude_rules == [{"k8s_deployment_name": "{load-generator,rca-api}"}]

    app_rules_doc = yaml.safe_load(
        (REPO_ROOT / "monitoring/prometheus-rules/dev/application-rules.yaml").read_text(encoding="utf-8")
    )
    rules_by_name = {
        r["alert"]: r for g in app_rules_doc["spec"]["groups"] for r in g.get("rules", [])
    }
    assert "AIOpsServiceHighLatency" in rules_by_name
    assert "AIOpsServiceHighErrorRate" in rules_by_name

    for name in ("AIOpsWorkloadCpuHigh", "AIOpsWorkloadMemoryHigh", "AIOpsServiceHighLatency", "AIOpsServiceHighErrorRate"):
        rule = rules_by_name[name]
        assert rule["labels"]["category"] == "application"
        assert rule["labels"]["env"] == "dev"
        assert "load-generator" in rule["expr"] and "rca-api" in rule["expr"]

    assert "http_server_request_duration_seconds_bucket" in rules_by_name["AIOpsServiceHighLatency"]["expr"]
    assert "rpc_server_call_duration_seconds_bucket" in rules_by_name["AIOpsServiceHighLatency"]["expr"]
    assert 'rpc_response_status_code!="OK"' in rules_by_name["AIOpsServiceHighErrorRate"]["expr"]

    infra_rules_doc = yaml.safe_load(
        (REPO_ROOT / "monitoring/prometheus-rules/dev/infra-rules.yaml").read_text(encoding="utf-8")
    )
    infra_by_name = {
        r["alert"]: r for g in infra_rules_doc["spec"]["groups"] for r in g.get("rules", [])
    }
    for name in ("AIOpsPodCpuSaturation", "AIOpsPodMemoryHigh"):
        assert "load-generator" in infra_by_name[name]["expr"]
        assert "rca-api" in infra_by_name[name]["expr"]


def test_grafana_dashboards_and_rca_servicemonitor_are_valid():
    import json

    kps_values = yaml.safe_load(
        (REPO_ROOT / "monitoring/helm-values/kube-prometheus-stack-values.yaml").read_text(encoding="utf-8")
    )
    smon_names = [m["name"] for m in kps_values["prometheus"]["additionalServiceMonitors"]]
    assert "rca-api" in smon_names

    ms_raw = (REPO_ROOT / "monitoring/grafana-dashboards/microservices-overview.json").read_text(encoding="utf-8")
    rca_raw = (REPO_ROOT / "monitoring/grafana-dashboards/rca-model-monitoring.json").read_text(encoding="utf-8")
    ms_dash = json.loads(ms_raw)
    rca_dash = json.loads(rca_raw)

    ms_exprs = "\n".join(t["expr"] for p in ms_dash["panels"] for t in p.get("targets", []))
    rca_exprs = "\n".join(t["expr"] for p in rca_dash["panels"] for t in p.get("targets", []))

    # Old legacy hardcoded namespace="microservices" must not remain
    assert 'namespace="microservices"' not in ms_exprs
    assert 'namespace="microservices"' not in rca_exprs

    # Both dashboards expose `$namespace` templating defaulting to `microservices-dev`
    for dash in (ms_dash, rca_dash):
        ns_vars = [v for v in dash["templating"]["list"] if v["name"] == "namespace"]
        assert len(ns_vars) == 1
        assert ns_vars[0]["current"]["value"] == "microservices-dev"
        panel_ids = [p["id"] for p in dash["panels"]]
        assert len(panel_ids) == len(set(panel_ids))

    # Microservices dashboard includes Beyla HTTP & gRPC RED panels
    assert "http_server_request_duration_seconds_bucket" in ms_exprs
    assert "rpc_server_call_duration_seconds_bucket" in ms_exprs
    assert 'rpc_response_status_code!="OK"' in ms_exprs

    # RCA dashboard includes Alertmanager webhook & fault probability panels
    assert "rca_fault_probability" in rca_exprs
    assert "rca_alertmanager_webhooks_total" in rca_exprs
    assert "rca_alertmanager_processing_errors_total" in rca_exprs


def test_alertmanager_webhook_falls_back_to_recent_baseline_on_fresh_prometheus(monkeypatch):
    """When Prometheus started <10m ago so [startsAt-30m, startsAt-10m] is empty,
    rca-api falls back to [startsAt-10m, fault_start-15s] instead of failing.
    """
    from datetime import datetime, timezone

    starts_at_ts = 1_735_000_000
    prom_boot_ts = starts_at_ts - 540  # Prometheus booted 9m ago (< 10m)

    def fake_query(prom_url: str, promql: str, start: int, end: int, step: int = 15) -> dict:
        if end < prom_boot_ts:
            return _matrix([])
        actual_start = max(start, prom_boot_ts)
        times = list(range(actual_start, end + 1, 15))
        pts = [(t, 5.0) for t in times]
        mem_pts = [(t, 64 * MIB) for t in times]
        table = {
            "cpu": _matrix([({"pod": "frontend-697f59bb6d-x1a2b"}, pts)]),
            "mem": _matrix([({"pod": "frontend-697f59bb6d-x1a2b"}, mem_pts)]),
            "lat90": _matrix([({"k8s_deployment_name": "frontend"}, [(t, 0.02) for t in times])]),
            "lat50": _matrix([({"k8s_deployment_name": "frontend"}, [(t, 0.01) for t in times])]),
            "load": _matrix([({"k8s_deployment_name": "frontend"}, [(t, 20.0) for t in times])]),
            "http_rpc_err": _matrix([({"k8s_deployment_name": "frontend"}, [(t, 0.0) for t in times])]),
            "avail_err": _matrix([]),
        }
        return _dispatch_by_query(promql, table)

    slack_calls: List[Dict[str, Any]] = []
    monkeypatch.setattr(rca_main, "_DEDUP_CACHE", {})
    monkeypatch.setattr(rca_main, "_wait_for_starts_at", lambda *a, **kw: None)
    monkeypatch.setattr(rca_main, "_query_prometheus_range", fake_query)
    monkeypatch.setattr(rca_main, "SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/T00/B00/MOCK")
    monkeypatch.setattr(rca_main, "_send_slack_notification", lambda **kwargs: slack_calls.append(kwargs))

    payload = {
        "receiver": "rca-webhook",
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "AIOpsHealthyBaseline",
                    "service": "frontend",
                    "namespace": "microservices-dev",
                    "env": "dev",
                },
                "startsAt": datetime.fromtimestamp(starts_at_ts, tz=timezone.utc).isoformat(),
                "fingerprint": "freshprom01",
            }
        ],
    }

    with TestClient(rca_main.app) as client:
        resp = client.post("/alertmanager", json=payload)
        assert resp.status_code == 200

    assert len(slack_calls) == 1
    assert slack_calls[0]["predicted_rca"] == "normal"


