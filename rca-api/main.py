"""
rca-api/main.py
Endpoints:
    GET  /health   -> is the service up, and which model version is loaded
    POST /predict  -> window of per-service metrics in, fault / normal + suspected services out
    GET  /metrics  -> Prometheus metrics about the API itself

Run locally (from the rca-api/ directory, with the model in ml/models/xgboost/):
    uvicorn main:app --port 8000
"""

import json
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

from schemas import HealthCheckResponse, PredictRequest, PredictResponse

# Where the inference code and the exported model live. The defaults work when
# running from a clone of the repo; the Docker image overrides them with env vars.
REPO_ROOT = Path(__file__).resolve().parent.parent
ML_SRC_DIR = os.getenv("ML_SRC_DIR", str(REPO_ROOT / "ml" / "src"))
MODEL_DIR = os.getenv("MODEL_DIR", str(REPO_ROOT / "ml" / "models" / "xgboost"))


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


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
