# AI-Powered Root Cause Analysis for Kubernetes Microservices

A reference AIOps system that uses Kubernetes telemetry to detect anomalies, collect incident datasets, and predict root causes with Machine Learning. The platform runs on Amazon EKS with Terraform, Prometheus, Grafana, GitHub Actions, ArgoCD, and Kustomize.

## Table of Contents

- [Key Features](#key-features)
- [Architecture](#architecture)
- [Repository Structure](#repository-structure)
- [Prerequisites](#prerequisites)
- [Infrastructure Deployment](#infrastructure-deployment)
- [Application Deployment](#application-deployment)
- [GitOps CI/CD Pipeline](#gitops-cicd-pipeline)
- [Data Collection & ML Training](#data-collection--ml-training)
- [Monitoring](#monitoring)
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
- Six-class root cause classification:
  `normal`, `cpu_stress`, `payment_failure`, `db_slowness`, `memory_leak`, `network_latency`.
- Multi-environment configuration (`dev`, `staging`, `prod`) using Kustomize.
- GitOps CI/CD: GitHub Actions for building/pushing images and ArgoCD for manifest synchronization.

## Architecture

```mermaid
flowchart LR
    DEV[Developer] -->|Push SemVer tag| GH[GitHub Repository]
    GH -->|Tag-triggered workflow| CI[GitHub Actions CI]
    CI -->|Build & push| ECR[Amazon ECR]
    DEV -->|Manual approve| CD[GitHub Actions Promotion]
    CD -->|Update Kustomize overlay| GH
    GH -->|Desired state| ARGO[ArgoCD]

    subgraph AWS["AWS / Amazon EKS"]
        ARGO --> MS[Microservices]
        MS --> LOAD[Load Generator]
        LOAD --> FE[Frontend :8080]
        FE --> CATALOG[Product Catalog]
        FE --> CART[Cart Service]
        FE --> REC[Recommendation]
        FE --> AD[Ad Service]
        FE --> CURR[Currency]
        FE --> SHIP[Shipping]
        FE --> CHECKOUT[Checkout Service]
        CART --> REDIS[(redis-cart)]
        CHECKOUT --> PAYMENT[Payment Service]
        CHECKOUT --> EMAIL[Email Service]
        CHECKOUT --> CURR
        CHECKOUT --> SHIP
        CHECKOUT --> CART
        CHECKOUT --> CATALOG
        MS --> PROM[Prometheus]
        PROM --> GRAFANA[Grafana]
        PROM --> COLLECT[Metric Collector]
        COLLECT --> DATA[Training Dataset]
        DATA --> ML[ML Pipeline]
        ML --> RCA[RCA API / Prediction Service]
    end
```

Main operational flow:

1. Terraform provisions the VPC, EKS cluster, managed node group, ECR repositories, and IAM roles.
2. GitHub Actions builds and pushes container images tagged with SemVer.
3. The promotion workflow verifies that the target tag exists in ECR and updates the Kustomize overlay manifest.
4. ArgoCD detects the Git commit and synchronizes workloads to Amazon EKS.
5. Prometheus collects metrics while fault injection generates labeled incident runs.
6. The ML pipeline predicts the root cause from observability snapshots.

## Repository Structure

```text
.
├── .github/workflows/        CI and promotion workflows
├── argocd/                   ArgoCD installation and Application / App-of-Apps manifests
├── kubernetes/
│   ├── base/                 Shared Kustomize base manifests for microservices & redis-cart
│   ├── overlays/             Environment overlays (dev, staging, prod)
│   ├── postgres/             Legacy PostgreSQL manifests (unused by Online Boutique)
│   └── microservices/        Legacy / manual deployment manifests
├── microservices/
│   ├── services/             Source code for the 12 microservices (Online Boutique)
│   └── docker-compose*.yml   Local build and execution with Docker Compose
├── terraform/                VPC, EKS, ECR, IAM, and remote state bootstrap
├── monitoring/               Prometheus, Grafana dashboards, and Helm values
├── ml/                       Datasets, notebooks, feature engineering, and model training
├── rca-api/                  Pydantic schemas and planned API documentation
├── scripts/
│   ├── fault_injection/      Workload fault injection scripts
│   └── data_collection/      Telemetry collection, cleaning, and dataset export
└── docs/                     Evaluation results and handover specifications
```

## Prerequisites

| Tool | Recommended Version |
|---|---|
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

Deploy the namespaces, `redis-cart`, and all microservices using Kustomize:

```bash
kubectl apply -f kubernetes/base/namespaces.yaml
kubectl apply -k kubernetes/overlays/dev
```

> Note: `shopping-assistant-service` is currently commented out in `kustomization.yaml` because it requires GCP AlloyDB and Secret Manager credentials (`ENABLE_ASSISTANT` is disabled by default on EKS).

Verify the deployed resources:

```bash
kubectl get pods,svc -n microservices
kubectl rollout status deployment/frontend -n microservices
kubectl rollout status deployment/checkout-service -n microservices
kubectl rollout status deployment/cart-service -n microservices
kubectl rollout status deployment/redis-cart -n microservices
```

## GitOps CI/CD Pipeline

### CI

Push a SemVer tag to build and push container images to Amazon ECR:

```bash
git tag v1.0.8
git push origin v1.0.8
```

The `ci.yml` workflow builds all 12 microservice images (`ad-service`, `cart-service`, `checkout-service`, `currency-service`, `email-service`, `frontend`, `load-generator`, `payment-service`, `product-catalog-service`, `recommendation-service`, `shipping-service`, `shopping-assistant-service`) to ECR and creates a GitHub Release.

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
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

kubectl apply -f argocd/apps/app-of-apps.yaml
```

See [argocd/README.md](argocd/README.md) for GitOps operations, self-healing, and rollback instructions.

## Data Collection & ML Training

Run the ML pipeline completely offline using synthetic data:

```bash
python scripts/data_collection/generate_synthetic_data.py \
  --samples 900 \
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

Inject an incident sequence:

```bash
python scripts/fault_injection/run_collection_cycle.py \
  --cycles 2 \
  --step-duration 180
```

Collect and clean metrics:

```bash
python scripts/data_collection/collect_metrics.py \
  --prom-url http://localhost:9090 \
  --output ml/data/dataset_raw.csv \
  --window 60m \
  --step 15s

python scripts/data_collection/export_dataset.py \
  --input ml/data/dataset_raw.csv \
  --output ml/data/dataset_cleaned.csv

python ml/src/train.py \
  --data ml/data/dataset_cleaned.csv \
  --model all
```

Launch the MLflow UI:

```bash
mlflow ui --backend-store-uri ./mlruns --port 5000
```

Benchmark results are documented in [docs/evaluation_results.md](docs/evaluation_results.md), and the ML-to-API contract is specified in [docs/handover_b1_to_b2.md](docs/handover_b1_to_b2.md).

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
  --values monitoring/helm-values/kube-prometheus-stack-values.yaml \
  --wait
```

Access Grafana:

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Prometheus Helm values and Grafana dashboards are located in [monitoring/](monitoring/).

## Verification

Port-forward `frontend`:

```bash
kubectl port-forward -n microservices svc/frontend 8080:8080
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
kubectl get pods,svc -n microservices
```

## Implementation Status

| Component | Status |
|---|---|
| AWS VPC & EKS via Terraform | Configured |
| ECR repositories | Configured |
| Microservices (Online Boutique) & Redis | Manifests and source code ready |
| Kustomize base & overlays | Implemented |
| GitHub Actions CI/CD | Workflows ready |
| ArgoCD App-of-Apps | Manifests ready |
| Prometheus & Grafana | Configured |
| Fault injection & data collection | Scripts ready |
| ML training & prediction | Pipeline and benchmarks ready |
| MLflow experiment tracking | Integrated in training code |
| FastAPI RCA API | In progress; Pydantic schemas available |

Per-directory README files serve as operational guides; some sections may describe upcoming phases or planned extensions.

## Resource Cleanup

```bash
kubectl delete -f argocd/apps/microservices-dev.yaml --ignore-not-found
kubectl delete namespace microservices monitoring ml-stack argocd --ignore-not-found

cd terraform
terraform destroy
```

> ⚠️ EKS, EC2 node groups, and NAT Gateways incur ongoing AWS charges. Clean up resources after finishing your demo and monitor AWS Budgets before running Terraform.
