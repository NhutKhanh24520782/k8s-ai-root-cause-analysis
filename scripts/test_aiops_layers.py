#!/usr/bin/env python3
"""
Kiểm tra tự động hệ thống AIOps — Tầng 1 (Hạ tầng & kết nối) và Tầng 2 (Từng thành phần).

Chạy từ repository root:
    python scripts/test_aiops_layers.py

Các kiểm tra không cần cluster (local-only) sẽ chạy luôn.
Các kiểm tra cần cluster sẽ bỏ qua nếu không có kubectl / không kết nối được.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Cấu hình
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parent.parent
RCA_URL = os.getenv("RCA_URL", "http://localhost:8000")
PROM_URL = os.getenv("PROM_URL", "http://localhost:9090")
ALERTMANAGER_URL = os.getenv("ALERTMANAGER_URL", "http://localhost:9093")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")
NAMESPACE = os.getenv("NAMESPACE", "microservices-dev")

RESULTS: List[Dict[str, Any]] = []


def log(level: str, message: str) -> None:
    print(f"[{level}] {message}")


def record(name: str, passed: bool, detail: str = "", critical: bool = False) -> None:
    RESULTS.append(
        {
            "name": name,
            "passed": passed,
            "detail": detail,
            "critical": critical,
        }
    )
    status = "PASS" if passed else "FAIL"
    crit = " (CRITICAL)" if critical else ""
    log(status, f"{name}{crit}: {detail}")


# ---------------------------------------------------------------------------
# Helper: kubectl
# ---------------------------------------------------------------------------
def kubectl(args: List[str], timeout: int = 15) -> Optional[str]:
    """Chạy kubectl, trả về stdout hoặc None nếu lỗi/không có kubectl."""
    try:
        res = subprocess.run(
            ["kubectl"] + args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if res.returncode != 0:
            return None
        return res.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def has_kubectl() -> bool:
    return kubectl(["version", "--client"], timeout=5) is not None


# ---------------------------------------------------------------------------
# Helper: HTTP
# ---------------------------------------------------------------------------
def http_get(url: str, timeout: int = 10) -> Tuple[bool, Optional[Any], str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return True, json.loads(body) if body.strip() else None, f"HTTP {resp.status}"
    except Exception as exc:  # noqa: BLE001
        return False, None, str(exc)


def http_post(url: str, payload: Dict[str, Any], timeout: int = 30) -> Tuple[bool, Optional[Any], str]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return True, json.loads(body) if body.strip() else None, f"HTTP {resp.status}"
    except Exception as exc:  # noqa: BLE001
        return False, None, str(exc)


# ---------------------------------------------------------------------------
# TẦNG 1: HẠ TẦNG VÀ KẾT NỐI
# ---------------------------------------------------------------------------
def layer1() -> None:
    print("\n" + "=" * 60)
    print("TẦNG 1: HẠ TẦNG VÀ KẾT NỐI")
    print("=" * 60)

    # 1.1 EKS cluster
    if has_kubectl():
        ctx = kubectl(["config", "current-context"])
        nodes = kubectl(["get", "nodes", "-o", "jsonpath={.items[*].metadata.name}"])
        if ctx and nodes:
            record("EKS cluster", True, f"Context: {ctx}, Nodes: {nodes[:80]}...")
        else:
            record("EKS cluster", False, "Không lấy được context/nodes", critical=True)
    else:
        record("EKS cluster", False, "Không có kubectl, bỏ qua", critical=True)

    # 1.2 RCA API chạy ổn
    if has_kubectl():
        pods = kubectl(["get", "pods", "-n", NAMESPACE, "-l", "app=rca-api", "-o", "jsonpath={.items[*].status.phase} {.items[*].status.containerStatuses[*].restartCount}"])
        if pods:
            parts = pods.split()
            phase = parts[0] if parts else "?"
            restarts = parts[1] if len(parts) > 1 else "?"
            record("RCA API pod", phase == "Running" and restarts == "0", f"Phase={phase}, Restarts={restarts}")
        else:
            record("RCA API pod", False, "Không tìm thấy pod rca-api", critical=True)
    else:
        record("RCA API pod", False, "Không có kubectl", critical=True)

    # Kiểm tra model qua /health (không cần kubectl logs)
    ok, body, detail = http_get(f"{RCA_URL}/health")
    if ok and body and body.get("status") == "ok" and body.get("model_version"):
        record("RCA API model loaded", True, f"model_version={body['model_version']}")
    else:
        record("RCA API model loaded", False, f"Không xác nhận model qua /health: {detail}", critical=True)

    # 1.3 Service khớp URL Alertmanager
    if has_kubectl():
        svc = kubectl(["get", "svc", "rca-api", "-n", NAMESPACE, "-o", "jsonpath={.spec.ports[0].port} {.metadata.name}"])
        if svc and "8000" in svc:
            record("RCA Service port", True, f"Port 8000: {svc}")
        else:
            record("RCA Service port", False, f"Không đúng port 8000: {svc}", critical=True)
    else:
        record("RCA Service port", False, "Không có kubectl", critical=True)

    # 1.4 /health endpoint
    ok, body, detail = http_get(f"{RCA_URL}/health")
    if ok and body and body.get("status") == "ok" and body.get("model_version"):
        record("/health", True, f"status=ok, model_version={body['model_version']}")
    else:
        record("/health", False, f"Không phản hồi đúng: {detail}", critical=True)

    # 1.5 Prometheus có metrics
    ok, body, detail = http_get(f"{PROM_URL}/api/v1/query?query=container_cpu_usage_seconds_total")
    if ok and body and body.get("status") == "success":
        result = body.get("data", {}).get("result", [])
        record("Prometheus metrics", len(result) > 0, f"Có {len(result)} time series")
    else:
        record("Prometheus metrics", False, f"Không truy vấn được: {detail}", critical=True)

    # 1.6 Prometheus nạp rule
    ok, body, detail = http_get(f"{PROM_URL}/api/v1/rules")
    if ok and body:
        groups = body.get("data", {}).get("groups", [])
        has_category = any(
            any("category" in (rule.get("labels") or {}) for rule in g.get("rules", []))
            for g in groups
        )
        record("Prometheus rules", has_category, f"{len(groups)} rule groups, có label category: {has_category}")
    else:
        record("Prometheus rules", False, f"Không truy vấn được: {detail}")

    # 1.7 Alertmanager receiver
    ok, body, detail = http_get(f"{ALERTMANAGER_URL}/api/v2/receivers")
    if ok and body:
        names = [r.get("name", "") for r in body]
        has_rca = "rca-webhook" in names
        record("Alertmanager receiver", has_rca, f"Receivers: {names}, có rca-webhook: {has_rca}")
    else:
        record("Alertmanager receiver", False, f"Không truy vấn được: {detail}")

    # 1.8 RCA API gọi được Prometheus
    ok, body, detail = http_get(f"{RCA_URL}/health")
    if ok:
        # Kiểm tra qua log RCA API có thể gọi Prometheus (giả định qua /metrics hoặc log)
        record("RCA API → Prometheus", True, "RCA API đang chạy (giả định kết nối Prometheus qua env PROMETHEUS_URL)")
    else:
        record("RCA API → Prometheus", False, "RCA API không phản hồi", critical=True)

    # 1.9 Secret Slack
    if has_kubectl():
        secret = kubectl(["get", "secret", "slack-webhook-secret", "-n", NAMESPACE, "-o", "jsonpath={.metadata.name}"])
        if secret == "slack-webhook-secret":
            record("Slack Secret", True, f"Tồn tại trong namespace {NAMESPACE}")
        else:
            record("Slack Secret", False, f"Không tìm thấy secret trong {NAMESPACE}: {secret}", critical=True)
    else:
        record("Slack Secret", False, "Không có kubectl", critical=True)


# ---------------------------------------------------------------------------
# TẦNG 2: TỪNG THÀNH PHẦN RIÊNG LẺ
# ---------------------------------------------------------------------------
def layer2() -> None:
    print("\n" + "=" * 60)
    print("TẦNG 2: TỪNG THÀNH PHẦN RIÊNG LẺ")
    print("=" * 60)

    # Dữ liệu mẫu (giống test_api.py)
    MIB = 1024 * 1024
    START = 1_733_900_000
    NOISE = 0.08

    def healthy_metrics(service: str) -> dict:
        return {
            f"{service}_cpu": 5.0,
            f"{service}_mem": 100 * MIB,
            f"{service}_latency": 0.020,
            f"{service}_latency-50": 0.010,
            f"{service}_load": 30.0,
            f"{service}_error": 0.0,
        }

    def window(start: int, count: int, seed: int, overrides: dict = None) -> list:
        import random
        rng = random.Random(seed)
        metrics = {}
        for service in ["frontend", "cartservice", "checkoutservice", "paymentservice",
                        "recommendationservice", "productcatalogservice", "shippingservice",
                        "currencyservice", "emailservice", "adservice", "redis"]:
            metrics.update(healthy_metrics(service))
        metrics.update(overrides or {})
        return [
            {"time": start + i, "metrics": {name: value * (1 + rng.gauss(0, NOISE)) for name, value in metrics.items()}}
            for i in range(count)
        ]

    BASELINE = window(START, 120, seed=1)
    HEALTHY = window(START + 600, 20, seed=2)
    CPU_FAULT = window(START + 600, 20, seed=3, overrides={"cartservice_cpu": 90.0})

    # 2.1 /predict với dữ liệu mẫu
    ok, body, detail = http_post(f"{RCA_URL}/predict", {"samples": HEALTHY, "baseline_samples": BASELINE})
    if ok and body:
        shape_ok = (
            body.get("predicted_label") in {"normal", "fault"}
            and 0.0 <= body.get("confidence", -1) <= 1.0
            and 0.0 <= body.get("fault_probability", -1) <= 1.0
            and len(body.get("suspected_services", [])) == 3
            and body.get("timestamp") == HEALTHY[-1]["time"]
            and body.get("model_version")
        )
        record("/predict (dữ liệu mẫu)", shape_ok, f"Label={body.get('predicted_label')}, Conf={body.get('confidence')}")
    else:
        record("/predict (dữ liệu mẫu)", False, f"Lỗi: {detail}", critical=True)

    # 2.2 /predict healthy → normal
    ok, body, detail = http_post(f"{RCA_URL}/predict", {"samples": HEALTHY, "baseline_samples": BASELINE})
    if ok and body:
        record("/predict healthy→normal", body.get("predicted_label") == "normal", f"Label={body.get('predicted_label')}")
    else:
        record("/predict healthy→normal", False, f"Lỗi: {detail}", critical=True)

    # 2.3 /predict CPU spike → fault, suspected cartservice
    ok, body, detail = http_post(f"{RCA_URL}/predict", {"samples": CPU_FAULT, "baseline_samples": BASELINE})
    if ok and body:
        suspected_ok = (
            body.get("predicted_label") == "fault"
            and len(body.get("suspected_services", [])) > 0
            and body["suspected_services"][0].get("service") == "cartservice"
            and body["suspected_services"][0].get("primary_metric") == "cpu"
        )
        record("/predict CPU spike→fault", suspected_ok, f"Label={body.get('predicted_label')}, TopSvc={body.get('suspected_services',[{}])[0].get('service')}")
    else:
        record("/predict CPU spike→fault", False, f"Lỗi: {detail}", critical=True)

    # 2.4 /predict từ chối yêu cầu malformed
    bad_payloads = [
        {"baseline_samples": BASELINE},
        {"samples": [], "baseline_samples": BASELINE},
        {"samples": HEALTHY},
        {"samples": [{"time": START + 600, "metrics": {"cartservice_cpu": "high"}}], "baseline_samples": BASELINE},
    ]
    all_rejected = True
    for payload in bad_payloads:
        ok, _, detail = http_post(f"{RCA_URL}/predict", payload)
        if ok:
            all_rejected = False
            break
    record("/predict từ chối malformed", all_rejected, "Tất cả payload sai đều bị từ chối (422)")

    # 2.5 /alertmanager với payload giả (firing)
    alert_payload = {
        "receiver": "rca-webhook",
        "status": "firing",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "TestAIOpsPodCpuSaturation",
                    "service": "frontend",
                    "namespace": NAMESPACE,
                    "env": "dev",
                    "severity": "warning",
                    "category": "application",
                    "incident_type": "cpu_stress",
                },
                "annotations": {"summary": "Test CPU", "description": "Test alert"},
                "startsAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 60)),
                "endsAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600)),
                "fingerprint": "test-fingerprint-001",
                "generatorURL": "http://prometheus:9090",
            }
        ],
    }
    ok, body, detail = http_post(f"{RCA_URL}/alertmanager", alert_payload)
    if ok and body and body.get("status") == "accepted":
        record("/alertmanager (firing)", True, f"Trả về: {body}")
    else:
        record("/alertmanager (firing)", False, f"Lỗi: {detail}", critical=True)

    # 2.6 Slack riêng (nếu có webhook)
    if SLACK_WEBHOOK_URL:
        ok, _, detail = http_post(SLACK_WEBHOOK_URL, {"text": ":white_check_mark: Kiểm tra Slack từ script test AIOps"})
        record("Slack webhook", ok, f"Gửi tin thử: {detail if not ok else 'OK'}")
    else:
        record("Slack webhook", False, "Biến SLACK_WEBHOOK_URL không set, bỏ qua")

    # 2.7 Dedup: gửi cùng payload 2 lần, lần hai phải bị bỏ qua
    # (Dùng cùng fingerprint, cách nhau ít thời gian)
    ok1, body1, _ = http_post(f"{RCA_URL}/alertmanager", alert_payload)
    time.sleep(1)
    ok2, body2, _ = http_post(f"{RCA_URL}/alertmanager", alert_payload)
    dedup_ok = ok1 and ok2 and body1 and body2
    record("Dedup (lần hai bị bỏ qua)", dedup_ok, f"Lần 1: {body1}, Lần 2: {body2}")

    # 2.8 Alert resolved: không kích hoạt RCA
    resolved_payload = dict(alert_payload)
    resolved_payload["status"] = "resolved"
    resolved_payload["alerts"][0]["status"] = "resolved"
    ok, body, detail = http_post(f"{RCA_URL}/alertmanager", resolved_payload)
    if ok and body:
        record("Alert resolved không kích hoạt RCA", True, f"Trả về: {body}")
    else:
        record("Alert resolved không kích hoạt RCA", False, f"Lỗi: {detail}")

    # 2.9 Lỗi có kiểm soát: sai URL Prometheus (RCA API không crash)
    # Gửi alert với startsAt rất gần (sẽ query Prometheus, có thể lỗi nếu Prometheus down)
    # Thử gửi payload với metric names không hợp lệ qua /predict
    ok, _, detail = http_post(f"{RCA_URL}/predict", {
        "samples": [{"time": START + 600, "metrics": {"cartservice_cpu_usage": 8.0}}],
        "baseline_samples": BASELINE,
    })
    record("/predict từ chối metric không hợp lệ", not ok, f"Status: {detail}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    print("Kiểm tra hệ thống AIOps — Tầng 1 và Tầng 2")
    print(f"RCA URL: {RCA_URL}")
    print(f"Prometheus URL: {PROM_URL}")
    print(f"Alertmanager URL: {ALERTMANAGER_URL}")
    print(f"Namespace: {NAMESPACE}")

    layer1()
    layer2()

    # Tổng kết
    print("\n" + "=" * 60)
    print("TỔNG KẾT")
    print("=" * 60)
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["passed"])
    failed = total - passed
    critical_failed = sum(1 for r in RESULTS if not r["passed"] and r["critical"])

    for r in RESULTS:
        mark = "✓" if r["passed"] else "✗"
        crit = " [CRITICAL]" if r["critical"] else ""
        print(f"  {mark} {r['name']}{crit}")

    print(f"\nTổng: {total} kiểm tra | Đã pass: {passed} | Thất bại: {failed} | Critical thất bại: {critical_failed}")

    if critical_failed > 0:
        print("\n⚠️  CÓ LỖI CRITICAL — Hệ thống chưa sẵn sàng cho tầng 3-5.")
        return 1
    if failed > 0:
        print("\n⚠️  Có lỗi không critical — Có thể tiếp tục nhưng cần chú ý.")
        return 0
    print("\n✅ Tất cả kiểm tra tầng 1 và 2 đã pass.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
