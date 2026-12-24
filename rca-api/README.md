# rca-api/

FastAPI service that receives a window of Online Boutique metrics and says
whether the cluster is in a fault state, and which services look responsible
(phase B2, owner: Phước Thọ — TV4).

It serves the binary XGBoost model handed over by ML (`normal` / `fault`),
trained on RCAEval Sock Shop + Train Ticket (RE1/RE2-SS, RE1/RE2-TT) and
evaluated on Online Boutique (10 runs: accuracy 0.938 ± 0.006, F1 0.936).
It reuses ML's inference code:

| From ML | Used for |
| --- | --- |
| `ml/models/xgboost/` | The exported model (`xgboost_rca_model.json`, `label_encoder.json`, `feature_names.json`, `manifest.json`) |
| `ml/src/predict_xgboost.py` | `XGBoostRCAPredictor`: loads the model, predicts from the 43 features |
| `ml/src/rcaeval_loader.py` | Raw metrics → baseline → 43 features, and ranking of anomalous services |

## Files

| File | Purpose |
| --- | --- |
| `main.py` | FastAPI app: the 3 endpoints below, loads the model once at startup |
| `inference.py` | Turns a request into a prediction with ML's code (same steps as `predict_from_parquet`) |
| `schemas.py` | Pydantic request/response models (the API contract) |
| `requirements.txt` | Runtime dependencies (installed in the Docker image) |
| `requirements-dev.txt` | Runtime + test dependencies (`pytest`, `httpx`) |
| `tests/test_api.py` | API contract & validation tests against the real exported model |
| `tests/test_alertmanager_flow.py` | Unit & integration tests for Prometheus (cAdvisor + Beyla HTTP/gRPC) extraction, unit conversion, replica summing, carry-forward, and `/alertmanager` → Slack flow |
| `Dockerfile` | Image definition; build it from the **repository root** |

Kubernetes manifests: `kubernetes/base/rca-api/` (enabled in
`kubernetes/base/kustomization.yaml` and `kubernetes/overlays/{dev,staging,prod}/kustomization.yaml`).

## Endpoints

| Method | Path | Returns |
| --- | --- | --- |
| `GET` | `/health` | `{"status": "ok", "model_version": "2026-12-15T10:36:50.713639+00:00"}` |
| `POST` | `/predict` | `normal` / `fault`, probabilities, top 3 suspected services |
| `POST` | `/alertmanager` | Alertmanager webhook: queries Prometheus (`cpu`, `mem`, Beyla `latency`/`latency-50`/`load`/`error`), predicts in background, and posts Block Kit RCA card to Slack |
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
  healthy baseline of the same cluster. The baseline shipped with the model
  (`default_baselines.json`) only covers the Sock Shop / Train Ticket services
  it was trained on, so it cannot describe our cluster.
- Metric names are the RCAEval columns: `<service>_<metric>`. Any service name
  works (`cartservice`, `cart-service`, …): the features are max / mean over
  services, plus the ingress service, which should be called `frontend`.

| Metric | Unit |
| --- | --- |
| `cpu` | % of one core (100 = one core) |
| `mem` | bytes |
| `latency`, `latency-50` | seconds (p90-ish tail and median) |
| `load` | requests / second |
| `error` | error rate, as in RCAEval |

Also accepted: `latency-90`, `workload`, `diskio`, `socket`. Send the same
metrics in every sample. A missing baseline, a name without a known metric
suffix, a request without metrics, two samples with the same time, or a
baseline that is not before the window returns `422`.

Response:

```json
{
  "predicted_label": "fault",
  "confidence": 0.9612,
  "fault_probability": 0.9612,
  "suspected_services": [
    {"service": "cartservice", "anomaly_z": 80.132, "primary_metric": "cpu"},
    {"service": "recommendationservice", "anomaly_z": 2.561, "primary_metric": "latency_ms"},
    {"service": "paymentservice", "anomaly_z": 1.403, "primary_metric": "latency_ms"}
  ],
  "timestamp": 1733900619,
  "model_version": "2026-12-15T10:36:50.713639+00:00"
}
```

`predicted_label` comes from the model (binary: `normal` / `fault`).
`suspected_services` is a z-score ranking against the baseline, computed by
ML's `rank_anomalous_services`, not by the model. (Response above: CPU of
`cartservice` at 90% for 20 s, from the tests.)

Behaviour on synthetic windows like the tests' (30 random seeds each, baseline
from the same cluster): healthy → 0/30 false alarms; CPU spike → 30/30 `fault`;
+500 MiB memory → 30/30; 5× latency → 29/30; error rate alone (20-30%) → only
3/30 `fault`, the model is weak on error-only faults.

### `GET /metrics`

Used by `monitoring/grafana-dashboards/rca-model-monitoring.json`:
`rca_inference_requests_total`, `rca_inference_duration_seconds`,
`rca_model_errors_total`, `rca_predictions_total{root_cause="normal|fault"}`,
`rca_prediction_confidence`, `rca_fault_probability`.

## Configuration

| Env var | Default | Meaning |
| --- | --- | --- |
| `MODEL_DIR` | `<repo>/ml/models/xgboost` (same path under `/app` in the image) | Folder with the exported model files |
| `ML_SRC_DIR` | `<repo>/ml/src` (`/app/ml/src` in the image) | Where `predict_xgboost.py` and `rcaeval_loader.py` are imported from |
| `MODEL_VERSION` | `created_at_utc` of `MODEL_DIR/manifest.json` | Version string reported in `/health` and in each prediction |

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

The image is about 780 MB (CPU-only `xgboost-cpu`), uses about 140 MiB of RAM,
and a `/predict` with 140 samples takes about 0.2 s.

## Deploy on Kubernetes

The manifests live in `kubernetes/base/rca-api/`, with the other services.
They are still commented out in `kubernetes/base/kustomization.yaml` and in the
overlays: enable them once CI builds and pushes the `rca-api` image to ECR.

## Open points

- Where the live input comes from: something has to query Prometheus and send
  the window in the format above. Latency, load and error per service are not
  exposed by Online Boutique out of the box.
- Confirm with ML the unit of `error` and the spacing of samples used in
  training (the rolling window counts samples, not seconds).
- `ml/src/rcaeval_loader.py` imports `huggingface_hub` at module level, so the
  image installs it although the API never downloads anything. A lazy import
  on the ML side would drop it.
