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
import uuid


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


def get_pod_container(namespace: str, pod: str) -> str:
    result = run_cmd(
        [
            "kubectl",
            "get",
            "pod",
            pod,
            "-n",
            namespace,
            "-o",
            "jsonpath={.spec.containers[0].name}",
        ],
        check=False,
    )
    container = result.stdout.strip()
    if result.returncode != 0 or not container:
        detail = (result.stderr or "no regular container found").strip()
        raise RuntimeError(f"Could not determine target container for {namespace}/{pod}: {detail}")
    return container


def _kubectl_exec_with_shell(
    namespace: str,
    pod: str,
    container: str,
    shell_cmd: str,
) -> subprocess.CompletedProcess:
    """Run the command in the app container or an attached ephemeral debug container."""
    for shell in (["sh", "-c"], ["bash", "-c"]):
        try:
            return subprocess.run(
                [
                    "kubectl",
                    "exec",
                    "-n",
                    namespace,
                    pod,
                    "-c",
                    container,
                    "--",
                ]
                + shell
                + [shell_cmd],
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip()
            if "executable file not found" not in detail.lower():
                raise RuntimeError(f"kubectl exec failed for {namespace}/{pod}: {detail}") from exc

    # Distroless images have no shell. Attach explicitly; without --attach kubectl
    # can return after creating the ephemeral container while its command is running.
    debug_name = f"fault-injector-{uuid.uuid4().hex[:8]}"
    try:
        return subprocess.run(
            [
                "kubectl",
                "debug",
                "-n",
                namespace,
                f"pod/{pod}",
                "--image=busybox:1.36",
                f"--container={debug_name}",
                f"--target={container}",
                "--attach=true",
                "-i",
                "--",
                "sh",
                "-c",
                shell_cmd,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise RuntimeError(f"kubectl debug failed for {namespace}/{pod}: {detail}") from exc


def inject_cpu_stress(
    namespace: str,
    pod: str,
    container: str,
    duration: int,
    workers: int,
) -> None:
    """Burn CPU for the requested duration using Python, Node.js, or a shell loop."""
    py_code = (
        "import multiprocessing, time\n"
        f"deadline = time.monotonic() + {duration}\n"
        "def burn():\n"
        "    while time.monotonic() < deadline:\n"
        "        pass\n"
        f"processes = [multiprocessing.Process(target=burn) for _ in range({workers})]\n"
        "for process in processes:\n"
        "    process.start()\n"
        "for process in processes:\n"
        "    process.join()"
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
        f"  i=0; while [ \"$i\" -lt {workers} ]; do "
        f"    (while :; do :; done) & i=$((i + 1)); "
        f"  done; sleep {duration}; kill $(jobs -p) 2>/dev/null || true; wait; "
        f"fi"
    )
    print(f"[*] Injecting CPU stress ({workers} workers, {duration}s) into pod {namespace}/{pod}...")
    started = time.monotonic()
    _kubectl_exec_with_shell(namespace, pod, container, shell_cmd)
    elapsed = time.monotonic() - started
    if elapsed < duration - 1:
        raise RuntimeError(
            f"CPU stress ended early after {elapsed:.1f}s; expected about {duration}s."
        )
    print("[OK] CPU stress completed.")


def inject_memory_leak(
    namespace: str,
    pod: str,
    container: str,
    memory_mb: int,
    duration: int,
) -> None:
    """Allocate and hold memory inside the target pod so cAdvisor working set spikes."""
    shell_cmd = (
        f"if command -v python3 >/dev/null 2>&1; then "
        f"  python3 -c \"import time; buf = bytearray({memory_mb} * 1024 * 1024); time.sleep({duration})\"; "
        f"elif command -v node >/dev/null 2>&1; then "
        f"  node -e \"const b = Buffer.alloc({memory_mb} * 1024 * 1024, 1); setTimeout(() => process.exit(0), {duration * 1000})\"; "
        f"elif command -v awk >/dev/null 2>&1; then "
        f"  awk 'BEGIN{{s=sprintf(\"%1048576s\",\"x\"); for(i=0;i<{memory_mb};i++) a[i]=s i; system(\"sleep {duration}\")}}'; "
        f"else "
        f"  echo 'No suitable runtime (python3/node/awk) found in pod' >&2; exit 1; "
        f"fi"
    )
    print(f"[*] Injecting memory spike ({memory_mb} MiB for {duration}s) into pod {namespace}/{pod}...")
    started = time.monotonic()
    _kubectl_exec_with_shell(namespace, pod, container, shell_cmd)
    elapsed = time.monotonic() - started
    if elapsed < duration - 1:
        raise RuntimeError(
            f"Memory stress ended early after {elapsed:.1f}s; expected about {duration}s."
        )
    print("[OK] Memory spike completed.")


def _set_argo_selfheal(namespace: str, enabled: bool) -> None:
    """Toggle Argo CD selfHeal on the root App-of-Apps and child Application (best effort).

    With selfHeal on, Argo CD reverts `kubectl scale` within seconds (and the root
    App-of-Apps `ai-rca-root-app` would revert the child Application if not paused too).
    `restore` always re-enables selfHeal on both.
    """
    patch = '{"spec":{"syncPolicy":{"automated":{"selfHeal":%s}}}}' % str(enabled).lower()
    apps = ("ai-rca-root-app", namespace) if not enabled else (namespace, "ai-rca-root-app")
    state = "enabled" if enabled else "disabled"
    for app_name in apps:
        res = run_cmd(
            ["kubectl", "patch", "application", app_name, "-n", "argocd", "--type", "merge", "-p", patch],
            check=False,
        )
        if res.returncode == 0:
            print(f"[*] Argo CD selfHeal {state} for application {app_name}")
        else:
            print(f"[WARN] Could not set Argo CD selfHeal={enabled} on {app_name}: {res.stderr.strip()}")


def inject_service_down(namespace: str, service: str) -> None:
    """Scale the deployment to 0 replicas (restore with --restore)."""
    _set_argo_selfheal(namespace, False)
    print(f"[*] Scaling deployment/{service} in {namespace} to 0 replicas...")
    subprocess.run(["kubectl", "scale", f"deployment/{service}", "-n", namespace, "--replicas=0"], check=True)
    print("[OK] Service is down; alert AIOpsDeploymentUnavailable fires after ~1-2 minutes.")


def inject_network_latency(namespace: str, pod: str, container: str, delay_ms: int, duration: int) -> None:
    """Add egress latency with tc netem from an ephemeral container (needs NET_ADMIN).

    The qdisc stays on the pod interface until the pod is recreated (--restore).
    With a delay above the probe timeout the pod turns NotReady, which raises
    AIOpsDeploymentUnavailable.
    """
    debug_name = f"fault-netem-{uuid.uuid4().hex[:8]}"
    # Sleep briefly before printing/exiting so `kubectl debug --attach` captures stdout reliably after image pull.
    shell_cmd = f"tc qdisc replace dev eth0 root netem delay {delay_ms}ms && sleep 1 && echo netem-applied"
    print(f"[*] Injecting +{delay_ms}ms network latency into pod {namespace}/{pod}...")
    res = subprocess.run(
        [
            "kubectl", "debug", "-n", namespace, f"pod/{pod}", "--image=nicolaka/netshoot:latest",
            f"--container={debug_name}", f"--target={container}", "--profile=netadmin",
            "--attach=true", "-i", "--", "sh", "-c", shell_cmd,
        ],
        capture_output=True,
        text=True,
    )
    applied = res.returncode == 0 and "netem-applied" in res.stdout
    if not applied:
        # Fallback: when image pull delays attach, check ephemeral container logs / exitCode directly.
        logs = run_cmd(["kubectl", "logs", "-n", namespace, pod, "-c", debug_name], check=False)
        exit_code = run_cmd(
            [
                "kubectl", "get", "pod", pod, "-n", namespace,
                "-o", f'jsonpath={{.status.ephemeralContainerStatuses[?(@.name=="{debug_name}")].state.terminated.exitCode}}',
            ],
            check=False,
        ).stdout.strip()
        applied = ("netem-applied" in logs.stdout) or (exit_code == "0")
    if not applied:
        raise RuntimeError(f"tc netem failed: {(res.stderr or res.stdout).strip()}")
    print(f"[OK] Latency applied; holding for {duration}s (use --restore to remove).")
    time.sleep(duration)


def restore_deployment(namespace: str, service: str) -> None:
    """Restart deployment to clear any lingering stress processes or memory buffers."""
    replicas = run_cmd(
        ["kubectl", "get", f"deployment/{service}", "-n", namespace, "-o", "jsonpath={.spec.replicas}"],
        check=False,
    ).stdout.strip()
    if replicas == "0":
        subprocess.run(["kubectl", "scale", f"deployment/{service}", "-n", namespace, "--replicas=1"], check=True)
    _set_argo_selfheal(namespace, True)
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
    parser.add_argument("--fault", choices=["cpu_stress", "memory_leak", "service_down", "network_latency"], default="cpu_stress")
    parser.add_argument("--delay-ms", type=int, default=2200, help="Latency in ms (for network_latency)")
    parser.add_argument(
        "--duration",
        type=int,
        default=300,
        help="Fault duration in seconds (CPU rule uses a 3m rate and a 1m pending period)",
    )
    parser.add_argument("--workers", type=int, default=2, help="CPU burn workers (for cpu_stress)")
    parser.add_argument("--memory-mb", type=int, default=175, help="Memory to allocate in MiB (for memory_leak)")
    parser.add_argument("--restore", action="store_true", help="Rollout restart target deployment to restore")
    args = parser.parse_args()

    if args.duration < 1:
        parser.error("--duration must be at least 1 second")
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.memory_mb < 1:
        parser.error("--memory-mb must be at least 1")
    if args.fault == "cpu_stress" and args.duration < 240:
        print(
            "[WARN] The dev CPU alert uses a 3-minute rate window and `for: 1m`; "
            "an injection shorter than 240 seconds may end before it fires. "
            "Use --duration 240 or longer."
        )

    if args.restore:
        restore_deployment(args.namespace, args.service)
        return

    if args.fault == "service_down":
        inject_service_down(args.namespace, args.service)
        return

    pod = get_running_pod(args.namespace, args.service)
    if not pod:
        print(f"[ERR] No Running pod found for service '{args.service}' in namespace '{args.namespace}'.", file=sys.stderr)
        sys.exit(1)

    try:
        container = get_pod_container(args.namespace, pod)
    except RuntimeError as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        sys.exit(1)

    if args.fault == "cpu_stress":
        inject_cpu_stress(args.namespace, pod, container, args.duration, args.workers)
    elif args.fault == "memory_leak":
        inject_memory_leak(args.namespace, pod, container, args.memory_mb, args.duration)
    elif args.fault == "network_latency":
        inject_network_latency(args.namespace, pod, container, args.delay_ms, args.duration)


if __name__ == "__main__":
    main()
