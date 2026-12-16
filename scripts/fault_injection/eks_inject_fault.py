"""
EKS Fault Injection Script for Online Boutique & RCA Verification.

Injects real, observable CPU or Memory stress directly into running pods in an
EKS namespace (e.g. microservices-dev) without requiring app-level SIMULATE_*
env vars, and restores pods cleanly afterwards.

Examples:
    python scripts/fault_injection/eks_inject_fault.py \
        --namespace microservices-dev --service recommendation-service \
        --fault cpu_stress --duration 90

    python scripts/fault_injection/eks_inject_fault.py \
        --namespace microservices-dev --service payment-service \
        --fault memory_leak --memory-mb 256 --duration 90

    python scripts/fault_injection/eks_inject_fault.py \
        --namespace microservices-dev --service recommendation-service --restore
"""

import argparse
import subprocess
import sys
import time


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def get_running_pod(namespace: str, service: str) -> str:
    """Find the first Running pod for a service by common Kubernetes labels."""
    for label in (f"app={service}", f"app.kubernetes.io/name={service}"):
        res = run_cmd(
            [
                "kubectl",
                "get",
                "pods",
                "-n",
                namespace,
                "-l",
                label,
                "--field-selector=status.phase=Running",
                "-o",
                "jsonpath={.items[0].metadata.name}",
            ],
            check=False,
        )
        pod = res.stdout.strip()
        if res.returncode == 0 and pod:
            return pod
    return ""


def inject_cpu_stress(namespace: str, pod: str, duration: int, workers: int) -> None:
    """Burn CPU inside the target pod using Python, Node.js, or POSIX sh."""
    py_code = (
        f"import time, multiprocessing; "
        f"burn = lambda: [x*x for x in iter(lambda: time.time() < {time.time() + duration}, False)]; "
        f"ps = [multiprocessing.Process(target=burn) for _ in range({workers})]; "
        f"[p.start() for p in ps]; [p.join() for p in ps]"
    )
    node_code = (
        f"const end = Date.now() + {duration * 1000}; "
        f"while (Date.now() < end) {{ Math.sqrt(Math.random()); }}"
    )
    shell_cmd = (
        f"if command -v python3 >/dev/null 2>&1; then "
        f"  python3 -c '{py_code}'; "
        f"elif command -v node >/dev/null 2>&1; then "
        f"  for i in $(seq 1 {workers}); do node -e \"{node_code}\" & done; wait; "
        f"else "
        f"  for i in $(seq 1 {workers}); do (while true; do :; done) & done; sleep {duration}; kill $(jobs -p) 2>/dev/null || true; "
        f"fi"
    )
    print(f"[*] Injecting CPU stress ({workers} workers, {duration}s) into pod {namespace}/{pod}...")
    subprocess.run(["kubectl", "exec", "-n", namespace, pod, "--", "sh", "-c", shell_cmd], check=True)
    print("[OK] CPU stress completed.")


def inject_memory_leak(namespace: str, pod: str, memory_mb: int, duration: int) -> None:
    """Allocate and hold memory inside the target pod so cAdvisor working set spikes."""
    shell_cmd = (
        f"if command -v python3 >/dev/null 2>&1; then "
        f"  python3 -c \"import time; buf = bytearray({memory_mb} * 1024 * 1024); time.sleep({duration})\"; "
        f"elif command -v node >/dev/null 2>&1; then "
        f"  node -e \"const b = Buffer.alloc({memory_mb} * 1024 * 1024, 1); setTimeout(() => process.exit(0), {duration * 1000})\"; "
        f"else "
        f"  echo 'Neither python3 nor node found in pod' >&2; exit 1; "
        f"fi"
    )
    print(f"[*] Injecting memory spike ({memory_mb} MiB for {duration}s) into pod {namespace}/{pod}...")
    subprocess.run(["kubectl", "exec", "-n", namespace, pod, "--", "sh", "-c", shell_cmd], check=True)
    print("[OK] Memory spike completed.")


def restore_deployment(namespace: str, service: str) -> None:
    """Restart deployment to clear any lingering stress processes or memory buffers."""
    print(f"[*] Restarting deployment/{service} in {namespace} to restore healthy state...")
    subprocess.run(
        ["kubectl", "rollout", "restart", f"deployment/{service}", "-n", namespace],
        check=True,
    )
    subprocess.run(
        ["kubectl", "rollout", "status", f"deployment/{service}", "-n", namespace, "--timeout=120s"],
        check=True,
    )
    print(f"[OK] deployment/{service} restored.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Inject faults into Online Boutique pods on EKS.")
    parser.add_argument("--namespace", default="microservices-dev", help="Target Kubernetes namespace")
    parser.add_argument("--service", default="recommendation-service", help="Target service/deployment name")
    parser.add_argument("--fault", choices=["cpu_stress", "memory_leak"], default="cpu_stress")
    parser.add_argument("--duration", type=int, default=90, help="Fault duration in seconds")
    parser.add_argument("--workers", type=int, default=2, help="CPU burn workers (for cpu_stress)")
    parser.add_argument("--memory-mb", type=int, default=256, help="Memory to allocate in MiB (for memory_leak)")
    parser.add_argument("--restore", action="store_true", help="Rollout restart target deployment to restore")
    args = parser.parse_args()

    if args.restore:
        restore_deployment(args.namespace, args.service)
        return

    pod = get_running_pod(args.namespace, args.service)
    if not pod:
        print(f"[ERR] No Running pod found for service '{args.service}' in namespace '{args.namespace}'.", file=sys.stderr)
        sys.exit(1)

    if args.fault == "cpu_stress":
        inject_cpu_stress(args.namespace, pod, args.duration, args.workers)
    elif args.fault == "memory_leak":
        inject_memory_leak(args.namespace, pod, args.memory_mb, args.duration)


if __name__ == "__main__":
    main()
