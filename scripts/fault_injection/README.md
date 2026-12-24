<<<<<<< HEAD
# Fault Injection Scripts — A3.1 (Đình Tân + Phước Thọ)

This directory contains automated scripts to inject controlled microservice faults for building the Root Cause Analysis dataset.

## Supported Fault Scenarios

| Fault Label | Target Component | Injection Method | Expected Symptoms |
|---|---|---|---|
| `normal` | Entire System | None (healthy baseline) | Low latency, 0 error rate, normal CPU/Memory |
| `cpu_stress` | `order-service` | stress-ng / CPU burn loop | Pod CPU spike (>80%), moderate latency increase |
| `payment_failure` | `payment-service` | Env `SIMULATE_PAYMENT_FAILURE=true` | 500 status codes, error rate jump |
| `db_slowness` | `order-service` | Env `SIMULATE_DB_DELAY=true` (+500ms) | p95 DB and order latency spike |
| `memory_leak` | `payment-service` | Env `SIMULATE_MEMORY_LEAK=true` | Resident memory growth over time |
| `network_latency` | Network link | `tc netem` or artificial delay | Gateway and cross-service p95 latency surge |

## Usage

### Individual Fault Injections:
```bash
# Inject payment failure
python scripts/fault_injection/inject_payment_failure.py
# Restore payment-service
python scripts/fault_injection/inject_payment_failure.py --restore

# Inject CPU stress
python scripts/fault_injection/inject_cpu_stress.py --service order-service --duration 300

# Inject DB slowness
python scripts/fault_injection/inject_db_slowness.py --delay-ms 500
# Restore DB latency
python scripts/fault_injection/inject_db_slowness.py --restore

# Inject memory leak
python scripts/fault_injection/inject_memory_leak.py --service payment-service --rate-mb 20
# Restore memory leak
python scripts/fault_injection/inject_memory_leak.py --restore --service payment-service

# Inject network latency
python scripts/fault_injection/inject_network_latency.py --service order-service --delay-ms 200
# Restore network latency
python scripts/fault_injection/inject_network_latency.py --restore --service order-service
```

### Complete Automated Cycle (Step 1 to 6 in PDF):
```bash
python scripts/fault_injection/run_collection_cycle.py --duration-per-fault 300 --baseline-wait 120
```
=======
# Fault Injection Scripts

Controlled fault injection for Online Boutique on EKS. Every fault is **infrastructure-level**
(exec stress, scale to 0, `tc netem`), so it works on **any** Online Boutique service without
changing application code, and is detected by cAdvisor / kube-state-metrics alert rules.

## Files

| File | Purpose |
|---|---|
| `eks_inject_fault.py` | Low-level injector: `cpu_stress`, `memory_leak`, `service_down`, `network_latency`, `--restore` |
| `run_aiops_e2e.py` | End-to-end test: inject → alert firing → rca-api predict → Slack → restore |
| `verify_rca_on_eks.py` | Calls rca-api `/predict` directly on healthy vs. faulty windows (needs port-forwards) |
| `run_collection_cycle.py` | Dataset collection cycle (see `scripts/data_collection/`) |

## Fault scenarios

| Fault (`--fault`) | Default target | Injection | Alert | Slack RCA |
|---|---|---|---|---|
| `cpu_stress` | `checkout-service` | CPU burn inside pod | `AIOpsWorkloadCpuHigh` (>0.15 core, 3m rate, 1m) | yes |
| `memory_leak` | `recommendation-service` | Hold +175 MiB in pod | `AIOpsWorkloadMemoryHigh` (>180 MiB, 1m) | yes |
| `payment_failure` | `payment-service` | Scale to 0 replicas | `AIOpsDeploymentUnavailable` (1m) | yes |
| `db_slowness` | `redis-cart` | CPU starvation of Redis | `AIOpsWorkloadCpuHigh` (>0.15 core, 3m rate, 1m) | yes |
| `network_latency` | `frontend` | `tc netem delay 2200ms` (probes fail → NotReady) | `AIOpsDeploymentUnavailable` (1m) | yes |

Any scenario can be pointed at another service with `--service <deployment>`.

## Usage

```bash
# Full pipeline test (needs kubectl on the EKS cluster; Prometheus is reached via the API server proxy)
python scripts/fault_injection/run_aiops_e2e.py --fault webhook           # synthetic alert -> rca-api -> Slack (fast)
python scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress --service checkout-service
python scripts/fault_injection/run_aiops_e2e.py --fault memory_leak
python scripts/fault_injection/run_aiops_e2e.py --fault payment_failure
python scripts/fault_injection/run_aiops_e2e.py --fault db_slowness
python -u scripts/fault_injection/run_aiops_e2e.py --fault network_latency
python -u scripts/fault_injection/run_aiops_e2e.py --fault all --report-json docs/live_eks_evaluation.json
python scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress --restore-only   # cleanup

# Low-level injector
python scripts/fault_injection/eks_inject_fault.py --service cart-service --fault cpu_stress --duration 480
python scripts/fault_injection/eks_inject_fault.py --service cart-service --restore
```

`run_aiops_e2e.py` exits 0 only if the alert fired **and** rca-api logged `Slack notification sent`.
The model returns `fault` / `normal` plus ranked `suspected_services`; a `normal` verdict for a
short or weak fault is a valid model output, not a pipeline failure.

`network_latency` needs the cluster to allow ephemeral containers with `NET_ADMIN`
(`kubectl debug --profile=netadmin`) and pulls `nicolaka/netshoot`.
>>>>>>> main
