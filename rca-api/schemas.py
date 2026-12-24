"""
rca-api/schemas.py

Request and response contract of the RCA API, for the XGBoost model handed
over by ML (ml/models/xgboost/: binary normal / fault, trained on RCAEval
Sock Shop + Train Ticket, evaluated on Online Boutique).

The model does not look at a single snapshot: its 43 features compare a short
window of per-service metrics against a healthy baseline. So a request carries
a time window of raw metrics, named like the RCAEval columns the model was
trained on ("<service>_<metric>", e.g. "cartservice_cpu").
"""

from typing import Dict, List, Optional

from pydantic import BaseModel, Field

# Upper bound on the number of rows in one request, to keep requests small.
MAX_SAMPLES = 1000


class MetricSample(BaseModel):
    """All raw metrics of the cluster at one point in time."""

    time: int = Field(..., ge=0, description="Unix timestamp, in seconds")
    metrics: Dict[str, float] = Field(
        ...,
        description=(
            "Raw metrics keyed '<service>_<metric>', e.g. 'cartservice_cpu'. Metrics: "
            "cpu (% of one core), mem (bytes), latency and latency-50 (seconds), "
            "load (requests/s), error. Any service name works; the ingress service should "
            "be called 'frontend'. Send the same metrics in every sample."
        ),
    )


class PredictRequest(BaseModel):
    samples: List[MetricSample] = Field(
        ...,
        min_length=1,
        max_length=MAX_SAMPLES,
        description=(
            "Recent window, evenly spaced. The prediction is made for the latest sample. "
            "Send at least 10 samples: the features use a 10-sample rolling window."
        ),
    )
    baseline_samples: List[MetricSample] = Field(
        ...,
        min_length=1,
        max_length=MAX_SAMPLES,
        description=(
            "Window from a period known to be healthy, all earlier than the first sample "
            "(the first 120 are used; send at least 60). Required: the baseline shipped with "
            "the model comes from the RCAEval cluster and flags healthy windows of other "
            "clusters as faults."
        ),
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "baseline_samples": [
                    {"time": 1733900000, "metrics": {"cartservice_cpu": 5.1, "frontend_latency": 0.021}},
                ],
                "samples": [
                    {"time": 1733900600, "metrics": {"cartservice_cpu": 90.0, "frontend_latency": 0.020}},
                ],
            }
        }
    }


class SuspectedService(BaseModel):
    service: str = Field(..., description="Online Boutique service name")
    anomaly_z: float = Field(..., description="Largest z-score of the service against its baseline")
    primary_metric: str = Field(..., description="Metric with that z-score: cpu, mem_mib, latency_ms or error_rate")


class PredictResponse(BaseModel):
    predicted_label: str = Field(..., description="'normal' or 'fault'")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Probability of the predicted label")
    fault_probability: float = Field(..., ge=0.0, le=1.0, description="Probability that the cluster is in a fault state")
    suspected_services: List[SuspectedService] = Field(
        ..., description="Top 3 services that deviate most from their baseline (z-score ranking, not the model)"
    )
    timestamp: int = Field(..., description="Time of the sample the prediction is for (the latest one)")
    model_version: str = Field(..., description="Version of the loaded model")

    model_config = {
        "json_schema_extra": {
            "example": {
                "predicted_label": "fault",
                "confidence": 0.9612,
                "fault_probability": 0.9612,
                "suspected_services": [
                    {"service": "cartservice", "anomaly_z": 80.132, "primary_metric": "cpu"},
                    {"service": "recommendationservice", "anomaly_z": 2.561, "primary_metric": "latency_ms"},
                    {"service": "paymentservice", "anomaly_z": 1.403, "primary_metric": "latency_ms"},
                ],
                "timestamp": 1733900619,
                "model_version": "2026-12-15T10:36:50.713639+00:00",
            }
        }
    }


class HealthCheckResponse(BaseModel):
    status: str = Field(default="ok", description="Service health state")
    model_version: str = Field(..., description="Version of the loaded model")


# ── Alertmanager webhook models ──────────────────────────────────────────────

class AlertmanagerAlertLabels(BaseModel):
    """Labels attached to an Alertmanager alert."""
    alertname: Optional[str] = Field(None, description="Alert name")
    service: Optional[str] = Field(None, description="Affected service name")
    namespace: Optional[str] = Field(None, description="Kubernetes namespace")
    env: Optional[str] = Field(None, description="Environment (dev/staging/prod)")
    severity: Optional[str] = Field(None, description="Alert severity")
    category: Optional[str] = Field(None, description="Alert category (application/infrastructure)")
    incident_type: Optional[str] = Field(None, description="Type of incident")
    instance: Optional[str] = Field(None, description="Instance label")
    job: Optional[str] = Field(None, description="Scrape job name")
    pod: Optional[str] = Field(None, description="Pod name")
    container: Optional[str] = Field(None, description="Container name")


class AlertmanagerAlert(BaseModel):
    """A single alert in an Alertmanager webhook payload."""
    status: str = Field(..., description="Alert status: firing or resolved")
    labels: AlertmanagerAlertLabels = Field(default_factory=AlertmanagerAlertLabels)
    annotations: Dict[str, str] = Field(default_factory=dict)
    startsAt: str = Field(..., description="Alert start time (RFC3339/ISO8601)")
    endsAt: Optional[str] = Field(None, description="Alert end time")
    fingerprint: str = Field(..., description="Alert fingerprint for deduplication")
    generatorURL: Optional[str] = Field(None, description="Prometheus generator URL")


class AlertmanagerPayload(BaseModel):
    """Full Alertmanager webhook payload."""
    receiver: str = Field(..., description="Alertmanager receiver name")
    status: str = Field(..., description="Overall status: firing or resolved")
    alerts: List[AlertmanagerAlert] = Field(..., description="List of alerts")
    groupLabels: Dict[str, str] = Field(default_factory=dict)
    commonLabels: Dict[str, str] = Field(default_factory=dict)
    commonAnnotations: Dict[str, str] = Field(default_factory=dict)
    externalURL: Optional[str] = Field(None, description="Alertmanager external URL")
    version: Optional[str] = Field(None, description="Alertmanager version")
    groupKey: Optional[str] = Field(None, description="Group key")
