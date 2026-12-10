# rca-api/

FastAPI service that receives a window of Online Boutique metrics and says
whether the cluster is in a fault state, and which services look responsible
(phase B2, owner: Phước Thọ — TV4).

It serves the XGBoost model handed over by ML (Đình Tân — TV3), trained on
RCAEval RE1-OB + RE2-OB, and reuses ML's inference code:

| From ML | Used for |
|---|---|
| `ml/models/xgboost_re1_re2/` | The exported model (`xgboost_rca_model.json`, `label_encoder.json`, `feature_names.json`) |
| `ml/src/predict_xgboost.py` | `XGBoostRCAPredictor`: loads the model, predicts from the 43 features |
| `ml/src/rcaeval_loader.py` | Raw metrics → baseline → 43 features, and ranking of anomalous services |

## Files

| File | Purpose |
|---|---|
| `main.py` | FastAPI app: the 3 endpoints below, loads the model once at startup |
| `inference.py` | Turns a request into a prediction with ML's code (same steps as `predict_from_parquet`) |
| `schemas.py` | Pydantic request/response models (the API contract) |
| `requirements.txt` | Runtime dependencies (installed in the Docker image) |
| `requirements-dev.txt` | Runtime + test dependencies (`pytest`, `httpx`) |
| `tests/test_api.py` | API tests, run against the real exported model |
| `Dockerfile` | Image definition; build it from the **repository root** |

Kubernetes manifests: `kubernetes/base/rca-api/` (not enabled in the
kustomization yet).

## Endpoints

| Method | Path | Returns |
|---|---|---|
| `GET` | `/health` | `{"status": "ok", "model_version": "xgboost_re1_re2"}` |
| `POST` | `/predict` | `normal` / `fault`, probabilities, top 3 suspected services |
| `GET` | `/metrics` | Prometheus metrics of the API itself |

### `POST /predict`

The model compares a recent window of metrics against a healthy baseline, so
the request is a list of samples, not a single snapshot:

```json
{
  "baseline_samples": [
    {"time": 1733900000, "metrics": {"cartservice_cpu": 5.0, "cartservice_mem": 104857600, "frontend_latency": 0.02}}
  ],
  "samples": [
    {"time": 1733900600, "metrics": {"cartservice_cpu": 90.0, "cartservice_mem": 104857600, "frontend_latency": 0.5}}
  ]
}
```

- `samples`: the recent window, evenly spaced, **at least 10** (the features use
  a 10-sample rolling window). The prediction is for the latest sample.
- `baseline_samples` (**required**): samples from a period known to be healthy,
  all earlier than `samples` (the first 120 are used; send at least 60), e.g.
  the 10 minutes before the alert fired.
- Why the baseline is required: the model's features are z-scores against a
  healthy baseline. The baseline shipped with the model
  (`default_baselines.json`) comes from the RCAEval cluster; with it, healthy
  windows — even ones at RCAEval's own average values — came back as `fault`
  in most tries. With a baseline from the same cluster, synthetic windows like
  the ones in the tests (30 random seeds) gave 30/30 healthy windows `normal`
  and 29/30 CPU spikes `fault`, always on the right service.
- Metric names are the RCAEval columns: `<service>_<metric>`.

| Metric | Unit |
|---|---|
| `cpu` | % of one core (100 = one core) |
| `mem` | bytes |
| `latency`, `latency-50` | seconds (p90-ish tail and median) |
| `load` | requests / second |
| `error` | error rate, as in RCAEval |

Services: `adservice`, `cartservice`, `checkoutservice`, `currencyservice`,
`emailservice`, `frontend`, `main`, `paymentservice`, `productcatalogservice`,
`recommendationservice`, `redis`, `shippingservice`. A metric that is never
sent counts as 0. A missing baseline, an unknown name, two samples with the
same time, or a baseline that is not before the window returns `422`.

Response:

```json
{
  "predicted_label": "fault",
  "confidence": 0.9855,
  "fault_probability": 0.9855,
  "suspected_services": [
    {"service": "cartservice", "anomaly_z": 80.132, "primary_metric": "cpu"},
    {"service": "recommendationservice", "anomaly_z": 2.561, "primary_metric": "latency_ms"},
    {"service": "paymentservice", "anomaly_z": 1.403, "primary_metric": "latency_ms"}
  ],
  "timestamp": 1733900619,
  "model_version": "xgboost_re1_re2"
}
```

`predicted_label` comes from the model (binary: `normal` / `fault`).
`suspected_services` is a z-score ranking against the baseline, computed by
ML's `rank_anomalous_services`, not by the model. (Response above: CPU of
`cartservice` at 90% for 20 s, from the tests.)

### `GET /metrics`

Used by `monitoring/grafana-dashboards/rca-model-monitoring.json`:
`rca_inference_requests_total`, `rca_inference_duration_seconds`,
`rca_model_errors_total`, `rca_predictions_total{root_cause="normal|fault"}`,
`rca_prediction_confidence`, `rca_fault_probability`.

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `MODEL_DIR` | `<repo>/ml/models/xgboost_re1_re2` (same path under `/app` in the image) | Folder with the exported model files |
| `ML_SRC_DIR` | `<repo>/ml/src` (`/app/ml/src` in the image) | Where `predict_xgboost.py` and `rcaeval_loader.py` are imported from |
| `MODEL_VERSION` | name of `MODEL_DIR` | Version string reported in `/health` and in each prediction |

If the model files are missing, the service refuses to start.

## Run locally

```bash
# from the repository root
pip install -r rca-api/requirements-dev.txt
cd rca-api
uvicorn main:app --port 8000        # http://localhost:8000/docs
python -m pytest -v
```

## Run with Docker

```bash
# from the repository root; the model is baked into the image
docker build -f rca-api/Dockerfile -t rca-api .
docker run -p 8000:8000 rca-api
```

## Deploy on Kubernetes

The manifests live in `kubernetes/base/rca-api/`, with the other services.
They are still commented out in `kubernetes/base/kustomization.yaml` and in the
overlays: enable them once CI builds and pushes the `rca-api` image to ECR.

## Open points

- Where the live input comes from: something has to query Prometheus and send
  the window in the format above. Latency, load and error per service are not
  exposed by Online Boutique out of the box.
- Confirm with ML the unit of `error` and the spacing of samples used in
  training (the rolling window counts samples, not seconds). In quick tries an
  error-rate spike alone (30-50%) was predicted `normal`; a 5x latency increase
  was borderline.
- `ml/src/rcaeval_loader.py` imports `huggingface_hub` at module level, so the
  image installs it although the API never downloads anything. A lazy import
  on the ML side would drop it.
