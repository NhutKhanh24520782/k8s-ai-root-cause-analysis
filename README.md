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
└── docs/                     Evaluation results and handover specifications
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

The `ci.yml` workflow validates Python sources, builds the Docker Compose stack, pushes SemVer-tagged images to ECR, and creates a GitHub Release. The compose stack defines 12 image names, including `shopping-assistant-service`; the EKS base currently does not enable that service.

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
