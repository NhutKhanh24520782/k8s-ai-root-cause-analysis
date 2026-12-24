# scripts/

| Path | Purpose |
|---|---|
| `fault_injection/` | Fault injection and the end-to-end AIOps test (`run_aiops_e2e.py`). See its README. |
| `data_collection/` | Prometheus metric collection, synthetic data generation, dataset export, traffic generation. |
| `test_aiops_layers.py` | Layered health check of the AIOps stack (connectivity, then per-component). Run from the repo root: `python scripts/test_aiops_layers.py`. |

Scripts have a usage header, never hard-code credentials, and only touch the namespace you pass
(default `microservices-dev`).

For the full inject → alert → RCA → Slack runbook see [monitoring/README.md](../monitoring/README.md#7-quy-trình-aiops-inject--alert--rca-predict--slack).
