"""
AIOps end-to-end test & model accuracy evaluator:
    inject fault -> Prometheus alert -> Alertmanager -> rca-api predict -> Slack -> restore.

Usage:
    python scripts/fault_injection/run_aiops_e2e.py --fault webhook          # healthy baseline -> expect `normal`
    python scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress       # ad-service CPU burn
    python scripts/fault_injection/run_aiops_e2e.py --fault memory_leak      # recommendation-service +175 MiB
    python scripts/fault_injection/run_aiops_e2e.py --fault payment_failure  # payment-service scaled to 0
    python scripts/fault_injection/run_aiops_e2e.py --fault db_slowness      # redis-cart CPU starvation
    python scripts/fault_injection/run_aiops_e2e.py --fault network_latency  # tc netem +2200ms on frontend
    python scripts/fault_injection/run_aiops_e2e.py --fault all              # run all 6 scenarios & score model
    python scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress --restore-only

Prometheus is queried through the Kubernetes API service proxy, so no port-forward is needed.
Only `kubectl` (configured for the EKS cluster) is required.

All faults are infrastructure-level (exec stress, scale to 0, tc netem) and detected through
cAdvisor / kube-state-metrics rules in monitoring/prometheus-rules/dev/application-rules.yaml,
so they work on any Online Boutique service via --service.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
EKS_SCRIPT = HERE / "eks_inject_fault.py"

# fault -> (alert name, default target service, default duration seconds, eks_inject_fault.py mode)
# Five distinct Online Boutique services are chosen by default so sequential runs never pollute
# another scenario's pre-fault baseline or collide on alert deduplication.
FAULTS: dict[str, tuple[str, str, int, str]] = {
    "cpu_stress": ("AIOpsWorkloadCpuHigh", "ad-service", 300, "cpu_stress"),
    "memory_leak": ("AIOpsWorkloadMemoryHigh", "recommendation-service", 240, "memory_leak"),
    "payment_failure": ("AIOpsDeploymentUnavailable", "payment-service", 1, "service_down"),
    "db_slowness": ("AIOpsWorkloadCpuHigh", "redis-cart", 300, "cpu_stress"),
    "network_latency": ("AIOpsServiceHighLatency", "frontend", 240, "network_latency"),
}

# Candidate alerts accepted per fault (when Beyla RED rules and kube-state-metrics rules are both active)
CANDIDATE_ALERTS: dict[str, tuple[str, ...]] = {
    "network_latency": ("AIOpsServiceHighLatency", "AIOpsDeploymentUnavailable"),
    "payment_failure": ("AIOpsDeploymentUnavailable", "AIOpsServiceHighErrorRate"),
}

RCA_LOG_PATTERN = (
    "Received Alertmanager",
    "Processing alert",
    "Skipping duplicate",
    "RCA prediction",
    "Suspected services",
    "Slack notification",
    "Error processing",
)

_PRED_RE = re.compile(r"RCA prediction:\s*(\S+)\s*\(confidence:\s*([0-9.]+)\)")
_SUSP_RE = re.compile(r"Suspected services:\s*(\[.*\])")


def sh(cmd: list[str], check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=capture, text=True, check=check)


def prom_query(query: str) -> list[dict[str, Any]]:
    path = (
        "/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/api/v1/query?"
        + urllib.parse.urlencode({"query": query})
    )
    res = sh(["kubectl", "get", "--raw", path], check=False)
    if res.returncode != 0:
        return []
    return json.loads(res.stdout).get("data", {}).get("result", [])


def alert_firing(alert: str, namespace: str, service: str | None = None) -> bool:
    svc_filter = f',service="{service}"' if service else ""
    return bool(
        prom_query(f'ALERTS{{alertname="{alert}",namespace="{namespace}"{svc_filter},alertstate="firing"}}')
    )


def rca_logs(namespace: str, since: str = "20m") -> list[str]:
    res = sh(["kubectl", "logs", "-n", namespace, "deployment/rca-api", f"--since={since}"], check=False)
    return [ln for ln in res.stdout.splitlines() if any(p in ln for p in RCA_LOG_PATTERN)]


def parse_rca_result(alert: str, service: str, started: float, namespace: str) -> dict[str, Any]:
    """Parse rca-api logs for a specific (alert, service) processed after `started`."""
    elapsed = max(int(time.time() - started) + 15, 30)
    logs = rca_logs(namespace, f"{elapsed}s")
    strict_marker = f"Processing alert: {alert} (service={service},"
    loose_marker = f"Processing alert: {alert}"

    start_idx = -1
    for i, line in enumerate(logs):
        if strict_marker in line:
            start_idx = i

    out: dict[str, Any] = {
        "done": False,
        "predicted_label": None,
        "confidence": None,
        "suspected_services": [],
        "slack_sent": False,
        "logs": logs,
    }
    if start_idx < 0:
        return out

    tail = logs[start_idx:]
    out["logs"] = tail
    for line in tail[1:]:
        if "Processing alert:" in line:
            break
        m_pred = _PRED_RE.search(line)
        if m_pred:
            out["predicted_label"] = m_pred.group(1)
            out["confidence"] = float(m_pred.group(2))
        m_susp = _SUSP_RE.search(line)
        if m_susp:
            try:
                out["suspected_services"] = list(ast.literal_eval(m_susp.group(1)))
            except (ValueError, SyntaxError):
                pass
        if "Slack notification sent" in line:
            out["slack_sent"] = True
            out["done"] = True
            break
        if "Error processing alert" in line:
            out["done"] = True
            break
    return out


def ensure_prometheus_baseline_ready(namespace: str, min_age_sec: int = 660) -> None:
    """Ensure Prometheus has samples older than 10m in `namespace` before triggering rca-api."""
    q = f'count(container_memory_working_set_bytes{{namespace="{namespace}",container!="",container!="POD"}} offset 11m)'
    if prom_query(q):
        return
    start_res = prom_query('min(process_start_time_seconds{job="kube-prometheus-stack-prometheus"})')
    wait_sec = 120
    if start_res:
        try:
            prom_now, prom_start = float(start_res[0]["value"][0]), float(start_res[0]["value"][1])
            uptime = prom_now - prom_start
            wait_sec = max(int(min_age_sec - uptime) + 15, 15)
        except (KeyError, IndexError, TypeError, ValueError):
            pass
    print(
        f"[WAIT] Prometheus was started recently (<11m of history for baseline window t-30m..t-10m); "
        f"waiting up to {wait_sec}s for baseline samples..."
    )
    deadline = time.time() + wait_sec
    while time.time() < deadline:
        if prom_query(q):
            print("[OK] Prometheus baseline window ready")
            return
        time.sleep(15)
    print("[WARN] Prometheus 11m offset still empty; proceeding anyway")


def preflight(namespace: str) -> None:
    print("[*] Preflight checks")
    sh(["kubectl", "rollout", "status", "deployment/rca-api", "-n", namespace, "--timeout=90s"])
    sh(["kubectl", "get", "secret", "slack-webhook-secret", "-n", namespace])
    rule = sh(["kubectl", "get", "prometheusrules", "-n", "monitoring", "-o", "name"], check=False).stdout
    if "application-rules" not in rule:
        sys.exit(
            "[ERR] PrometheusRule application-rules not applied "
            "(kubectl apply --recursive -f monitoring/prometheus-rules/dev/)"
        )
    ensure_prometheus_baseline_ready(namespace)
    print("[OK] rca-api ready, slack secret exists, alert rules applied, baseline metrics ready")


def fake_webhook(namespace: str, alert_name: str = "AIOpsE2EHealthyCheck") -> None:
    """POST a synthetic Alertmanager payload to rca-api from inside the rca-api pod (using pod UTC clock)."""
    payload = {
        "version": "4",
        "status": "firing",
        "receiver": "rca-webhook",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": alert_name,
                    "namespace": namespace,
                    "service": "frontend",
                    "env": "dev",
                },
                "annotations": {},
                "startsAt": "__CLUSTER_NOW__",
                "endsAt": "0001-01-01T00:00:00Z",
                "generatorURL": "",
                "fingerprint": "__CLUSTER_FP__",
            }
        ],
    }
    py = (
        "import json, sys, time, urllib.request; "
        "p = json.load(sys.stdin); "
        "now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()); "
        "p['alerts'][0]['startsAt'] = now; "
        "p['alerts'][0]['fingerprint'] = f'e2e{int(time.time())}'; "
        "req = urllib.request.Request('http://127.0.0.1:8000/alertmanager', "
        "data=json.dumps(p).encode(), headers={'Content-Type': 'application/json'}, method='POST'); "
        "print(urllib.request.urlopen(req, timeout=10).read().decode())"
    )
    res = subprocess.run(
        ["kubectl", "exec", "-i", "-n", namespace, "deployment/rca-api", "--", "python", "-c", py],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    print((res.stdout or res.stderr).strip())
    if res.returncode != 0:
        sys.exit(1)


def inject(fault: str, namespace: str, service: str, duration: int) -> subprocess.Popen:
    cmd = [
        sys.executable,
        str(EKS_SCRIPT),
        "--namespace",
        namespace,
        "--service",
        service,
        "--fault",
        FAULTS[fault][3],
        "--duration",
        str(max(duration, 1)),
    ]
    print("[*]", " ".join(cmd))
    return subprocess.Popen(cmd)


def restore(namespace: str, service: str) -> None:
    print(f"[*] Restoring {service}")
    sh([sys.executable, str(EKS_SCRIPT), "--namespace", namespace, "--service", service, "--restore"], capture=False)


def run_webhook_scenario(namespace: str, wait_rca: int) -> dict[str, Any]:
    alert_name = f"AIOpsHealthyBaseline_{int(time.time()) % 100000}"
    started = time.time()
    fake_webhook(namespace, alert_name=alert_name)
    print(f"[*] Waiting up to {wait_rca}s for rca-api prediction & Slack on healthy cluster...")
    deadline = time.time() + wait_rca
    parsed: dict[str, Any] = {}
    while time.time() < deadline:
        parsed = parse_rca_result(alert_name, "frontend", started, namespace)
        if parsed.get("done"):
            break
        time.sleep(10)
    print("\n".join(parsed.get("logs", [])) or "[WARN] no rca-api logs matched")
    pred = parsed.get("predicted_label")
    return {
        "scenario": "normal (webhook)",
        "target_service": "none (healthy)",
        "alert": alert_name,
        "alert_fired": True,
        "expected_label": "normal",
        "predicted_label": pred,
        "label_correct": pred == "normal",
        "confidence": parsed.get("confidence"),
        "suspected_services": parsed.get("suspected_services", []),
        "top1_hit": None,
        "top3_hit": None,
        "slack_sent": bool(parsed.get("slack_sent")),
        "duration_sec": round(time.time() - started, 1),
    }


def run_fault_scenario(
    fault: str,
    namespace: str,
    service_override: str | None,
    duration_override: int | None,
    wait_alert: int,
    wait_rca: int,
    no_restore: bool,
) -> dict[str, Any]:
    alert, def_service, def_duration, _ = FAULTS[fault]
    candidates = CANDIDATE_ALERTS.get(fault, (alert,))
    service = service_override or def_service
    duration = duration_override if duration_override is not None else def_duration

    print("\n" + "=" * 72)
    print(f"[SCENARIO] fault={fault} | target={service} | expected_alert={'/'.join(candidates)}")
    print("=" * 72)

    started = time.time()
    proc = inject(fault, namespace, service, duration)
    ok_alert = False
    fired_alert = alert
    parsed: dict[str, Any] = {}
    try:
        print(f"[*] Waiting up to {wait_alert}s for alert {'/'.join(candidates)} (service={service}) to fire...")
        deadline = time.time() + wait_alert
        while time.time() < deadline:
            matched = next((cand for cand in candidates if alert_firing(cand, namespace, service=service)), None)
            if matched:
                ok_alert = True
                fired_alert = matched
                print(f"[OK] Alert {fired_alert} firing")
                break
            time.sleep(12)

        if not ok_alert:
            print(f"[FAIL] Alert {'/'.join(candidates)} did not fire within {wait_alert}s")
        else:
            print(f"[*] Waiting up to {wait_rca}s for rca-api to predict and post to Slack...")
            deadline = time.time() + wait_rca
            while time.time() < deadline:
                for cand in (fired_alert, *[c for c in candidates if c != fired_alert]):
                    parsed = parse_rca_result(cand, service, started, namespace)
                    if parsed.get("done"):
                        fired_alert = cand
                        break
                if parsed.get("done"):
                    break
                time.sleep(10)
            print("\n".join(parsed.get("logs", [])))
            print("[OK] RCA prediction sent to Slack" if parsed.get("slack_sent") else "[FAIL] No Slack RCA log found")
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        if not no_restore:
            restore(namespace, service)

    pred = parsed.get("predicted_label")
    suspected = parsed.get("suspected_services", [])
    top1 = bool(suspected and suspected[0] == service)
    top3 = service in suspected[:3]
    result = {
        "scenario": fault,
        "target_service": service,
        "alert": fired_alert,
        "alert_fired": ok_alert,
        "expected_label": "fault",
        "predicted_label": pred,
        "label_correct": pred == "fault",
        "confidence": parsed.get("confidence"),
        "suspected_services": suspected,
        "top1_hit": top1,
        "top3_hit": top3,
        "slack_sent": bool(parsed.get("slack_sent")),
        "duration_sec": round(time.time() - started, 1),
    }
    print(
        f"[RESULT] {fault} ({service}): predicted={pred} (conf={result['confidence']}), "
        f"suspected={suspected}, top1={top1}, top3={top3}, slack={result['slack_sent']}"
    )
    return result


def print_summary_table(results: list[dict[str, Any]]) -> None:
    print("\n" + "=" * 92)
    print("AIOPS END-TO-END & MODEL ACCURACY SUMMARY")
    print("=" * 92)
    print("| Scenario | Target Service | Alert Fired | Expected | Predicted | Confidence | Suspected (Top-3) | Top-1 | Top-3 | Slack |")
    print("|---|---|---|---|---|---:|---|---|---|---|")
    for r in results:
        conf = f"{r['confidence'] * 100:.2f}%" if isinstance(r["confidence"], float) else "-"
        susp = ", ".join(r["suspected_services"][:3]) or "-"
        t1 = "-" if r["top1_hit"] is None else ("YES" if r["top1_hit"] else "NO")
        t3 = "-" if r["top3_hit"] is None else ("YES" if r["top3_hit"] else "NO")
        print(
            f"| `{r['scenario']}` | `{r['target_service']}` | "
            f"{'YES' if r['alert_fired'] else 'NO'} | `{r['expected_label']}` | "
            f"`{r['predicted_label'] or '-'}` | {conf} | {susp} | {t1} | {t3} | "
            f"{'YES' if r['slack_sent'] else 'NO'} |"
        )

    cls_total = len(results)
    cls_ok = sum(1 for r in results if r["label_correct"])
    fault_rows = [r for r in results if r["top1_hit"] is not None]
    top1_ok = sum(1 for r in fault_rows if r["top1_hit"])
    top3_ok = sum(1 for r in fault_rows if r["top3_hit"])
    slack_ok = sum(1 for r in results if r["slack_sent"])

    print("-" * 92)
    print(f"Binary Classification Accuracy (fault vs normal): {cls_ok}/{cls_total} ({cls_ok / max(cls_total, 1) * 100:.1f}%)")
    if fault_rows:
        print(f"Root-Cause Service Localization Top-1 Accuracy : {top1_ok}/{len(fault_rows)} ({top1_ok / len(fault_rows) * 100:.1f}%)")
        print(f"Root-Cause Service Localization Top-3 Accuracy : {top3_ok}/{len(fault_rows)} ({top3_ok / len(fault_rows) * 100:.1f}%)")
    print(f"End-to-End Slack Delivery Success              : {slack_ok}/{cls_total} ({slack_ok / max(cls_total, 1) * 100:.1f}%)")
    print("=" * 92)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fault", required=True, choices=list(FAULTS) + ["webhook", "normal", "all"])
    ap.add_argument("--namespace", default="microservices-dev")
    ap.add_argument("--service")
    ap.add_argument("--duration", type=int)
    ap.add_argument("--wait-alert", type=int, default=480, help="Max seconds to wait for alert")
    ap.add_argument("--wait-rca", type=int, default=240, help="Max seconds to wait for rca-api logs")
    ap.add_argument("--restore-only", action="store_true")
    ap.add_argument("--no-restore", action="store_true")
    ap.add_argument("--report-json", help="Optional path to save evaluation results as JSON")
    a = ap.parse_args()

    if a.fault == "normal":
        preflight(a.namespace)
        print("[OK] Cluster healthy; no fault injected. Use --fault webhook to test normal prediction.")
        return

    if a.fault in FAULTS and a.restore_only:
        restore(a.namespace, a.service or FAULTS[a.fault][1])
        return

    preflight(a.namespace)
    results: list[dict[str, Any]] = []

    if a.fault == "webhook":
        results.append(run_webhook_scenario(a.namespace, a.wait_rca))
    elif a.fault == "all":
        results.append(run_webhook_scenario(a.namespace, a.wait_rca))
        for fault_key in ("payment_failure", "memory_leak", "cpu_stress", "db_slowness", "network_latency"):
            results.append(
                run_fault_scenario(
                    fault_key, a.namespace, None, None, a.wait_alert, a.wait_rca, a.no_restore
                )
            )
    else:
        results.append(
            run_fault_scenario(
                a.fault, a.namespace, a.service, a.duration, a.wait_alert, a.wait_rca, a.no_restore
            )
        )

    print_summary_table(results)
    if a.report_json:
        Path(a.report_json).write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"[OK] Saved JSON report to {a.report_json}")

    all_passed = all(r["alert_fired"] and r["slack_sent"] for r in results)
    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    main()
