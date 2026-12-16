"""
End-to-end fault injection → RCA prediction → Slack warning pipeline.

Usage:
  python scripts/inject_predict_slack.py \
      --slack-webhook-url APPLICATION_URL \
      --service recommendation-service \
      --duration 120 \
      --step 15
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def http_get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_post_json(url: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def query_prometheus_range(prom_url: str, promql: str, start: int, end: int, step: int) -> dict[str, dict[int, float]]:
    """Query Prometheus /api/v1/query_range and return {pod_prefix: {timestamp: value}}."""
    params = urllib.parse.urlencode({
        "query": promql,
        "start": start,
        "end": end,
        "step": f"{step}s",
    })
    url = f"{prom_url.rstrip('/')}/api/v1/query_range?{params}"
    body = http_get_json(url)
    if body.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed: {body}")

    series_map: dict[str, dict[int, float]] = {}
    for item in body.get("data", {}).get("result", []):
        pod = item.get("metric", {}).get("pod", "")
        if not pod:
            continue
        # Strip Deployment ReplicaSet/Pod hash suffix to get service name
        parts = pod.split("-")
        service = "-".join(parts[:-2]) if len(parts) >= 3 else pod
        ts_values = series_map.setdefault(service, {})
        for ts, val in item.get("values", []):
            try:
                ts_values[int(float(ts))] = float(val)
            except (ValueError, TypeError):
                continue
    return series_map


def build_samples(prom_url: str, namespace: str, start: int, end: int, step: int, metric_keys: list[str] | None = None) -> tuple[list[dict], list[str]]:
    """Build RCA API MetricSample list from Prometheus cAdvisor CPU & Memory metrics."""
    cpu_q = (
        f'sum by (pod) (rate(container_cpu_usage_seconds_total'
        f'{{namespace="{namespace}",container!="",container!="POD"}}[1m])) * 100'
    )
    mem_q = (
        f'sum by (pod) (container_memory_working_set_bytes'
        f'{{namespace="{namespace}",container!="",container!="POD"}})'
    )

    cpu_data = query_prometheus_range(prom_url, cpu_q, start, end, step)
    mem_data = query_prometheus_range(prom_url, mem_q, start, end, step)

    timestamps = sorted({ts for svc in cpu_data.values() for ts in svc.keys()})
    if not timestamps:
        raise RuntimeError(f"No Prometheus samples found in namespace '{namespace}' for {start}..{end}.")

    if metric_keys is None:
        services = sorted(set(cpu_data.keys()) | set(mem_data.keys()))
        metric_keys = [f"{svc}_cpu" for svc in services] + [f"{svc}_mem" for svc in services]

    samples = []
    for ts in timestamps:
        metrics: dict[str, float] = {}
        for key in metric_keys:
            if key.endswith("_cpu"):
                svc = key[:-4]
                metrics[key] = cpu_data.get(svc, {}).get(ts, 0.0)
            elif key.endswith("_mem"):
                svc = key[:-4]
                metrics[key] = mem_data.get(svc, {}).get(ts, 0.0)
        samples.append({"time": ts, "metrics": metrics})

    return samples, metric_keys


def send_slack_card(webhook_url: str, alert_name: str, service: str, predicted_rca: str, confidence: float, candidates: list, evidence: dict):
    percentage = round(confidence * 100, 1)

    candidate_text = "\n".join([
        f"• *{c.get('fault_type')}*: {round(c.get('probability', 0) * 100, 1)}%"
        for c in candidates[:3]
    ])

    blocks = [
        {
            "text": {
                "text": f"🚨 [AIOps Incident] {alert_name}",
                "emoji": True,
            },
        },
        {
            "fields": [
            ],
        },
        {
            "text": {
                "text": f"*Top Ranked Root Causes:*\n{candidate_text}",
            },
        },
        {
            "elements": [
                {
                    "text": f"⏱ *Timestamp:* {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())} | *Project:* AIOps K8s Root Cause Analysis",
                }
            ],
        },
    ]

    payload = json.dumps({"blocks": blocks}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"[OK] Slack notification sent (Status: {resp.status})")
            return True
    except Exception as exc:
        print(f"[ERR] Failed to send Slack message: {exc}", file=sys.stderr)
        return False


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Fault injection → RCA prediction → Slack warning pipeline.")
    parser.add_argument("--slack-webhook-url", required=True, help="Slack Incoming Webhook URL")
    parser.add_argument("--service", default="recommendation-service", help="Kubernetes service/deployment name to target")
    parser.add_argument("--namespace", default="microservices-dev", help="Target Kubernetes namespace")
    parser.add_argument("--duration", type=int, default=120, help="Fault injection duration in seconds")
    parser.add_argument("--step", type=int, default=15, help="Prometheus query step in seconds")
    parser.add_argument("--rca-url", default="http://localhost:8000", help="Base URL of rca-api")
    parser.add_argument("--prom-url", default="http://localhost:9090", help="Base URL of Prometheus")
    args = parser.parse_args()

    rca_url = args.rca_url.rstrip("/")
    prom_url = args.prom_url.rstrip("/")
    namespace = args.namespace
    service = args.service
    duration = args.duration
    step = args.step

    print(f"=== Fault Injection → RCA Prediction → Slack Warning Pipeline ===")
    print(f"Target: {namespace}/{service}")
    print(f"Fault duration: {duration}s")
    print(f"Prometheus step: {step}s")
    print()

    # 1. Build baseline samples from healthy window (30-10 min ago)
    now = int(time.time())
    baseline_samples, metric_keys = build_samples(
        prom_url, namespace, now - 1800, now - 600, step
    )
    print(f"[1/5] Collected {len(baseline_samples)} baseline samples with metric keys: {metric_keys[:3]}...")

    # 2. Inject fault into EKS cluster
    print(f"[2/5] Injecting {('cpu_stress' if duration > 0 else 'no')} fault into {service} for {duration}s...")
    inject_script = Path(__file__).with_name("eks_inject_fault.py")
    try:
        subprocess.run(
            [
                sys.executable,
                str(inject_script),
                "--namespace", namespace,
                "--service", service,
                "--fault", "cpu_stress",
                "--duration", str(duration),
            ],
            check=True,
        )
        print(f"[OK] Fault injection script completed.")
    except subprocess.CalledProcessError as e:
        print(f"[ERR] Fault injection failed: {e}", file=sys.stderr)
        sys.exit(1)

    # Wait for the fault to be reflected in Prometheus
    print("[3/5] Waiting 20s for Prometheus to scrape the latest metrics...")
    time.sleep(20)

    # 4. Collect fault window samples
    fault_end = int(time.time())
    fault_start = fault_end - duration - 60
    fault_samples, _ = build_samples(
        prom_url, namespace, fault_start, fault_end, step, metric_keys=metric_keys
    )
    print(f"[4/5] Collected {len(fault_samples)} fault window samples.")

    # 5. Call RCA API predict
    print("[5/5] Calling RCA API /predict...")
    try:
        res = http_post_json(f"{rca_url}/predict", {
            "baseline_samples": baseline_samples,
            "samples": fault_samples,
        })
        predicted_label = res["predicted_label"]
        confidence = res["confidence"]
        fault_probability = res["fault_probability"]
        suspected_services = res["suspected_services"]
        timestamp = res["timestamp"]

        print(f"RCA Prediction Result:")
        print(f"  predicted_label: {predicted_label}")
        print(f"  confidence: {confidence:.4f}")
        print(f"  fault_probability: {fault_probability:.4f}")
        print(f"  suspected_services: {suspected_services}")
        print(f"  timestamp: {timestamp}")

        # 6. Send Slack warning
        print()
        print("Sending Slack warning...")
        # Use the first suspected service for the alert
        first_suspected = suspected_services[0]["service"] if suspected_services else service
        send_slack_card(
            webhook_url=args.slack_webhook_url,
            alert_name=f"AIOps{service.replace('-', '').replace('_', '')}CPUAlert",
            service=first_suspected,
            predicted_rca="cpu_stress",
            confidence=confidence,
            candidates=suspected_services,
            evidence={"key_metrics": [f"{first_suspected}_cpu", f"{first_suspected}_mem"]},
        )
        print("[OK] Pipeline completed successfully!")
    except Exception as e:
        print(f"[ERR] RCA API predict failed: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()