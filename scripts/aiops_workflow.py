"""
AIops Root Cause Analysis Complete Workflow.

End-to-end pipeline:
1. Detect anomaly via Prometheus (optional - can be triggered by Alertmanager)
2. Inject fault into EKS cluster for testing/verification
3. Collect metrics from Prometheus
4. Call RCA API for prediction
5. Send comprehensive Slack notification
6. Optionally trigger auto-remediation

Usage:
    python scripts/aiops_workflow.py \
        --slack-webhook-url <URL> \
        --service recommendation-service \
        --namespace microservices-dev \
        --duration 120 \
        --step 15 \
        --mode full
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from dataclasses import dataclass, asdict
from typing import Optional, List, Dict, Any


@dataclass
class RCARequest:
    """Data class for RCA API request."""
    baseline_samples: List[Dict[str, Any]]
    samples: List[Dict[str, Any]]


@dataclass
class PredictionResult:
    """Data class for RCA prediction result."""
    predicted_label: str
    confidence: float
    fault_probability: float
    suspected_services: List[Dict[str, Any]]
    timestamp: int
    model_version: str


@dataclass
class SlackAlert:
    """Data class for Slack alert structure."""
    alert_name: str
    service: str
    predicted_rca: str
    confidence: float
    fault_probability: float
    suspected_services: List[Dict[str, Any]]
    timestamp: int
    evidence: Dict[str, Any]


class PrometheusQuery:
    """Helper class for Prometheus queries."""

    @staticmethod
    def build_cpu_query(namespace: str) -> str:
        return (
            f'sum by (pod) (rate(container_cpu_usage_seconds_total'
            f'{{namespace="{namespace}",container!="",container!="POD"}}[1m])) * 100'
        )

    @staticmethod
    def build_mem_query(namespace: str) -> str:
        return (
            f'sum by (pod) (container_memory_working_set_bytes'
            f'{{namespace="{namespace}",container!="",container!="POD"}})'
        )

    @staticmethod
    def query_range(prom_url: str, promql: str, start: int, end: int, step: int) -> dict:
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


class RCAClient:
    """RCA API client for prediction requests."""

    def __init__(self, rca_url: str = "http://localhost:8000"):
        self.rca_url = rca_url.rstrip("/")

    def predict(self, baseline_samples: List[Dict], samples: List[Dict]) -> PredictionResult:
        """Call RCA API /predict endpoint."""
        import json as _json
        data = _json.dumps({
            "baseline_samples": baseline_samples,
            "samples": samples,
        }).encode("utf-8")

        url = f"{self.rca_url}/predict"
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                return PredictionResult(
                    predicted_label=result["predicted_label"],
                    confidence=result["confidence"],
                    fault_probability=result["fault_probability"],
                    suspected_services=result["suspected_services"],
                    timestamp=result["timestamp"],
                    model_version=result.get("model_version", "unknown"),
                )
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8")
            raise RuntimeError(f"RCA API error {e.code}: {body}")
        except Exception as e:
            raise RuntimeError(f"RCA API connection error: {e}")


class SlackNotifier:
    """Slack notification handler."""

    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    def send(self, alert: SlackAlert) -> bool:
        """Send Slack notification with structured alert."""
        percentage = round(alert.confidence * 100, 1)

        # Determine emoji and color based on confidence
        if alert.confidence > 0.9:
            emoji = "🔴"
            severity = "critical"
        elif alert.confidence > 0.7:
            emoji = "🟡"
            severity = "warning"
        else:
            emoji = "🟢"
            severity = "good"

        # Build candidate text
        candidate_text = "\n".join([
            f"• *{c.get('fault_type', 'unknown')}*: {round(c.get('probability', 0) * 100, 1)}%"
            for c in alert.suspected_services[:3]
        ])

        # Build metric summary
        metric_lines = []
        for metric, value in alert.evidence.get("key_metrics", {}).items():
            metric_lines.append(f"*{metric}*: {value:.2f}")

        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"{emoji} *AIOps Incident Alert*",
                    "emoji": True
                }
            },
            {
                "type": "section",
                "fields": [
                    {
                        "type": "mrkdwn",
                        "text": f"*📦 Dịch vụ:* `{alert.service}`"
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*🔍 Loại sự cố:* `{alert.predicted_rca}`"
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*📊 Độ tin cậy:* `{percentage}%`"
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*⏱ Thời gian:* `{time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}`"
                    }
                ]
            },
            {
                "type": "divider"
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Dịch vụ có dấu hiệu vấn đề:* `{alert.suspected_services[0].get('service', alert.service) if alert.suspected_services else alert.service}`"
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Dấu hiệu quan trọng:*\n" + "\n".join(metric_lines)
                }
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
                        "text": {
                            "type": "plain_text",
                            "text": "📊 Xem RCA Prediction"
                        },
                        "url": f"{alert.evidence.get('rca_url', 'http://localhost:8000')}/predict",
                        "style": "primary"
                    },
                    {
                        "type": "button",
                        "text": {
                            "type": "plain_text",
                            "text": "🔍 Mở Prometheus"
                        },
                        "url": f"{alert.evidence.get('prom_url', 'http://localhost:9090')}",
                        "style": "secondary"
                    }
                ]
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "plain_text",
                        "text": f"Project: AIOps K8s Root Cause Analysis",
                        "emoji": True
                    }
                ]
            }
        ]

        payload = json.dumps({
            "blocks": blocks,
            "channel": alert.evidence.get("slack_channel", ""),
            "username": "AIOps-Bot",
            "icon_emoji": "🤖"
        }).encode("utf-8")

        req = urllib.request.Request(
            self.webhook_url,
            data=payload,
            method="POST",
        )
        req.add_header("Content-Type", "application/json")

        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                print(f"[OK] Slack notification sent (Status: {resp.status})")
                return True
        except Exception as exc:
            print(f"[ERR] Failed to send Slack message: {exc}", file=sys.stderr)
            return False


class FaultInjector:
    """EKS Fault injection handler."""

    def __init__(self, namespace: str, service: str):
        self.namespace = namespace
        self.service = service
        self.inject_script = Path(__file__).parent / "fault_injection" / "eks_inject_fault.py"

    def inject_cpu_stress(self, duration: int) -> bool:
        """Inject CPU stress fault into EKS cluster."""
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    str(self.inject_script),
                    "--namespace", self.namespace,
                    "--service", self.service,
                    "--fault", "cpu_stress",
                    "--duration", str(duration),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode == 0:
                print(f"[OK] CPU stress injected for {duration}s")
                return True
            else:
                print(f"[WARN] Fault injection output: {result.stdout}")
                return False
        except subprocess.TimeoutExpired:
            print("[ERR] Fault injection timed out")
            return False
        except Exception as e:
            print(f"[ERR] Fault injection failed: {e}", file=sys.stderr)
            return False

    def restore_deployment(self) -> bool:
        """Restore EKS deployment to healthy state."""
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    str(self.inject_script),
                    "--namespace", self.namespace,
                    "--service", self.service,
                    "--restore",
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode == 0:
                print("[OK] Deployment restored successfully")
                return True
            else:
                print(f"[WARN] Restoration output: {result.stdout}")
                return False
        except Exception as e:
            print(f"[ERR] Restoration failed: {e}", file=sys.stderr)
            return False


class MetricsCollector:
    """Prometheus metrics collector for RCA."""

    def __init__(self, prom_url: str = "http://localhost:9090", namespace: str = "microservices-dev", step: int = 15):
        self.prom_url = prom_url
        self.namespace = namespace
        self.step = step
        self.cpu_query = PrometheusQuery.build_cpu_query(namespace)
        self.mem_query = PrometheusQuery.build_mem_query(namespace)

    def collect_window(self, start: int, end: int) -> tuple:
        """Collect metrics window from Prometheus."""
        cpu_data = PrometheusQuery.query_range(
            self.prom_url, self.cpu_query, start, end, self.step
        )
        mem_data = PrometheusQuery.query_range(
            self.prom_url, self.mem_query, start, end, self.step
        )
        return cpu_data, mem_data

    def build_rca_samples(self, cpu_data: dict, mem_data: dict, metric_keys: list = None) -> tuple:
        """Build RCA API metric samples from Prometheus data."""
        from scripts.aiops_workflow import build_samples
        return build_samples(
            prom_url=self.prom_url,
            namespace=self.namespace,
            start=0,  # Will be overridden
            end=0,
            step=self.step,
            metric_keys=metric_keys,
            cpu_data=cpu_data,
            mem_data=mem_data,
        )


def build_samples(prom_url: str, namespace: str, start: int, end: int, step: int,
                  metric_keys: list = None, cpu_data: dict = None, mem_data: dict = None) -> tuple:
    """
    Build RCA API MetricSample list from Prometheus cAdvisor CPU & Memory metrics.
    
    This is a consolidated version of the build_samples logic from verify_rca_on_eks.py
    """
    if cpu_data is None or mem_data is None:
        # Query Prometheus if not provided
        cpu_q = (
            f'sum by (pod) (rate(container_cpu_usage_seconds_total'
            f'{{namespace="{namespace}",container!="",container!="POD"}}[1m])) * 100'
        )
        mem_q = (
            f'sum by (pod) (container_memory_working_set_bytes'
            f'{{namespace="{namespace}",container!="",container!="POD"}})'
        )
        cpu_data = PrometheusQuery.query_range(prom_url, cpu_q, start, end, step)
        mem_data = PrometheusQuery.query_range(prom_url, mem_q, start, end, step)

    timestamps = sorted({ts for svc in cpu_data.values() for ts in cpu_data[svc].keys()})
    if not timestamps:
        raise RuntimeError(f"No Prometheus samples found in namespace '{namespace}' for {start}..{end}.")

    if metric_keys is None:
        services = sorted(set(cpu_data.keys()) | set(mem_data.keys()))
        metric_keys = [f"{svc}_cpu" for svc in services] + [f"{svc}_mem" for svc in services]

    samples = []
    for ts in timestamps:
        metrics: dict = {}
        for key in metric_keys:
            if key.endswith("_cpu"):
                svc = key[:-4]
                metrics[key] = cpu_data.get(svc, {}).get(ts, 0.0)
            elif key.endswith("_mem"):
                svc = key[:-4]
                metrics[key] = mem_data.get(svc, {}).get(ts, 0.0)
        samples.append({"time": ts, "metrics": metrics})

    return samples, metric_keys


class AIopsWorkflow:
    """Main AIops workflow orchestrator."""

    def __init__(self, config: dict):
        self.config = config
        self.prometheus_step = config.get("step", 15)
        self.fault_duration = config.get("duration", 120)
        self.service = config.get("service", "recommendation-service")
        self.namespace = config.get("namespace", "microservices-dev")
        self.slack_webhook = config.get("slack_webhook", "")
        self.rca_url = config.get("rca_url", "http://localhost:8000")
        self.prom_url = config.get("prom_url", "http://localhost:9090")

        # Initialize components
        self.collector = MetricsCollector(
            prom_url=self.prom_url,
            namespace=self.namespace,
            step=self.prometheus_step,
        )
        self.injector = FaultInjector(namespace=self.namespace, service=self.service)
        self.rca_client = RCAClient(rca_url=self.rca_url)
        self.slack_notifier = SlackNotifier(webhook_url=self.slack_webhook)

    def run_full_pipeline(self) -> dict:
        """Run the complete AIops pipeline."""
        print("=" * 70)
        print("🚀 AIops Root Cause Analysis Complete Workflow")
        print("=" * 70)
        print()

        result = {
            "status": "starting",
            "steps": [],
            "prediction": None,
            "slack_sent": False,
        }

        try:
            # Step 1: Collect baseline metrics (healthy window)
            print("[1/6] Bước 1: Thu thập metrics baseline (khung healthy window)...")
            now = int(time.time())
            baseline_start = now - 1800  # 30 minutes ago
            baseline_end = now - 600      # 10 minutes ago

            cpu_data, mem_data = self.collector.collect_window(baseline_start, baseline_end)
            baseline_samples, metric_keys = build_samples(
                self.prom_url, self.namespace, baseline_start, baseline_end,
                self.prometheus_step, cpu_data=cpu_data, mem_data=mem_data
            )
            print(f"   ✅ Thu thập {len(baseline_samples)} samples baseline")
            result["steps"].append({
                "step": 1,
                "name": "Collect baseline metrics",
                "status": "success",
                "sample_count": len(baseline_samples)
            })

            # Step 2: Inject fault into EKS
            print(f"[2/6] Bước 2: Inject fault ({self.fault_duration}s) vào EKS...")
            inject_success = self.injector.inject_cpu_stress(self.fault_duration)
            result["steps"].append({
                "step": 2,
                "name": "Inject fault into EKS",
                "status": "success" if inject_success else "failed",
            })
            if not inject_success:
                print("[WARN] Tiếp tục dù inject fault thất bại")

            # Wait for metrics to propagate
            print("[3/6] Bước 3: Chờ Prometheus scrape metrics mới...")
            time.sleep(20)

            # Step 3: Collect fault window metrics
            print("[4/6] Bước 4: Thu thập metrics khung fault window...")
            fault_end = int(time.time())
            fault_start = fault_end - self.fault_duration - 60

            cpu_data_fault, mem_data_fault = self.collector.collect_window(fault_start, fault_end)
            fault_samples, _ = build_samples(
                self.prom_url, self.namespace, fault_start, fault_end,
                self.prometheus_step, cpu_data=cpu_data_fault, mem_data=mem_data_fault,
                metric_keys=metric_keys
            )
            print(f"   ✅ Thu thập {len(fault_samples)} samples fault window")
            result["steps"].append({
                "step": 4,
                "name": "Collect fault window metrics",
                "status": "success",
                "sample_count": len(fault_samples)
            })

            # Step 4: Call RCA API for prediction
            print("[5/6] Bước 5: Gọi RCA API /predict...")
            try:
                prediction = self.rca_client.predict(baseline_samples, fault_samples)
                result["prediction"] = asdict(prediction)
                print(f"   ✅ Dự đoán: {prediction.predicted_label} (confidence: {prediction.confidence:.4f})")
                result["steps"].append({
                    "step": 5,
                    "name": "RCA API prediction",
                    "status": "success",
                })
            except Exception as e:
                print(f"[ERR] RCA API prediction failed: {e}")
                result["steps"].append({
                    "step": 5,
                    "name": "RCA API prediction",
                    "status": "failed",
                    "error": str(e),
                })
                # Continue with Slack notification even if prediction failed
                prediction = None

            # Step 5: Send Slack notification
            print("[6/6] Bước 6: Gửi thông báo Slack...")
            if prediction:
                # Build evidence from metric keys
                evidence = {
                    "key_metrics": {key: cpu_data.get(key.replace("_cpu", ""), {}).get(
                        next((ts for ts in timestamps if cpu_data.get(key.replace("_cpu", {}).get(ts))), 0)
                    ) for key in metric_keys[:6]},
                    "rca_url": self.rca_url,
                    "prom_url": self.prom_url,
                }

                alert = SlackAlert(
                    alert_name=f"cpu_stress_{self.service.replace('-', '_')}",
                    service=self.service,
                    predicted_rca=prediction["predicted_label"],
                    confidence=prediction["confidence"],
                    fault_probability=prediction["fault_probability"],
                    suspected_services=prediction["suspected_services"],
                    timestamp=prediction["timestamp"],
                    evidence=evidence,
                }

                self.slack_notifier.send(alert)
                result["slack_sent"] = True
                result["steps"].append({
                    "step": 6,
                    "name": "Send Slack notification",
                    "status": "success",
                })
            else:
                # Send minimal alert
                minimal_alert = SlackAlert(
                    alert_name="aiops_workflow_error",
                    service=self.service,
                    predicted_rca="unknown",
                    confidence=0.0,
                    fault_probability=0.0,
                    suspected_services=[],
                    timestamp=int(time.time()),
                    evidence={"rca_url": self.rca_url, "prom_url": self.prom_url},
                )
                self.slack_notifier.send(minimal_alert)
                result["steps"].append({
                    "step": 6,
                    "name": "Send Slack notification (minimal)",
                    "status": "success",
                })

            # Step 6: Restore deployment
            print("[7/6] Bước 7: Phục hồi deployment...")
            restore_success = self.injector.restore_deployment()
            result["steps"].append({
                "step": 7,
                "name": "Restore deployment",
                "status": "success" if restore_success else "failed",
            })

            result["status"] = "completed"
            print()
            print("=" * 70)
            print("✅ Workflow completed successfully!")
            print("=" * 70)
            print()

        except Exception as e:
            result["status"] = "error"
            print(f"[ERR] Workflow error: {e}", file=sys.stderr)
            result["steps"].append({
                "step": "error",
                "name": "Workflow execution",
                "status": "error",
                "error": str(e),
            })

        return result


def parse_args() -> dict:
    """Parse command line arguments for the AIops workflow."""
    import argparse

    parser = argparse.ArgumentParser(
        description="AIops Root Cause Analysis Complete Workflow"
    )
    parser.add_argument(
        "--slack-webhook-url", required=True,
        help="Slack Incoming Webhook URL"
    )
    parser.add_argument(
        "--service", default="recommendation-service",
        help="Kubernetes service/deployment name to target"
    )
    parser.add_argument(
        "--namespace", default="microservices-dev",
        help="Target Kubernetes namespace (default: microservices-dev)"
    )
    parser.add_argument(
        "--duration", type=int, default=120,
        help="Fault injection duration in seconds"
    )
    parser.add_argument(
        "--step", type=int, default=15,
        help="Prometheus query step in seconds"
    )
    parser.add_argument(
        "--rca-url", default="http://localhost:8000",
        help="Base URL of rca-api"
    )
    parser.add_argument(
        "--prom-url", default="http://localhost:9090",
        help="Base URL of Prometheus"
    )
    parser.add_argument(
        "--mode", choices=["full", "predict-only", "inject-only"], default="full",
        help="Execution mode"
    )

    args = parser.parse_args()

    return {
        "slack_webhook": args.slack_webhook_url,
        "service": args.service,
        "namespace": args.namespace,
        "duration": args.duration,
        "step": args.step,
        "rca_url": args.rca_url,
        "prom_url": args.prom_url,
        "mode": args.mode,
    }


def main():
    """Main entry point for the AIops workflow."""
    config = parse_args()

    # Validate required parameters
    if not config["slack_webhook"]:
        print("[ERR] Slack webhook URL is required", file=sys.stderr)
        sys.exit(1)

    # Execute based on mode
    workflow = AIopsWorkflow(config)

    if config["mode"] == "full":
        result = workflow.run_full_pipeline()
    elif config["mode"] == "predict-only":
        # Skip fault injection, just do prediction
        print("⚡ Mode: predict-only (skipping fault injection)")
        now = int(time.time())
        baseline_start = now - 1800
        baseline_end = now - 600

        cpu_data, mem_data = workflow.collector.collect_window(baseline_start, baseline_end)
        baseline_samples, metric_keys = build_samples(
            workflow.prom_url, workflow.namespace, baseline_start, baseline_end,
            workflow.prometheus_step, cpu_data=cpu_data, mem_data=mem_data
        )

        # Collect recent samples for prediction
        fault_end = int(time.time())
        fault_samples, _ = build_samples(
            workflow.prom_url, workflow.namespace, fault_end - 60, fault_end,
            workflow.prometheus_step, metric_keys=metric_keys
        )

        try:
            prediction = workflow.rca_client.predict(baseline_samples, fault_samples)
            print(f"🔮 Prediction: {prediction.predicted_label} (confidence: {prediction.confidence:.4f})")

            # Send Slack notification
            evidence = {
                "key_metrics": {"cpu_usage": prediction.confidence},
                "rca_url": workflow.rca_url,
                "prom_url": workflow.prom_url,
            }

            alert = SlackAlert(
                alert_name="predictions_only_mode",
                service=config["service"],
                predicted_rca=prediction.predicted_label,
                confidence=prediction.confidence,
                fault_probability=prediction.fault_probability,
                suspected_services=prediction.suspected_services,
                timestamp=prediction.timestamp,
                evidence=evidence,
            )
            workflow.slack_notifier.send(alert)
            print("✅ Slack notification sent")

        except Exception as e:
            print(f"[ERR] Prediction failed: {e}", file=sys.stderr)

    elif config["mode"] == "inject-only":
        # Skip prediction, just inject fault
        print("⚡ Mode: inject-only (skipping prediction)")
        success = workflow.injector.inject_cpu_stress(config["duration"])
        if success:
            print(f"✅ Fault injected for {config['duration']}s")
            print("⏱ Waiting for metrics to propagate...")
            time.sleep(20)
            print("✅ Inject-only mode completed")
        else:
            print("[ERR] Fault injection failed", file=sys.stderr)
            sys.exit(1)

    # Print summary
    print()
    print("=" * 50)
    print("📋 Summary")
    print("=" * 50)


if __name__ == "__main__":
    main()