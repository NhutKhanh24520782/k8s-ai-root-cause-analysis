"""
End-to-End RCA Verification Script on Amazon EKS.

Validates that `rca-api` accurately distinguishes healthy vs. faulty states
using real telemetry queried from Prometheus on the EKS cluster:
  1. Checks GET /health on rca-api.
  2. Queries a healthy baseline window (>= 60 samples) from Prometheus.
  3. Verifies POST /predict classifies the current healthy window as `normal`.
  4. Injects a controlled fault into a target pod via eks_inject_fault.py.
  5. Queries the fault window from Prometheus and verifies POST /predict
     classifies it as `fault` and ranks the target service in `suspected_services`.
  6. Restores the target deployment cleanly in all cases.

Prerequisites (in separate terminals):
  kubectl port-forward -n microservices-dev svc/rca-api 8000:8000
  kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090

Usage:
  python scripts/fault_injection/verify_rca_on_eks.py \
      --namespace microservices-dev \
      --service recommendation-service \
      --fault cpu_stress
"""

import argparse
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify rca-api accuracy end-to-end on EKS.")
    parser.add_argument("--rca-url", default="http://localhost:8000", help="Base URL of rca-api")
    parser.add_argument("--prom-url", default="http://localhost:9090", help="Base URL of Prometheus")
    parser.add_argument("--namespace", default="microservices-dev", help="Target microservices namespace")
    parser.add_argument("--service", default="recommendation-service", help="Service to inject fault into")
    parser.add_argument("--fault", choices=["cpu_stress", "memory_leak"], default="cpu_stress")
    parser.add_argument("--duration", type=int, default=90, help="Fault injection duration (seconds)")
    parser.add_argument("--step", type=int, default=15, help="Prometheus query step (seconds)")
    args = parser.parse_args()

    rca_url = args.rca_url.rstrip("/")
    inject_script = Path(__file__).with_name("eks_inject_fault.py")

    # 1. Health check
    health = http_get_json(f"{rca_url}/health")
    print(f"[1/5] /health OK -> {health}")
    if health.get("status") != "ok":
        sys.exit(1)

    # 2. Fetch healthy baseline (30 mins ago -> 10 mins ago) and recent healthy window
    now = int(time.time())
    baseline_samples, metric_keys = build_samples(
        args.prom_url, args.namespace, now - 1800, now - 600, args.step
    )
    healthy_samples, _ = build_samples(
        args.prom_url, args.namespace, now - 300, now - 30, args.step, metric_keys=metric_keys
    )
    print(f"[2/5] Collected {len(baseline_samples)} baseline samples and {len(healthy_samples)} healthy samples.")

    # 3. Verify normal prediction
    normal_res = http_post_json(f"{rca_url}/predict", {
        "baseline_samples": baseline_samples,
        "samples": healthy_samples,
    })
    print(f"[3/5] Healthy window prediction -> label={normal_res['predicted_label']} (fault_prob={normal_res['fault_probability']:.4f})")

    # 4. Inject fault & collect fault window
    fault_start = int(time.time())
    injected = False
    try:
        subprocess.run(
            [
                sys.executable,
                str(inject_script),
                "--namespace", args.namespace,
                "--service", args.service,
                "--fault", args.fault,
                "--duration", str(args.duration),
            ],
            check=True,
        )
        injected = True
        # Wait one scrape interval so the latest points land in Prometheus
        time.sleep(20)
        fault_end = int(time.time())
        fault_samples, _ = build_samples(
            args.prom_url, args.namespace, fault_start - 60, fault_end, args.step, metric_keys=metric_keys
        )

        # 5. Verify fault prediction
        fault_res = http_post_json(f"{rca_url}/predict", {
            "baseline_samples": baseline_samples,
            "samples": fault_samples,
        })
        suspected = [s["service"] for s in fault_res.get("suspected_services", [])]
        print(
            f"[4/5] Fault window prediction -> label={fault_res['predicted_label']} "
            f"(fault_prob={fault_res['fault_probability']:.4f}), suspected={fault_res['suspected_services']}"
        )

        passed = (
            normal_res["predicted_label"] == "normal"
            and fault_res["predicted_label"] == "fault"
            and any(args.service.replace("-", "") in s.replace("-", "") for s in suspected)
        )
        print(f"[5/5] Verification Result: {'PASS' if passed else 'CHECK_DETAILS'}")
        if not passed:
            sys.exit(1)
    finally:
        if injected:
            subprocess.run(
                [
                    sys.executable,
                    str(inject_script),
                    "--namespace", args.namespace,
                    "--service", args.service,
                    "--restore",
                ],
                check=False,
            )


if __name__ == "__main__":
    main()
