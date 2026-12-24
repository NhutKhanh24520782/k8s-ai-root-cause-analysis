# Kubernetes Monitoring

## 1. Overview

This directory contains the Helm values and Grafana dashboards for the observability stack (`kube-prometheus-stack`) used in **AI-Powered Root Cause Analysis for Kubernetes Microservices**.

### Components

| Component | Purpose |
|---|---|
| `kube-prometheus-stack` | Helm chart bundling Prometheus Operator, Prometheus, Grafana, Alertmanager, `kube-state-metrics`, and `node-exporter` |
<<<<<<< HEAD
| **Prometheus** | Collects cluster, node, pod, and container metrics across namespaces (`monitoring`, `microservices`) |
| **Grafana** | Visualizes microservice resource utilization and cluster health |
| **cAdvisor / kubelet** | Exposes container CPU, memory, and pod network metrics for `microservices` workloads |
| **kube-state-metrics** | Exposes Kubernetes Deployment/Pod readiness, availability, and restart counts |

> **Note on Application Metrics:** The current Online Boutique microservices communicate primarily over gRPC (`frontend` HTTP `:8080` with `/_healthz`; backend services via gRPC) and do not expose a Prometheus `/metrics` endpoint out of the box. Therefore, `prometheus.additionalServiceMonitors` in `helm-values/kube-prometheus-stack-values.yaml` is intentionally empty (`[]`) to avoid failing scrape targets. When OpenTelemetry Collector or `/metrics` instrumentation is added later, add matching `ServiceMonitor` definitions there.
=======
| **Prometheus** | Collects cluster, node, pod, and container metrics across namespaces (`monitoring`, `microservices-dev`, `microservices-staging`, `microservices-prod`) |
| **Grafana** | Visualizes microservice resource utilization and cluster health |
| **cAdvisor / kubelet** | Exposes container CPU, memory, and pod network metrics for workload namespaces |
| **kube-state-metrics** | Exposes Kubernetes Deployment/Pod readiness, availability, and restart counts |
| **Grafana Beyla (eBPF)** | Zero-code eBPF DaemonSet (`helm-values/beyla-values.yaml`) exporting HTTP & gRPC server latency histograms (`http_server_request_duration_seconds_*`, `rpc_server_call_duration_seconds_*`), request rate, and status codes for `microservices-dev` (see [docs/beyla_metrics_schema.md](../docs/beyla_metrics_schema.md)) |
>>>>>>> main

---

## 2. Directory Structure

```text
monitoring/
├── README.md
├── helm-values/
│   ├── beyla-values.yaml
│   └── kube-prometheus-stack-values.yaml
<<<<<<< HEAD
=======
├── prometheus-rules/
│   ├── dev/
│   │   ├── application-rules.yaml
│   │   └── infra-rules.yaml
├── test-slack.yaml
>>>>>>> main
└── grafana-dashboards/
    ├── microservices-overview.json
    └── rca-model-monitoring.json
```

<<<<<<< HEAD
=======
Prometheus alert rules are maintained as `PrometheusRule` manifests in `prometheus-rules/`, grouped by environment.

>>>>>>> main
---

## 3. Prerequisites

- Accessible Amazon EKS cluster with `kubectl` and `helm` (>= 3.14) configured.
<<<<<<< HEAD
- `microservices` namespace and workloads deployed via `kubectl apply -k kubernetes/overlays/dev` (or ArgoCD).
=======
- Dev workloads deployed in `microservices-dev` via `kubectl apply -k kubernetes/overlays/dev` (or ArgoCD).
>>>>>>> main

Verify the cluster and workloads:

```bash
kubectl get nodes
<<<<<<< HEAD
kubectl get pods,svc -n microservices
=======
kubectl get pods,svc -n microservices-dev
>>>>>>> main
```

---

## 4. Deploy the Monitoring Stack

<<<<<<< HEAD
=======
### Configure Slack webhooks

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

>>>>>>> main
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

<<<<<<< HEAD
=======
### Install Grafana Beyla (eBPF HTTP/gRPC Telemetry)

Deploy Beyla in `monitoring` with a `ServiceMonitor` labeled `release: kube-prometheus-stack` so Prometheus scrapes per-Deployment HTTP and gRPC latency histograms, request rates, and status codes without modifying Online Boutique code:

```bash
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

helm upgrade --install beyla \
  grafana/beyla \
  --namespace monitoring \
  --version 1.16.22 \
  --values monitoring/helm-values/beyla-values.yaml \
  --wait

kubectl rollout status daemonset/beyla -n monitoring --timeout=120s
kubectl get daemonset,svc,servicemonitor -n monitoring -l app.kubernetes.io/name=beyla
```

Verify raw Beyla metrics via `port-forward` + `curl` and via Prometheus:

```bash
kubectl port-forward -n monitoring svc/beyla 9400:9400
curl -s http://127.0.0.1:9400/metrics | grep -E "^(http_server_request_duration_seconds|rpc_server_call_duration_seconds)_count" | head -n 20
```

In Prometheus UI (`http://localhost:9090`), verify HTTP & gRPC RED series for `microservices-dev`:

```promql
sum by (k8s_deployment_name) (rate(http_server_request_duration_seconds_count{k8s_namespace_name="microservices-dev"}[1m]))
sum by (k8s_deployment_name) (rate(rpc_server_call_duration_seconds_count{k8s_namespace_name="microservices-dev"}[1m]))
histogram_quantile(0.90, sum by (k8s_deployment_name, le) (rate(rpc_server_call_duration_seconds_bucket{k8s_namespace_name="microservices-dev"}[3m])))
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

>>>>>>> main
---

## 5. Access Prometheus & Grafana

### Prometheus

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090
```

<<<<<<< HEAD
Open `http://localhost:9090` and verify metrics for the `microservices` namespace:

```promql
kube_deployment_status_replicas_ready{namespace="microservices"}
sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="microservices",container!="",container!="POD"}[5m]))
sum by (pod) (container_memory_working_set_bytes{namespace="microservices",container!="",container!="POD"})
=======
Open `http://localhost:9090` and verify metrics for the `microservices-dev` namespace:

```promql
kube_deployment_status_replicas_ready{namespace="microservices-dev"}
sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="microservices-dev",container!="",container!="POD"}[5m]))
sum by (pod) (container_memory_working_set_bytes{namespace="microservices-dev",container!="",container!="POD"})
>>>>>>> main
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

<<<<<<< HEAD
Import `monitoring/grafana-dashboards/microservices-overview.json` via **Dashboards → New → Import** to view:

- Deployment ready & available replicas
- Pod CPU usage (cores)
- Pod memory working set (bytes)
- Pod network RX/TX throughput
- Container restarts (15m)
=======
Import `monitoring/grafana-dashboards/microservices-overview.json` and `monitoring/grafana-dashboards/rca-model-monitoring.json` via **Dashboards → New → Import** (both include a `Namespace` selector defaulting to `microservices-dev`):

- **`microservices-overview.json` (*Microservices & Beyla RED Overview*):**
  - Deployment ready & available replicas, active firing alerts (`ALERTS{alertstate="firing"}`)
  - Pod CPU usage (cores), memory working set (bytes), network RX/TX throughput, container restarts (15m)
  - Grafana Beyla HTTP & gRPC request rate (`req/s`), p90 & p50 server latency (`s`), and HTTP `5xx` / gRPC `!= "OK"` error ratio
- **`rca-model-monitoring.json` (*RCA Model & Alertmanager Monitoring*):**
  - `rca-api` target availability, latest prediction confidence, latest `fault_probability`, deduped/errored webhook counts
  - `/predict` throughput, p95/p50 model inference latency, predictions by label (`normal` vs `fault`), and Alertmanager webhook lifecycle (`received`, `processing`, `success`, `error`)
>>>>>>> main

---

## 6. Current Helm Settings

| Setting | Value |
|---|---|
| Prometheus scrape interval | `15s` |
| Prometheus evaluation interval | `15s` |
| Prometheus retention | `7d` |
| Grafana persistence | `10Gi` (`gp2`) |
<<<<<<< HEAD
=======
| Grafana deployment strategy | `Recreate` (PVC is `ReadWriteOnce`) |
>>>>>>> main
| Alertmanager | Enabled |
| `kube-state-metrics` | Enabled |
| `node-exporter` | Enabled |
| `additionalServiceMonitors` | `[]` (uses cAdvisor / kube-state-metrics / node-exporter) |
<<<<<<< HEAD
=======

---

## 7. Quy trình AIOps: inject → alert → RCA predict → Slack

Runbook này hiện áp dụng cho `dev`: workload và RCA API ở `microservices-dev`; Prometheus và Alertmanager ở `monitoring`.

### 7.1 Luồng và hành vi Slack

1. `eks_inject_fault.py` / `run_aiops_e2e.py` inject lỗi vào một service Online Boutique bất kỳ (CPU stress, memory, scale-to-0, tc netem); cAdvisor và kube-state-metrics cung cấp metric cho Prometheus.
2. Rule trong `prometheus-rules/dev/application-rules.yaml` phát alert (xem bảng 7.5), mỗi alert có label `service` suy ra từ tên pod/deployment.
3. Alertmanager route các alert có `category="application"` và `env="dev"` tới RCA API tại `http://rca-api.microservices-dev.svc.cluster.local:8000/alertmanager`.
4. Route có `continue: true`: Alertmanager vừa gửi alert tới RCA API, vừa tiếp tục gửi alert thô tới receiver `application-slack`.
5. RCA API dự kiến query Prometheus, gọi model prediction rồi gửi một tin Slack RCA riêng bằng `SLACK_WEBHOOK_URL`.

Vì vậy, tin Slack dạng “High CPU usage…” chỉ xác nhận receiver Slack thô hoạt động; **không** xác nhận RCA API đã nhận webhook, chạy model hoặc gửi kết quả dự đoán.

### 7.2 Chuẩn bị cấu hình dev

RCA API cần Secret `slack-webhook-secret` trong chính namespace `microservices-dev`, với key `webhook_url`. Tạo file chỉ chứa webhook URL, lưu ngoài repository, rồi áp dụng Secret:

```bash
kubectl create secret generic slack-webhook-secret \
  --namespace microservices-dev \
  --from-file=webhook_url="<PATH_TO_PRIVATE_FILE>" \
  --dry-run=client -o yaml | kubectl apply -f -
```

Nếu RCA API chưa được triển khai ở dev, áp dụng overlay sau khi tạo Secret:

```bash
kubectl apply -k kubernetes/overlays/dev
```

Đảm bảo RCA API, service và endpoint đã sẵn sàng:

```bash
kubectl get pods,svc,endpoints -n microservices-dev -l app=rca-api
kubectl rollout status deployment/rca-api -n microservices-dev --timeout=120s
```

Alertmanager dùng Secret riêng `slack-webhooks` trong `monitoring` cho hai kênh alert thô (`infra-url`, `app-url`). Không commit hoặc in webhook URL ra log/terminal.

Áp dụng cấu hình monitoring bằng chart version đang dùng:

```bash
helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --version 96.3.0 \
  --values monitoring/helm-values/kube-prometheus-stack-values.yaml \
  --wait \
  --timeout 10m
```

Grafana dùng PVC EBS `gp2` với access mode `ReadWriteOnce`; values đặt `grafana.deploymentStrategy.type: Recreate`. Nếu nâng cấp Deployment cũ báo `rollingUpdate: Forbidden` khi chuyển sang `Recreate`, kiểm tra release trước khi retry:

```bash
helm list -n monitoring
helm history kube-prometheus-stack -n monitoring --max 10
```

Không chạy đồng thời nhiều thao tác Helm và không xóa PVC hoặc Helm release Secret để xử lý lỗi rollout. Với Deployment cũ có strategy `RollingUpdate`, có thể cần thay strategy live một lần sau khi lệnh Helm thất bại:

```bash
kubectl patch deployment kube-prometheus-stack-grafana -n monitoring \
  --type=json \
  -p='[{"op":"replace","path":"/spec/strategy","value":{"type":"Recreate"}}]'
```

Áp dụng alert rules dev:

```bash
kubectl wait \
  --for=condition=Established \
  crd/prometheusrules.monitoring.coreos.com \
  --timeout=120s
kubectl apply --recursive -f monitoring/prometheus-rules/dev/
kubectl get prometheusrules -n monitoring
```

### 7.3 Inject CPU và đợi alert

Rule CPU dev dùng rate window 3 phút (`> 0.15` core) cộng `for: 1m`; dùng ít nhất `240` giây (`300` giây trở lên giúp có dư thời gian cho scrape/evaluation):

```bash
python scripts/fault_injection/eks_inject_fault.py \
  --namespace microservices-dev \
  --service checkout-service \
  --fault cpu_stress \
  --duration 300
```

Lệnh chờ stress hoàn tất khoảng 300 giây. Pod image không có shell thì script dùng ephemeral debug container; máy chạy script cần `kubectl` được cấu hình đúng và quyền `pods/exec` hoặc `pods/ephemeralcontainers`. Nếu cần chủ động restart deployment để dọn sự cố:

```bash
python scripts/fault_injection/eks_inject_fault.py \
  --namespace microservices-dev \
  --service checkout-service \
  --restore
```

Port-forward Prometheus và kiểm tra alert:

```bash
kubectl port-forward -n monitoring \
  svc/kube-prometheus-stack-prometheus 9090:9090
```

Trong Prometheus UI, truy vấn:

```promql
ALERTS{alertname="AIOpsWorkloadCpuHigh",namespace="microservices-dev",alertstate="firing"}
```

Chỉ tiếp tục kiểm tra đường RCA khi alert có trạng thái `firing`.

### 7.4 Xác minh từng hop

Kiểm tra Alertmanager đang trỏ tới namespace đúng mà không in các webhook Slack:

```bash
kubectl get secret alertmanager-kube-prometheus-stack -n monitoring \
  -o jsonpath='{.data.alertmanager\.yaml}' |
  base64 -d |
  grep -Eo 'http://rca-api\.[^:]+\.svc\.cluster\.local:8000/alertmanager'
```

Kết quả dev cần là `http://rca-api.microservices-dev.svc.cluster.local:8000/alertmanager`. Kiểm tra log cả Alertmanager lẫn RCA API:

```bash
kubectl logs -n monitoring alertmanager-kube-prometheus-stack-alertmanager-0 \
  -c alertmanager --since=15m |
  grep -Ei 'rca-webhook|notify failed|lookup rca-api|timeout'

kubectl logs -n microservices-dev deployment/rca-api --since=15m |
  grep -Ei 'POST /alertmanager|Received Alertmanager|Processing alert|RCA prediction|Slack notification|Error processing'
```

`POST /alertmanager` trả HTTP 200 chỉ xác nhận payload được nhận và đưa vào background task; cần log xử lý thành công và log gửi Slack để xác nhận predict end-to-end. Tạo alert giả trực tiếp bằng `curl` chỉ kiểm tra HTTP acceptance, không thay thế test qua Prometheus/Alertmanager.

### 7.5 Bảng lỗi → alert và test tự động

`scripts/fault_injection/run_aiops_e2e.py` chạy trọn luồng inject → chờ alert → chờ log RCA/Slack → restore (chỉ cần `kubectl`):

```bash
python scripts/fault_injection/run_aiops_e2e.py --fault webhook          # alert giả -> rca-api (nhanh nhất)
python scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress
python scripts/fault_injection/run_aiops_e2e.py --fault memory_leak
python scripts/fault_injection/run_aiops_e2e.py --fault payment_failure
python scripts/fault_injection/run_aiops_e2e.py --fault db_slowness
python -u scripts/fault_injection/run_aiops_e2e.py --fault network_latency
python -u scripts/fault_injection/run_aiops_e2e.py --fault all --report-json docs/live_eks_evaluation_with_latency.json
```

Chạy kiểm thử đơn vị và luồng Alertmanager/Beyla cục bộ trước khi chạy E2E trên cụm:

```bash
python -m pytest rca-api/tests -v
```

| Lỗi | Service mặc định | Cách inject | Alert | Thời gian đến alert |
|---|---|---|---|---|
| `cpu_stress` | `ad-service` | CPU burn trong pod (`500m` limit) | `AIOpsWorkloadCpuHigh` (`>0.15` core, `3m`, `for: 1m`) | ~3.5 phút |
| `db_slowness` | `redis-cart` | CPU starvation trên Redis | `AIOpsWorkloadCpuHigh` (`>0.15` core, `3m`, `for: 1m`) | ~3.5 phút |
| `memory_leak` | `recommendation-service` | giữ `+175 MiB` RAM | `AIOpsWorkloadMemoryHigh` (`>180 MiB`, `for: 1m`) | ~2 phút |
| `payment_failure` | `payment-service` | scale replicas `1 → 0` (hoặc lỗi gRPC `!= "OK"`) | `AIOpsDeploymentUnavailable` / `AIOpsServiceHighErrorRate` (`>5%`, `for: 1m`) | ~1.5 phút |
| `network_latency` | `frontend` | `tc netem delay 2200ms` | `AIOpsServiceHighLatency` (`p90 > 0.5s`, `for: 1m`) / `AIOpsDeploymentUnavailable` | ~1.5–2 phút |

Tất cả dùng metric có sẵn của cAdvisor/kube-state-metrics nên áp dụng cho mọi service (`--service`). Script thoát 0 chỉ khi alert firing **và** rca-api log `Slack notification sent`. Model trả `fault`/`normal` kèm `suspected_services`; kết quả `normal` với lỗi yếu/ngắn là đầu ra hợp lệ của model.

### 7.6 Giới hạn hiện tại cần biết

- Với Grafana Beyla (`monitoring/helm-values/beyla-values.yaml`), các dịch vụ HTTP/gRPC trong `microservices-dev` đã có histogram độ trễ (`p90`/`p50`), lưu lượng (`req/s`) và tỷ lệ lỗi mà không cần sửa code ứng dụng (xem schema thực tế tại [docs/beyla_metrics_schema.md](../docs/beyla_metrics_schema.md)). Riêng `redis-cart` dùng giao thức RESP TCP nên độ trễ Redis phản ánh qua `rpc_server_call_duration_seconds` của `cart-service` kết hợp CPU/RAM của `redis-cart`.
- `rca-api` khử trùng alert theo `alertname/namespace/service` trong 10 phút: chạy hai lần cùng loại lỗi trên cùng một service trong khoảng này sẽ chỉ có một tin Slack RCA.
- Alertmanager hiện chỉ route `env=dev` tới `microservices-dev`.

Alertmanager hiện chỉ route `env=dev` tới `microservices-dev`. Muốn bật staging/prod, cần thêm rule labels và route/receiver tương ứng, đồng thời tạo Secret trong namespace `microservices-staging` hoặc `microservices-prod`.
>>>>>>> main
