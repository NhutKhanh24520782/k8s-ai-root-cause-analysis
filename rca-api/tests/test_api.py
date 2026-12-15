"""
rca-api/tests/test_api.py

API tests: they check that each endpoint answers in the agreed shape, plus two
sanity checks that the model separates a healthy window from an obvious CPU
fault (with a baseline from the same cluster).

They run against the exported model in ml/models/xgboost/ (committed by ML,
no training needed). Override with MODEL_DIR / ML_SRC_DIR if needed.

Run from the repository root:
    pytest rca-api/tests/test_api.py
"""

import random
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Make rca-api/main.py importable when pytest is started from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from main import app  # noqa: E402
from rcaeval_loader import ONLINE_BOUTIQUE_SERVICES  # noqa: E402  (on sys.path once main is imported)

MIB = 1024 * 1024
START = 1_733_900_000  # any Unix time; samples are 1 second apart
NOISE = 0.08  # real telemetry is never flat: +-8% random noise on every value


def healthy_metrics(service: str) -> dict:
    return {
        f"{service}_cpu": 5.0,  # % of one core
        f"{service}_mem": 100 * MIB,  # bytes
        f"{service}_latency": 0.020,  # seconds
        f"{service}_latency-50": 0.010,
        f"{service}_load": 30.0,  # requests / second
        f"{service}_error": 0.0,
    }


def window(start: int, count: int, seed: int, overrides: dict = None, services=ONLINE_BOUTIQUE_SERVICES) -> list:
    """count noisy samples of the whole cluster, 1 second apart, healthy except overrides."""
    rng = random.Random(seed)  # fixed seed: the same data on every run
    metrics = {}
    for service in services:
        metrics.update(healthy_metrics(service))
    metrics.update(overrides or {})
    return [
        {"time": start + i, "metrics": {name: value * (1 + rng.gauss(0, NOISE)) for name, value in metrics.items()}}
        for i in range(count)
    ]


BASELINE = window(START, 120, seed=1)
HEALTHY = window(START + 600, 20, seed=2)
CPU_FAULT = window(START + 600, 20, seed=3, overrides={"cartservice_cpu": 90.0})


@pytest.fixture(scope="module")
def client():
    # Entering the context runs the app startup, which loads the model.
    with TestClient(app) as test_client:
        yield test_client


def metric_value(client, name: str) -> float:
    """Read one un-labelled metric from the /metrics text output."""
    for line in client.get("/metrics").text.splitlines():
        if line.startswith(name + " "):
            return float(line.split()[1])
    raise AssertionError(f"metric {name} not found in /metrics")


def test_health_reports_ok_and_model_version(client):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["model_version"]


def test_predict_returns_the_agreed_shape(client):
    response = client.post("/predict", json={"samples": HEALTHY, "baseline_samples": BASELINE})

    assert response.status_code == 200
    body = response.json()
    assert body["predicted_label"] in {"normal", "fault"}
    assert 0.0 <= body["confidence"] <= 1.0
    assert 0.0 <= body["fault_probability"] <= 1.0
    assert len(body["suspected_services"]) == 3
    assert body["timestamp"] == HEALTHY[-1]["time"]
    assert body["model_version"]


def test_healthy_window_is_normal(client):
    body = client.post("/predict", json={"samples": HEALTHY, "baseline_samples": BASELINE}).json()

    assert body["predicted_label"] == "normal"


def test_cpu_spike_is_a_fault_on_the_right_service(client):
    body = client.post("/predict", json={"samples": CPU_FAULT, "baseline_samples": BASELINE}).json()

    assert body["predicted_label"] == "fault"
    assert body["suspected_services"][0]["service"] == "cartservice"
    assert body["suspected_services"][0]["primary_metric"] == "cpu"


@pytest.mark.parametrize(
    "payload",
    [
        {"baseline_samples": BASELINE},
        {"samples": [], "baseline_samples": BASELINE},
        {"samples": HEALTHY},
        {"samples": [{"time": START + 600, "metrics": {"cartservice_cpu": "high"}}], "baseline_samples": BASELINE},
    ],
    ids=["no-samples", "empty-samples", "no-baseline", "not-a-number"],
)
def test_predict_rejects_malformed_requests(client, payload):
    assert client.post("/predict", json=payload).status_code == 422


def test_predict_rejects_unknown_metric_names(client):
    sample = {"time": START + 600, "metrics": {"cartservice_cpu_usage": 8.0}}
    response = client.post("/predict", json={"samples": [sample], "baseline_samples": BASELINE})

    assert response.status_code == 422
    assert "cartservice_cpu_usage" in response.json()["detail"]


def test_predict_rejects_samples_without_metrics(client):
    empty = [{"time": START + i, "metrics": {}} for i in range(2)]
    response = client.post("/predict", json={"samples": empty[1:], "baseline_samples": empty[:1]})

    assert response.status_code == 422


def test_service_names_of_our_cluster_work(client):
    # The model does not depend on service names: Kubernetes-style names work too.
    services = ["frontend", "cart-service", "checkout-service", "payment-service", "redis-cart"]
    baseline = window(START, 120, seed=1, services=services)
    fault = window(START + 600, 20, seed=3, overrides={"cart-service_cpu": 90.0}, services=services)

    body = client.post("/predict", json={"samples": fault, "baseline_samples": baseline}).json()

    assert body["predicted_label"] == "fault"
    assert body["suspected_services"][0]["service"] == "cart-service"


def test_predict_rejects_duplicate_times(client):
    response = client.post("/predict", json={"samples": HEALTHY + HEALTHY[-1:], "baseline_samples": BASELINE})

    assert response.status_code == 422


def test_predict_rejects_baseline_after_the_window(client):
    response = client.post("/predict", json={"samples": BASELINE, "baseline_samples": HEALTHY})

    assert response.status_code == 422


def test_metrics_count_each_prediction(client):
    before = metric_value(client, "rca_inference_requests_total")

    client.post("/predict", json={"samples": HEALTHY, "baseline_samples": BASELINE})

    assert metric_value(client, "rca_inference_requests_total") == before + 1
