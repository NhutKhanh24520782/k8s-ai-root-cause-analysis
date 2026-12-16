# Kubernetes Monitoring

## 1. Overview

This directory contains the Helm values and Grafana dashboards for the observability stack (`kube-prometheus-stack`) used in **AI-Powered Root Cause Analysis for Kubernetes Microservices**.

### Components

| Component | Purpose |
|---|---|
| `kube-prometheus-stack` | Helm chart bundling Prometheus Operator, Prometheus, Grafana, Alertmanager, `kube-state-metrics`, and `node-exporter` |
| **Prometheus** | Collects cluster, node, pod, and container metrics across namespaces (`monitoring`, `microservices`) |
| **Grafana** | Visualizes microservice resource utilization and cluster health |
| **cAdvisor / kubelet** | Exposes container CPU, memory, and pod network metrics for `microservices` workloads |
| **kube-state-metrics** | Exposes Kubernetes Deployment/Pod readiness, availability, and restart counts |

> **Note on Application Metrics:** The current Online Boutique microservices communicate primarily over gRPC (`frontend` HTTP `:8080` with `/_healthz`; backend services via gRPC) and do not expose a Prometheus `/metrics` endpoint out of the box. Therefore, `prometheus.additionalServiceMonitors` in `helm-values/kube-prometheus-stack-values.yaml` is intentionally empty (`[]`) to avoid failing scrape targets. When OpenTelemetry Collector or `/metrics` instrumentation is added later, add matching `ServiceMonitor` definitions there.

---

## 2. Directory Structure

```text
monitoring/
├── README.md
├── helm-values/
│   └── kube-prometheus-stack-values.yaml
├── prometheus-rules/
│   ├── dev/
│   │   ├── application-rules.yaml
│   │   └── infra-rules.yaml
│   └── staging/
└── grafana-dashboards/
    ├── microservices-overview.json
    └── rca-model-monitoring.json
```

Prometheus alert rules are maintained as `PrometheusRule` manifests in `prometheus-rules/`, grouped by environment.

---

## 3. Prerequisites

- Accessible Amazon EKS cluster with `kubectl` and `helm` (>= 3.14) configured.
- `microservices` namespace and workloads deployed via `kubectl apply -k kubernetes/overlays/dev` (or ArgoCD).

Verify the cluster and workloads:

```bash
kubectl get nodes
kubectl get pods,svc -n microservices
```

---

## 4. Deploy the Monitoring Stack

### Configure Slack webhooks ()

The Alertmanager configuration uses two Slack Incoming Webhooks: one for infrastructure alerts and one for application alerts. Create two local files containing the respective webhook URLs (one URL per file). Keep these files outside the repository and restrict access to them; do not commit webhook URLs [Tutorial: how to get Webhook URL of Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/)

Create the `slack-webhooks` Secret in the `monitoring` namespace. The Secret keys must be `infra-url` and `app-url`, as referenced by the Alertmanager configuration:

```bash
kubectl create namespace monitoring \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl create secret generic slack-webhooks \
  --namespace monitoring \
  --from-file=infra-url="<URL>" \
  --from-file=app-url="<URL>" \
  --dry-run=client -o yaml | kubectl apply -f -
```

Replace the example file paths with the paths to your local files. Create or update this Secret before installing or upgrading the Helm release. The values file mounts it into Alertmanager and reads the two keys as API URLs.

### Install or upgrade the Helm release

```bash
helm repo add prometheus-community \
  https://prometheus-community.github.io/helm-charts
helm repo update

helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --create-namespace \
  --values monitoring/helm-values/kube-prometheus-stack-values.yaml \
  --wait
```

Verify pods and services in `monitoring`:

```bash
kubectl get pods,svc -n monitoring
```

### Apply Prometheus alert rules

After the monitoring stack is installed and its `PrometheusRule` CRD is available, apply the rule manifests recursively:

```bash
kubectl wait \
  --for=condition=Established \
  crd/prometheusrules.monitoring.coreos.com \
  --timeout=120s

kubectl apply --recursive -f monitoring/prometheus-rules/
kubectl get prometheusrules -n monitoring
```

The Alertmanager routes alerts with `category: infrastructure` or `category: application` to their corresponding Slack webhook. Application alerts should include a `service` label so the Slack message can identify the affected service.

---

## 5. Access Prometheus & Grafana

### Prometheus

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090
```

Open `http://localhost:9090` and verify metrics for the `microservices` namespace:

```promql
kube_deployment_status_replicas_ready{namespace="microservices"}
sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="microservices",container!="",container!="POD"}[5m]))
sum by (pod) (container_memory_working_set_bytes{namespace="microservices",container!="",container!="POD"})
```

### Grafana

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Open `http://localhost:3000` (username: `admin`). Retrieve the generated admin password from the cluster Secret:

```bash
kubectl get secret kube-prometheus-stack-grafana \
  -n monitoring \
  -o jsonpath='{.data.admin-password}' | base64 --decode
echo
```

Import `monitoring/grafana-dashboards/microservices-overview.json` via **Dashboards → New → Import** to view:

- Deployment ready & available replicas
- Pod CPU usage (cores)
- Pod memory working set (bytes)
- Pod network RX/TX throughput
- Container restarts (15m)

---

## 6. Current Helm Settings

| Setting | Value |
|---|---|
| Prometheus scrape interval | `15s` |
| Prometheus evaluation interval | `15s` |
| Prometheus retention | `7d` |
| Grafana persistence | `10Gi` (`gp2`) |
| Alertmanager | Enabled |
| `kube-state-metrics` | Enabled |
| `node-exporter` | Enabled |
| `additionalServiceMonitors` | `[]` (uses cAdvisor / kube-state-metrics / node-exporter) |
