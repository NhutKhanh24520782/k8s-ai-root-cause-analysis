# AI-Powered Root Cause Analysis for Kubernetes Microservices

A reference AIOps system that uses Kubernetes telemetry to detect anomalies, collect incident datasets, and predict root causes with Machine Learning. The platform runs on Amazon EKS with Terraform, Prometheus, Grafana, GitHub Actions, ArgoCD, and Kustomize.

## Table of Contents

- [Key Features](#key-features)
- [Architecture](#architecture)
  - [System Overview](#1-system-overview)
  - [CI/CD & GitOps Pipeline](#2-cicd--gitops-pipeline)
  - [AIOps Root Cause Analysis Flow](#3-aiops-root-cause-analysis-flow)
  - [Online Boutique Service Topology](#4-online-boutique-service-topology)
  - [rca-api Inference Pipeline](#5-rca-api-inference-pipeline)
  - [Fault Injection & E2E Test Flow](#6-fault-injection--e2e-test-flow)
- [Repository Structure](#repository-structure)
- [Prerequisites](#prerequisites)
- [Infrastructure Deployment](#infrastructure-deployment)
- [Application Deployment](#application-deployment)
- [GitOps CI/CD Pipeline](#gitops-cicd-pipeline)
- [Data Collection & ML Training](#data-collection--ml-training)
- [Monitoring](#monitoring)
- [AIOps Step-by-Step Configuration & Testing Guide](#aiops-step-by-step-configuration--testing-guide)
- [Live EKS End-to-End Evaluation Results](#live-eks-end-to-end-evaluation-results)
- [Verification](#verification)
- [Implementation Status](#implementation-status)
- [Resource Cleanup](#resource-cleanup)

## Key Features

- Sample microservices based on Online Boutique (`frontend`, `checkout-service`, `product-catalog-service`, `cart-service`, `payment-service`, `currency-service`, `shipping-service`, `email-service`, `recommendation-service`, `ad-service`, `load-generator`, plus fallback manifests for `shopping-assistant-service`).
- `redis-cart` for `cart-service` cart state persistence (replacing legacy PostgreSQL).
- Observability powered by Prometheus and Grafana (`kube-prometheus-stack`).
- Controlled fault injection: CPU stress, memory leak, database slowness, payment failure, and network latency.
- Telemetry collection and dataset generation with `run_id` grouping to prevent time-series data leakage.
- Feature engineering and model training with scikit-learn and MLflow.
- Six-class root cause classification (offline ML pipeline):
  `normal`, `cpu_stress`, `payment_failure`, `db_slowness`, `memory_leak`, `network_latency`.
- Online `rca-api`: RCAEval-trained XGBoost binary fault detection + Z-score Top-3 root-cause service localization, triggered by Alertmanager and delivered to Slack.
- Zero-code HTTP/gRPC RED telemetry (rate, errors, p50/p90 latency) via **Grafana Beyla eBPF** — no application code changes.
- Multi-environment configuration (`dev`, `staging`, `prod`) using Kustomize.
- GitOps CI/CD: GitHub Actions (parallel Validate / Checkov / Trivy / SonarQube, Trivy image matrix, OIDC push to ECR) and Argo CD (auto-sync dev/staging, manual prod).

## Architecture

### 1. System Overview

End-to-end view: code → CI security checks → ECR → manual approval → Kustomize manifest → Argo CD → Amazon EKS (provisioned by Terraform) → Beyla/Prometheus telemetry → Alertmanager → `rca-api` (XGBoost + Z-score) → Slack.

![System overview](docs/images/system-overview.png)

Main operational flow:

1. **Terraform** provisions the VPC, EKS cluster, managed node group, ECR repositories, IAM roles and GitHub OIDC.
2. **GitHub Actions** runs parallel quality/security checks, scans all 13 images with Trivy, and on a `v*` tag builds and pushes SemVer-tagged images to **Amazon ECR** via OIDC.
3. The **CD — Approve & Promote** workflow (manual approval) verifies the tag exists in ECR and updates `newTag` in the Kustomize overlay.
4. **Argo CD** detects the Git commit and syncs `dev`/`staging` automatically; `prod` requires a manual Sync.
5. **Grafana Beyla (eBPF)**, cAdvisor and kube-state-metrics feed **Prometheus**; `PrometheusRule`s fire alerts to **Alertmanager**.
6. Alertmanager POSTs the alert to **`rca-api`**, which queries baseline/fault windows, runs the XGBoost detector + Z-score localizer and posts an RCA card to **Slack**.

### 2. CI/CD & GitOps Pipeline

![CI/CD and GitOps pipeline](docs/images/cicd-gitops-pipeline.png)

```mermaid
flowchart LR
    DEV[Developer] -->|push / PR / tag v*| GH[GitHub repo]
    GH -->|trigger| GA[GitHub Actions]

    subgraph S1["Stage 1 - parallel checks"]
        V[Validate Python]
        CK["Checkov (soft fail)"]
        TF[Trivy FS]
        SQ["SonarQube (not a gate)"]
    end

    subgraph S2["Stage 1 - Trivy image matrix (13 services)"]
        BL[Build local image] --> TI[Trivy image scan]
    end

    GA --> V & CK & TF & SQ
    GA -->|PR / tag v*| BL
    V & CK & TF & TI -->|needs| BP["Build & push all (tag v* only)"]
    BP -->|push via OIDC| ECR[(Amazon ECR)]
    BP --> REL[GitHub Release]
    REL -.->|MANUAL approve| CD["cd-approve.yml: set newTag + commit"]
    CD --> GIT[Kustomize overlays in Git]
    GIT -->|watch| ARGO[Argo CD]
    ARGO -->|auto-sync| DEVNS[microservices-dev]
    ARGO -->|auto-sync| STG[microservices-staging]
    ARGO -.->|MANUAL Sync in UI| PROD[microservices-prod]
    ECR -.->|kubelet pull| DEVNS & STG & PROD
```

### 3. AIOps Root Cause Analysis Flow

![AIOps RCA flow](docs/images/aiops-rca-flow.png)

```mermaid
sequenceDiagram
    autonumber
    participant APP as Online Boutique + redis-cart
    participant TEL as Beyla eBPF / cAdvisor / kube-state-metrics
    participant PROM as Prometheus (15s scrape)
    participant AM as Alertmanager
    participant RCA as rca-api (FastAPI)
    participant SL as Slack
    participant SRE as Developer / SRE

    APP->>TEL: HTTP/gRPC traffic, CPU, memory, replicas
    TEL->>PROM: /metrics (ServiceMonitor)
    PROM->>PROM: Evaluate PrometheusRule (CPU, Mem, Down, Latency, ErrorRate)
    PROM->>AM: Alert firing (category=application, env=dev)
    AM-->>SL: Raw alert (infra/app channel)
    AM->>RCA: POST /alertmanager (webhook)
    RCA->>RCA: Dedup alertname/namespace/service (10m), wait 30s
    RCA->>PROM: query_range baseline [T-30m, T-10m] + fault window [T-3m, T]
    PROM-->>RCA: cpu, mem, latency p90/p50, load, error per Deployment
    RCA->>RCA: Build 43 features, XGBoost fault probability, Z-score Top-3
    RCA->>SL: RCA card (label, confidence, suspected services)
    SL-->>SRE: Notify
```

### 4. Online Boutique Service Topology

Workloads in `microservices-<env>` (gRPC between services, HTTP on `frontend`). `load-generator` (Locust, `USERS=25`) generates continuous background traffic.

```mermaid
flowchart LR
    LOAD[load-generator] -->|HTTP| FE[frontend :8080]
    FE --> CATALOG[product-catalog-service]
    FE --> CART[cart-service]
    FE --> REC[recommendation-service]
    FE --> AD[ad-service]
    FE --> CURR[currency-service]
    FE --> SHIP[shipping-service]
    FE --> CHECKOUT[checkout-service]
    REC --> CATALOG
    CART --> REDIS[(redis-cart)]
    CHECKOUT --> PAYMENT[payment-service]
    CHECKOUT --> EMAIL[email-service]
    CHECKOUT --> CURR
    CHECKOUT --> SHIP
    CHECKOUT --> CART
    CHECKOUT --> CATALOG
    RCA[rca-api :8000]:::aiops
    classDef aiops fill:#fff3e0,stroke:#fb8c00
```

### 5. rca-api Inference Pipeline

```mermaid
flowchart TD
    A["POST /alertmanager"] --> B{"status = firing and namespace allowed?"}
    B -- no --> X[Ignore]
    B -- yes --> C{"Duplicate alertname/namespace/service within 10m?"}
    C -- yes --> X
    C -- no --> D["Wait 30s for fault telemetry"]
    D --> E["PromQL query_range: baseline T-30m..T-10m and fault T-3m..T"]
    E --> F["Per-Deployment series: cpu, mem (cAdvisor), latency p90/p50, load, error (Beyla), availability (kube-state-metrics)"]
    F --> G["Sum replicas, carry-forward missing samples, exclude load-generator and rca-api"]
    G --> H["Same metric_keys and units for baseline and fault window"]
    H --> I["Feature engineering: 43 features (z-scores, ratios)"]
    I --> J["XGBoost (RCAEval) - fault probability"]
    I --> K["Z-score localizer - Top-3 suspected services"]
    J --> L["Slack Block Kit RCA card"]
    K --> L
    L --> M["Prometheus metrics: rca_fault_probability, rca_alertmanager_webhooks_total"]
```

### 6. Fault Injection & E2E Test Flow

```mermaid
flowchart LR
    S["run_aiops_e2e.py --fault all"] --> P["Preflight: rca-api ready, Slack secret, rules, baseline >= 11m"]
    P --> W["Scenario 0: synthetic webhook (expect normal)"]
    W --> I["eks_inject_fault.py: cpu_stress / memory_leak / service_down / network_latency"]
    I --> A{"ALERTS firing? (API server proxy to Prometheus)"}
    A -- timeout --> F[Mark alert_fired = NO]
    A -- yes --> L["Parse rca-api logs: label, confidence, Top-3, Slack 200"]
    L --> R["Restore: kill stress / tc qdisc del / scale back + re-enable Argo CD selfHeal"]
    F --> R
    R --> N{"More scenarios?"}
    N -- yes --> I
    N -- no --> T["Summary table + --report-json"]
```

| Scenario | Target | Injection | Expected alert |
| --- | --- | --- | --- |
| `payment_failure` | `payment-service` | Scale replicas `1 → 0` | `AIOpsDeploymentUnavailable` / `AIOpsServiceHighErrorRate` |
| `memory_leak` | `recommendation-service` | `+175 MiB` allocation | `AIOpsWorkloadMemoryHigh` |
| `cpu_stress` | `ad-service` | 2-worker CPU burn | `AIOpsWorkloadCpuHigh` |
| `db_slowness` | `redis-cart` | Redis CPU starvation | `AIOpsWorkloadCpuHigh` |
| `network_latency` | `frontend` | `tc netem delay 2200ms` | `AIOpsServiceHighLatency` / `AIOpsDeploymentUnavailable` |

## Repository Structure

```text
.
├── .github/workflows/        CI and promotion workflows
├── argocd/                   ArgoCD installation and Application / App-of-Apps manifests
├── kubernetes/
│   ├── base/                 Shared Kustomize base manifests for microservices, redis-cart and rca-api
│   └── overlays/             Environment overlays (dev, staging, prod)
├── microservices/
│   ├── services/             Source code for the 12 microservices (Online Boutique)
│   └── docker-compose*.yml   Local build and execution with Docker Compose
├── terraform/                VPC, EKS, ECR, IAM, and remote state bootstrap
├── monitoring/               Prometheus, Grafana dashboards, and Helm values
├── ml/                       Datasets, notebooks, feature engineering, and model training
├── rca-api/                  FastAPI RCA service, Dockerfile, Pydantic schemas, and inference wrapper
├── scripts/
│   ├── fault_injection/      Workload fault injection scripts
│   └── data_collection/      Telemetry collection, cleaning, and dataset export
└── docs/                     Evaluation results, Beyla metric schema, handover specs
    └── images/               Architecture diagrams used in this README
```

## Prerequisites

| Tool | Recommended Version |
| --- | --- |
| AWS CLI | v2 |
| Terraform | >= 1.10 |
| kubectl | Compatible with Kubernetes / EKS |
| Helm | >= 3.14 |
| Docker | Stable |
| Python | >= 3.11 |
| Git | Latest |

Authenticate AWS CLI before provisioning infrastructure:

```bash
aws configure
aws sts get-caller-identity
```

Install Python dependencies for ML scripts:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r ml/requirements.txt
```

## Infrastructure Deployment

Initialize the Terraform remote state backend first:

```bash
cd terraform/bootstrap
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
cd ../..
```

Update the S3 bucket in `terraform/backend.tf`, then initialize and apply the core infrastructure:

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform fmt
terraform validate
terraform plan
terraform apply
```

Configure `kubectl` using the `kubeconfig_command` output or the following command:

```bash
aws eks update-kubeconfig \
  --region ap-southeast-1 \
  --name ai-rca-dev-cluster

kubectl get nodes
```

See [terraform/README.md](terraform/README.md) for infrastructure details and AWS cost considerations.

## Application Deployment

The repository supports deployment to three independent namespaces:

| Environment | Namespace | Argo CD sync policy |
| --- | --- | --- |
| Development | `microservices-dev` | Automatic sync and self-healing |
| Staging | `microservices-staging` | Automatic sync and self-healing |
| Production | `microservices-prod` | Manual sync; no automated sync policy |

The shopping assistant is not included in the EKS overlays. It requires external GCP/AlloyDB configuration and is therefore disabled in the Kubernetes base.

### Option A — Deploy directly with Kustomize

Create each namespace and apply the corresponding overlay:

```bash
for namespace in microservices-dev microservices-staging microservices-prod; do
  kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f -
done

kubectl apply -k kubernetes/overlays/dev
kubectl apply -k kubernetes/overlays/staging
kubectl apply -k kubernetes/overlays/prod
```

Direct Kustomize deployment does not provide the Argo CD sync or self-healing behavior. It is useful for testing or a one-time deployment.

Verify each environment:

```bash
kubectl get pods,svc -n microservices-dev
kubectl get pods,svc -n microservices-staging
kubectl get pods,svc -n microservices-prod

kubectl rollout status deployment/frontend -n microservices-dev
kubectl rollout status deployment/checkout-service -n microservices-staging
kubectl rollout status deployment/payment-service -n microservices-prod
kubectl rollout status deployment/redis-cart -n microservices-dev
```

### Option B — Deploy all environments with Argo CD

After installing Argo CD, deploy the App-of-Apps root:

```bash
kubectl apply -f argocd/apps/app-of-apps.yaml

kubectl get applications -n argocd
```

The root application reads `argocd/apps/` and creates:

- `microservices-dev` → `kubernetes/overlays/dev` → `microservices-dev`
- `microservices-staging` → `kubernetes/overlays/staging` → `microservices-staging`
- `microservices-prod` → `kubernetes/overlays/prod` → `microservices-prod`

Argo CD creates the destination namespaces through `CreateNamespace=true`. No separate namespace YAML is required.

Check and sync the applications:

```bash
argocd app get microservices-dev
argocd app get microservices-staging
argocd app get microservices-prod

# DEV and STAGING normally sync automatically.
argocd app sync microservices-dev
argocd app sync microservices-staging

# PROD intentionally requires an explicit sync.
argocd app sync microservices-prod
```

### Recommended promotion sequence

1. Push a `v*.*.*` Git tag to trigger the CI workflow.
2. Promote the verified tag to `dev` using **CD — Approve & Promote (Dispatch)**.
3. Verify dev workloads, health checks, logs, and monitoring metrics.
4. Promote the same tag to `staging` and run the smoke test against `microservices-staging`.
5. Configure the `prod` GitHub Environment with required reviewers.
6. Promote to `prod`, review the Git manifest change, then run `argocd app sync microservices-prod` manually.

> Use the same immutable image tag across environments. Environment differences are represented by the Kustomize overlays, not by rebuilding separate application images.

## GitOps CI/CD Pipeline

### CI

Push a SemVer tag to build and push container images to Amazon ECR:

```bash
git tag v1.0.8
git push origin v1.0.8
```

The `ci.yml` workflow (see [diagram](#2-cicd--gitops-pipeline)) runs in stages:

| Stage | Jobs (run in parallel) | Trigger | Gate |
| --- | --- | --- | --- |
| 1 | `validate` (Python), `checkov` (IaC, soft fail), `trivy-fs`, `sonarqube` | push / PR / tag | `sonarqube` is informational, not a gate |
| 1 | `trivy-image` matrix — build local image + Trivy scan for 13 services | PR / tag `v*` | required |
| 2 | `build-and-push` — push all images to ECR via OIDC | tag `v*` only | `needs: validate, checkov, trivy-fs, trivy-image` |
| 3 | `release` — GitHub Release | tag `v*` only | `needs: build-and-push` |

### Promotion / CD

In GitHub Actions, run **CD — Approve & Promote (Dispatch)**:

- Select a specific service or `all`.
- Choose the target environment: `dev`, `staging`, or `prod`.
- Enter the release tag (e.g., `v1.0.8`).
- Check the confirmation checkbox.

The `cd-approve.yml` workflow verifies that the tag exists in ECR, updates `kustomization.yaml`, commits with `[skip ci]`, and lets ArgoCD sync the changes.

Install ArgoCD:

```bash
kubectl create namespace argocd
kubectl apply -n argocd \
  --server-side \
  --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/install.yaml

kubectl apply -f argocd/apps/app-of-apps.yaml
```

See [argocd/README.md](argocd/README.md) for GitOps operations, self-healing, and rollback instructions.

## Data Collection & ML Training

Run the ML pipeline completely offline using synthetic data:

```bash
python scripts/data_collection/generate_synthetic_data.py \
  --runs-per-class 6 \
  --samples-per-run 25 \
  --output ml/data/dataset_cleaned.csv

python ml/src/train.py \
  --data ml/data/dataset_cleaned.csv \
  --model all

python ml/src/predict.py --sample
```

When running against an active EKS cluster and Prometheus:

```bash
kubectl port-forward -n monitoring \
  svc/kube-prometheus-stack-prometheus 9090:9090
```

Run an individual fault-injection script, for example:

```bash
python scripts/fault_injection/eks_inject_fault.py --service payment-service --fault service_down
python scripts/fault_injection/eks_inject_fault.py --service payment-service --restore
```

End-to-end AIOps test (inject → alert → RCA predict → Slack → restore), see [scripts/fault_injection/README.md](scripts/fault_injection/README.md):

```bash
python scripts/fault_injection/run_aiops_e2e.py --fault webhook          # quick check
python scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress       # also: memory_leak, payment_failure, db_slowness, network_latency
```

> **Live collection limitation:** `run_collection_cycle.py` currently has an empty `FAULT_SCRIPTS` map, so its automatic injection/restoration steps do not dispatch the individual scripts yet. Run the individual scripts and metrics collector manually until that mapping is implemented.

Collect and clean metrics:

```bash
python scripts/data_collection/collect_metrics.py \
  --prometheus http://localhost:9090 \
  --fault normal \
  --run-id run_normal_001 \
  --duration 300 \
  --interval 5 \
  --output ml/data/dataset_raw.csv

python scripts/data_collection/export_dataset.py \
  --input ml/data/dataset_raw.csv \
  --output-dir ml/data

python ml/src/train.py \
  --data ml/data/dataset_cleaned.csv \
  --model all
```

Launch the MLflow UI:

```bash
mlflow ui --backend-store-uri ./mlruns --port 5000
```

The benchmark report is in [docs/evaluation_results.md](docs/evaluation_results.md), and the ML-to-API contract is specified in [docs/handover_b1_to_b2.md](docs/handover_b1_to_b2.md). The `ml/models/` and cleaned CSV artifacts are generated outputs and are not committed by design.

## Monitoring

Install `kube-prometheus-stack`:

```bash
helm repo add prometheus-community \
  https://prometheus-community.github.io/helm-charts

helm repo update

helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --create-namespace \
  --version 96.3.0 \
  --values monitoring/helm-values/kube-prometheus-stack-values.yaml \
  --wait \
  --timeout 10m
```

For the dev fault-injection → Alertmanager → RCA prediction → Slack runbook and current limitations, see [monitoring/README.md](monitoring/README.md).

Access Grafana:

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Prometheus Helm values and Grafana dashboards are located in [monitoring/](monitoring/).

## AIOps Step-by-Step Configuration & Testing Guide

This section walks through configuring and testing the complete **Online Boutique → Fault Injection → Prometheus Alert → Alertmanager → `rca-api` Prediction → Slack Notification** workflow on Amazon EKS (`microservices-dev`).

### Step 1 — Create Namespace & Slack Webhook Secrets

Two Kubernetes Secrets hold Slack Incoming Webhook URLs (keep webhook URL files outside the Git repository):

1. `slack-webhooks` in `monitoring` (used by Alertmanager for raw infrastructure and application alerts):

```bash
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

kubectl create secret generic slack-webhooks \
  --namespace monitoring \
  --from-file=infra-url="<PATH_TO_INFRA_WEBHOOK_FILE>" \
  --from-file=app-url="<PATH_TO_APP_WEBHOOK_FILE>" \
  --dry-run=client -o yaml | kubectl apply -f -
```

1. `slack-webhook-secret` in `microservices-dev` (used by `rca-api` to post AI Root-Cause Analysis cards):

```bash
kubectl create namespace microservices-dev --dry-run=client -o yaml | kubectl apply -f -

kubectl create secret generic slack-webhook-secret \
  --namespace microservices-dev \
  --from-file=webhook_url="<PATH_TO_RCA_WEBHOOK_FILE>" \
  --dry-run=client -o yaml | kubectl apply -f -
```

### Step 2 — Deploy Monitoring Stack, Grafana Beyla (eBPF) & Prometheus Alert Rules

1. Install `kube-prometheus-stack` (which configures Alertmanager to forward `category="application", env="dev"` alerts to `http://rca-api.microservices-dev.svc.cluster.local:8000/alertmanager`):

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  --create-namespace \
  --version 96.3.0 \
  --values monitoring/helm-values/kube-prometheus-stack-values.yaml \
  --wait \
  --timeout 10m
```

1. Deploy **Grafana Beyla** (`monitoring/helm-values/beyla-values.yaml`) as an eBPF DaemonSet with a `ServiceMonitor` (`release: kube-prometheus-stack`) to export zero-code HTTP & gRPC server latency histograms, request rates, and status codes (`http_server_request_duration_seconds_*`, `rpc_server_call_duration_seconds_*` — full verified schema in [docs/beyla_metrics_schema.md](docs/beyla_metrics_schema.md)):

```bash
helm upgrade --install beyla \
  grafana/beyla \
  --namespace monitoring \
  --version 1.16.22 \
  --values monitoring/helm-values/beyla-values.yaml \
  --wait

# Verify Beyla DaemonSet, ServiceMonitor, and live /metrics output:
kubectl rollout status daemonset/beyla -n monitoring --timeout=120s
kubectl get daemonset,svc,servicemonitor -n monitoring -l app.kubernetes.io/name=beyla
kubectl port-forward -n monitoring svc/beyla 9400:9400
# In another terminal:
curl -s http://127.0.0.1:9400/metrics | grep -E "^(http_server_request_duration_seconds|rpc_server_call_duration_seconds)_count" | head -n 20
```

1. Apply the Online Boutique `PrometheusRule` manifests (resource + HTTP/gRPC latency & error rules):

```bash
kubectl wait --for=condition=Established crd/prometheusrules.monitoring.coreos.com --timeout=120s
kubectl apply --recursive -f monitoring/prometheus-rules/dev/
kubectl get prometheusrules -n monitoring
```

### Step 3 — Deploy Online Boutique & `rca-api` via ArgoCD

Ensure container images (including `rca-api` with the baked `ml/models/xgboost/` model) are pushed to ECR and referenced in `kubernetes/overlays/dev/kustomization.yaml`, then sync with ArgoCD:

```bash
kubectl apply -f argocd/apps/app-of-apps.yaml

# Force an immediate refresh after pushing manifest updates to Git:
kubectl annotate application microservices-dev -n argocd argocd.argoproj.io/refresh=hard --overwrite

# Verify all 13 deployments (11 Online Boutique apps + redis-cart + rca-api) are Ready:
kubectl rollout status deployment/rca-api -n microservices-dev --timeout=120s
kubectl get pods,svc -n microservices-dev
```

### Step 4 — Unit Tests (`pytest`) & Cluster Pre-Flight Verification

Run the local `rca-api` unit/integration test suite (validates PromQL HTTP/gRPC latency/load/error extraction, unit conversion, multi-replica summing, carry-forward, rule manifests, and XGBoost latency-fault detection without needing a live cluster), then run the cluster health checks once EKS is up:

```bash
python -m pytest rca-api/tests -v
python scripts/test_aiops_layers.py
python scripts/fault_injection/run_aiops_e2e.py --fault normal
```

### Step 5 — Test Individual Faults or Full End-to-End Suite

`scripts/fault_injection/run_aiops_e2e.py` automates **fault injection → waiting for Prometheus alert `firing` → waiting for `rca-api` inference & Slack delivery (`HTTP 200`) → clean pod/ArgoCD restoration**:

```bash
# 1. Fast synthetic webhook sanity check on healthy cluster (expects `normal`)
python -u scripts/fault_injection/run_aiops_e2e.py --fault webhook

# 2. Individual infrastructure-level faults on Online Boutique services
python -u scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress       # default: ad-service (500m CPU limit)
python -u scripts/fault_injection/run_aiops_e2e.py --fault memory_leak      # default: recommendation-service
python -u scripts/fault_injection/run_aiops_e2e.py --fault payment_failure  # default: payment-service (scale to 0)
python -u scripts/fault_injection/run_aiops_e2e.py --fault db_slowness      # default: redis-cart (CPU starvation)
python -u scripts/fault_injection/run_aiops_e2e.py --fault network_latency  # default: frontend (tc netem +2200ms)

# Target any other Online Boutique service explicitly:
python -u scripts/fault_injection/run_aiops_e2e.py --fault cpu_stress --service frontend

# 3. Run all 6 scenarios sequentially and export JSON accuracy report (~18 minutes)
python -u scripts/fault_injection/run_aiops_e2e.py --fault all --report-json docs/live_eks_evaluation_with_latency.json
```

> **Note on ArgoCD `selfHeal` & Deduplication:** For `payment_failure` (`service_down`), `eks_inject_fault.py` automatically pauses `selfHeal` on `ai-rca-root-app` and `microservices-dev` during the outage and re-enables both upon restoration. `rca-api` deduplicates repeated Alertmanager webhooks by `alertname/namespace/service` for 10 minutes.

## Live EKS End-to-End Evaluation Results

Executed live on `ai-rca-dev-cluster` (`microservices-dev`) with **Grafana Beyla eBPF** HTTP/gRPC RED telemetry enabled across all 6 EKS worker nodes (`docs/live_eks_evaluation_with_latency.json`, compared against the pre-Beyla cAdvisor-only baseline in `docs/live_eks_evaluation.json`):

| Scenario | Target Service | Injection Method | Prometheus Alert | Alert Fired | Top-3 Suspected Services (`rca-api`) | Root-Cause Hit | XGBoost Pre-Beyla | XGBoost + Beyla eBPF (Confidence) | Slack Delivered |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `normal` (baseline) | *(healthy cluster)* | Synthetic webhook | `AIOpsHealthyBaseline` | YES | `payment-service`, `cart-service`, `shipping-service` | — | `normal` (`99.98%`) | **`normal` (`99.99%`)** | YES (`200`) |
| `payment_failure` | `payment-service` | Scale replicas `1 → 0` | `AIOpsDeploymentUnavailable` | YES | **`payment-service`**, `frontend`, `checkout-service` | **Top-1 (#1)** | `normal` (`99.91%`) | **`fault` (`98.61%`)** | YES (`200`) |
| `memory_leak` | `recommendation-service` | `+175 MiB` heap buffer | `AIOpsWorkloadMemoryHigh` | YES | **`recommendation-service`**, `frontend`, `shipping-service` | **Top-1 (#1)** | `fault` (`99.85%`) | **`fault` (`99.98%`)** | YES (`200`) |
| `cpu_stress` (`500m`) | `ad-service` | 2-worker CPU burn | `AIOpsWorkloadCpuHigh` | YES | **`ad-service`**, `payment-service`, `cart-service` | **Top-1 (#1)** | `fault` (`99.38%`)* | **`fault` (`99.06%`)** | YES (`200`) |
| `db_slowness` (`200m`) | `redis-cart` | Redis CPU starvation | `AIOpsWorkloadCpuHigh` | YES | `cart-service`, **`redis-cart`**, `checkout-service` | **Top-2 (#2)** | `normal` (`92.62%`) | `normal` (`51.71%`) / **`fault` (`82.87%`)**† | YES (`200`) |
| `network_latency` | `frontend` | `tc netem delay 2200ms` | `AIOpsDeploymentUnavailable` | YES | **`frontend`**, `cart-service`, `ad-service` | **Top-1 (#1)** | `normal` (`58.43%`) | **`fault` (`99.98%`)** | YES (`200`) |

*\*Pre-Beyla `500m` CPU stress verified on `frontend`; on `300m`-capped `checkout-service`, Linux CFS throttles CPU at `30%` of one core (`max_cpu_pct ≈ 25.8%`, below the RCAEval XGBoost `27.5%–37.0%` median/Q3 split thresholds) while still ranking `checkout-service` Top-1 (`anomaly_z = 43.98`).*  
*†In the initial sequential run 3 minutes after Beyla rollout, `[T-30m, T-10m]` overlapped pre-Beyla zero-load history (`fault_probability = 48.29%` vs. `7.38%` pre-Beyla); re-evaluated against a warm post-Beyla baseline on the exact same EKS fault window (`1798051195..1798051375`), `db_slowness` classifies as **`fault` (`82.87%` confidence)**.*

### Accuracy & Engineering Findings

- **End-to-End Pipeline & Slack Delivery:** **100% (`6/6`)** — every scenario triggered its Prometheus alert, routed through Alertmanager to `rca-api /alertmanager`, queried pre-fault `[T-30m, T-10m]` baseline and `[T-3m, T]` fault telemetry from Prometheus, posted a formatted Block Kit RCA card to Slack, and restored workloads cleanly.
- **Root-Cause Service Localization (`suspected_services`):** **80% Top-1 (`4/5`) and 100% Top-3 (`5/5`)** — every direct service fault (`payment-service`, `recommendation-service`, `ad-service`, `frontend`) is pinpointed at **#1**; during `redis-cart` CPU starvation (`db_slowness`), Beyla captures the resulting gRPC latency surge on its direct caller `cart-service` (`#1`, `latency_ms`) alongside `redis-cart` (`#2`, `cpu`), surfacing the complete causal chain in Top-2.
- **Impact of Grafana Beyla eBPF on Zero-Shot XGBoost Binary Classification (`50.0% → 83.3%–100%`):**
  - Because ~59% of the RCAEval-trained XGBoost decision gain comes from HTTP/gRPC latency & load features (`mean_lat_z`, `max_lat_ratio`, `max_lat50_ratio`), adding zero-code Beyla eBPF telemetry improved live binary classification from **`3/6 (50.0%)`** pre-Beyla to **`5/6 (83.3%)`** in cold-start sequential testing and **`6/6 (100.0%)`** with a warm 30-minute Beyla baseline — flipping both `payment_failure` (`normal 99.91% → fault 98.61%`) and `network_latency` (`normal 58.43% → fault 99.98%`) while preserving **0% false positives** on healthy cluster traffic (`99.99%` `normal`).

## Verification

Port-forward `frontend`:

```bash
kubectl port-forward -n microservices-dev svc/frontend 8080:8080
```

Run a quick smoke test:

```bash
curl http://localhost:8080/_healthz
curl -I http://localhost:8080/
```

Then open `http://localhost:8080` in your browser to verify the Online Boutique storefront (`load-generator` automatically generates background traffic).

Check monitoring and ArgoCD status:

```bash
kubectl get pods -n monitoring
kubectl get applications -n argocd
kubectl get pods,svc -n microservices-dev

# For another environment:
# kubectl get pods,svc -n microservices-staging
# kubectl get pods,svc -n microservices-prod
```

## Implementation Status

| Component | Status |
| --- | --- |
| AWS VPC & EKS via Terraform | Configured |
| ECR repositories | Configured |
| Microservices (Online Boutique) & Redis | Manifests and source code ready |
| Kustomize base & overlays | Implemented |
| GitHub Actions CI/CD | Workflows ready |
| ArgoCD App-of-Apps | Manifests ready |
| Prometheus & Grafana | Configured |
| Fault injection & data collection | Five fault types via `eks_inject_fault.py` / `run_aiops_e2e.py` on any Online Boutique service; automated dataset cycle (`run_collection_cycle.py`) still has an empty `FAULT_SCRIPTS` map |
| ML training & prediction | Pipeline and benchmark documentation ready |
| MLflow experiment tracking | Integrated in training code |
| Cleaned CSV / `.joblib` model artifacts | Generated locally; excluded from Git |
| FastAPI RCA API | Implemented (`main.py`, `Dockerfile`, `requirements.txt`) and enabled in Kustomize base & overlays (requires `rca-api` ECR repo & image push) |
| AIOps flow (inject → alert → rca-api predict → Slack) | Implemented for `dev`: rules on cAdvisor/kube-state-metrics → Alertmanager → `rca-api /alertmanager` → Prometheus window → XGBoost model → Slack RCA card. Verified on the dev cluster with `run_aiops_e2e.py`; see [monitoring/README.md](monitoring/README.md#7-quy-trình-aiops-inject--alert--rca-predict--slack) |
| Jenkins pipeline | No Jenkinsfile; GitHub Actions is the active CI/CD system |
| Shopping assistant | Source/Compose exists; Kubernetes base deployment is disabled |

### Recent Updates

- Prometheus collection now includes service-aware label matching and safe fallbacks to cAdvisor container metrics.
- Traffic generation can run continuously in the background during fault collection cycles.
- Fault simulation flags and Prometheus observability have been added or strengthened for payment failure, memory growth, database delay, CPU stress, and network latency.
- The ML dataset uses 900 rows across 36 `run_id` groups, with 6 runs per standardized fault label.
- Training uses a group split by `run_id` rather than random row-level splitting to reduce temporal leakage.
- Pydantic schemas and a `RCAPredictor` inference wrapper define the ML-to-RCA API contract.
- GitHub Actions and Kustomize overlays provide tag-based promotion for `dev`, `staging`, and `prod`; Argo CD deploys dev/staging automatically and leaves production manual.
- The `rca-api/` directory now implements the FastAPI service (`main.py` with `/health`, `/predict`, `/metrics`), `Dockerfile` (baking `ml/models/xgboost/`), and `requirements.txt`, and is enabled in `kubernetes/base/kustomization.yaml` and `kubernetes/overlays/{dev,staging,prod}/kustomization.yaml` (ensure the `rca-api` ECR repository exists and the image is pushed before Argo CD syncs).
- The automated live collection cycle does not currently invoke any fault script because `FAULT_SCRIPTS` is empty; use the individual injection scripts until this is implemented.
- The trained model files, cleaned dataset, and MLflow artifacts are intentionally ignored by Git and must be generated or restored before inference.

Per-directory READMEs provide component-specific guidance. Status statements in this root README reflect the files currently present in the repository; generated datasets and ML artifacts are excluded by `.gitignore`.

## Resource Cleanup

```bash
# Remove Argo CD Applications first; the App-of-Apps also manages the child Applications.
kubectl delete -f argocd/apps/app-of-apps.yaml --ignore-not-found
kubectl delete -f argocd/apps/microservices-dev.yaml --ignore-not-found
kubectl delete -f argocd/apps/microservices-staging.yaml --ignore-not-found
kubectl delete -f argocd/apps/microservices-prod.yaml --ignore-not-found

# Remove workloads and supporting namespaces.
kubectl delete namespace microservices-dev microservices-staging microservices-prod monitoring argocd --ignore-not-found

cd terraform
terraform destroy
```

> ⚠️ EKS, EC2 node groups, and NAT Gateways incur ongoing AWS charges. Clean up resources after finishing your demo and monitor AWS Budgets before running Terraform.
