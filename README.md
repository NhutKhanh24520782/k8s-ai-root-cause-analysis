# AI-Powered Root Cause Analysis for Kubernetes Microservices

Hệ thống mẫu AIOps sử dụng telemetry của Kubernetes để phát hiện lỗi, thu thập dữ liệu sự cố và dự đoán nguyên nhân gốc bằng Machine Learning. Dự án chạy trên Amazon EKS, kết hợp Terraform, Prometheus, Grafana, GitHub Actions, ArgoCD và Kustomize.

## Mục lục

- [Tính năng chính](#tính-năng-chính)
- [Kiến trúc](#kiến-trúc)
- [Cấu trúc repository](#cấu-trúc-repository)
- [Chuẩn bị môi trường](#chuẩn-bị-môi-trường)
- [Triển khai cơ sở hạ tầng](#triển-khai-cơ-sở-hạ-tầng)
- [Triển khai ứng dụng](#triển-khai-ứng-dụng)
- [Pipeline CI/CD GitOps](#pipeline-cicd-gitops)
- [Thu thập dữ liệu và huấn luyện ML](#thu-thập-dữ-liệu-và-huấn-luyện-ml)
- [Giám sát](#giám-sát)
- [Kiểm tra hệ thống](#kiểm-tra-hệ-thống)
- [Trạng thái triển khai](#trạng-thái-triển-khai)
- [Dọn dẹp tài nguyên](#dọn-dẹp-tài-nguyên)

## Tính năng chính

- Microservices minh họa dựa trên Online Boutique (`frontend`, `checkout-service`, `product-catalog-service`, `cart-service`, `payment-service`, `currency-service`, `shipping-service`, `email-service`, `recommendation-service`, `ad-service`, `load-generator`, cùng manifest dự phòng cho `shopping-assistant-service`).
- `redis-cart` lưu trạng thái giỏ hàng cho `cart-service` (thay thế PostgreSQL legacy).
- Quan sát bằng Prometheus và Grafana.
- Bơm lỗi có kiểm soát: CPU stress, memory leak, database slowness, payment failure và network latency.
- Thu thập telemetry và tạo dataset có `run_id` để tránh rò rỉ dữ liệu thời gian.
- Feature Engineering và huấn luyện mô hình với scikit-learn cùng MLflow.
- Phân loại 6 trạng thái:
  `normal`, `cpu_stress`, `payment_failure`, `db_slowness`, `memory_leak`, `network_latency`.
- Cấu hình môi trường `dev`, `staging` và `prod` bằng Kustomize.
- CI/CD theo GitOps: GitHub Actions build/push image, ArgoCD đồng bộ manifest.

## Kiến trúc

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

Luồng vận hành chính:

1. Terraform cung cấp VPC, EKS, node group, ECR và IAM.
2. GitHub Actions build và push image với tag SemVer.
3. Workflow promotion xác nhận tag tồn tại trong ECR, sau đó cập nhật manifest Kustomize.
4. ArgoCD phát hiện thay đổi trong Git và đồng bộ workload lên EKS.
5. Prometheus thu thập metrics; fault injection tạo các nhãn dữ liệu huấn luyện.
6. Mô hình ML dự đoán nguyên nhân gốc từ snapshot observability.

## Cấu trúc repository

```text
.
├── .github/workflows/        CI và promotion workflow
├── argocd/                   ArgoCD install và Application/App-of-Apps
├── kubernetes/
│   ├── base/                 Manifest Kustomize dùng chung cho microservices & redis-cart
│   ├── overlays/             Cấu hình dev, staging, prod
│   ├── postgres/             PostgreSQL legacy (không dùng cho Online Boutique)
│   └── microservices/        Manifest legacy/triển khai thủ công
├── microservices/
│   ├── services/             Mã nguồn 12 microservices (Online Boutique)
│   └── docker-compose*.yml   Build và chạy local bằng Docker Compose
├── terraform/                VPC, EKS, ECR, IAM và bootstrap state
├── monitoring/               Prometheus, Grafana và Helm values
├── ml/                       Dataset, notebook, feature engineering và training
├── rca-api/                  Pydantic schema và tài liệu dự kiến cho API
├── scripts/
│   ├── fault_injection/      Sinh lỗi trên workload
│   └── data_collection/      Thu thập, làm sạch và tạo dataset
└── docs/                     Evaluation và biên bản bàn giao
```

## Chuẩn bị môi trường

| Công cụ | Phiên bản khuyến nghị |
|---|---|
| AWS CLI | v2 |
| Terraform | >= 1.10 |
| kubectl | Tương thích Kubernetes/EKS |
| Helm | >= 3.14 |
| Docker | Phiên bản ổn định |
| Python | >= 3.11 |
| Git | Phiên bản mới |

Xác thực AWS CLI trước khi tạo hạ tầng:

```bash
aws configure
aws sts get-caller-identity
```

Cài dependencies cho ML:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r ml/requirements.txt
```

## Triển khai cơ sở hạ tầng

Khởi tạo remote state trước:

```bash
cd terraform/bootstrap
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply
cd ../..
```

Cập nhật S3 bucket trong `terraform/backend.tf`, sau đó khởi tạo và áp dụng hạ tầng:

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform fmt
terraform validate
terraform plan
terraform apply
```

Cấu hình `kubectl` bằng output `kubeconfig_command` hoặc lệnh tương tự:

```bash
aws eks update-kubeconfig \
  --region ap-southeast-1 \
  --name ai-rca-dev-cluster

kubectl get nodes
```

Chi tiết cấu hình và chi phí AWS nằm trong [terraform/README.md](terraform/README.md).

## Triển khai ứng dụng

Triển khai namespace, `redis-cart` và toàn bộ microservices bằng Kustomize:

```bash
kubectl apply -f kubernetes/base/namespaces.yaml
kubectl apply -k kubernetes/overlays/dev
```

> Lưu ý: `shopping-assistant-service` hiện được comment trong `kustomization.yaml` vì phụ thuộc GCP AlloyDB và Secret Manager (`ENABLE_ASSISTANT` mặc định tắt trên EKS).

Kiểm tra tài nguyên:

```bash
kubectl get pods,svc -n microservices
kubectl rollout status deployment/frontend -n microservices
kubectl rollout status deployment/checkout-service -n microservices
kubectl rollout status deployment/cart-service -n microservices
kubectl rollout status deployment/redis-cart -n microservices
```

## Pipeline CI/CD GitOps

### CI

Tạo release SemVer để build và push image lên ECR:

```bash
git tag v1.0.8
git push origin v1.0.8
```

Workflow `ci.yml` build 12 microservice images (`ad-service`, `cart-service`, `checkout-service`, `currency-service`, `email-service`, `frontend`, `load-generator`, `payment-service`, `product-catalog-service`, `recommendation-service`, `shipping-service`, `shopping-assistant-service`) lên ECR, sau đó tạo GitHub Release.

### Promotion/CD

Trên GitHub, chạy workflow **CD — Approve & Promote (Dispatch)**:

- Chọn service hoặc `all`.
- Chọn môi trường `dev`, `staging` hoặc `prod`.
- Nhập release tag như `v1.0.8`.
- Xác nhận checkbox promotion.

Workflow `cd-approve.yml` kiểm tra tag trong ECR, cập nhật `kustomization.yaml`, commit manifest với `[skip ci]` và để ArgoCD đồng bộ.

Cài ArgoCD:

```bash
kubectl create namespace argocd
kubectl apply -n argocd \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

kubectl apply -f argocd/apps/app-of-apps.yaml
```

Chi tiết cách vận hành, self-healing và rollback nằm trong [argocd/README.md](argocd/README.md).

## Thu thập dữ liệu và huấn luyện ML

Chạy thử pipeline hoàn toàn offline bằng synthetic dataset:

```bash
python scripts/data_collection/generate_synthetic_data.py \
  --samples 900 \
  --output ml/data/dataset_cleaned.csv

python ml/src/train.py \
  --data ml/data/dataset_cleaned.csv \
  --model all

python ml/src/predict.py --sample
```

Trường hợp đã có cụm EKS và Prometheus:

```bash
kubectl port-forward -n monitoring \
  svc/kube-prometheus-stack-prometheus 9090:9090
```

Bơm một chuỗi incident:

```bash
python scripts/fault_injection/run_collection_cycle.py \
  --cycles 2 \
  --step-duration 180
```

Thu thập và làm sạch metrics:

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

Mở MLflow UI:

```bash
mlflow ui --backend-store-uri ./mlruns --port 5000
```

Kết quả đánh giá hiện được ghi trong [docs/evaluation_results.md](docs/evaluation_results.md), trong khi [docs/handover_b1_to_b2.md](docs/handover_b1_to_b2.md) mô tả contract giữa ML pipeline và RCA API.

## Giám sát

Cài kube-prometheus-stack:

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

Truy cập Grafana:

```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
```

Cấu hình Prometheus và dashboard nằm trong [monitoring/](monitoring/).

## Kiểm tra hệ thống

Port-forward `frontend`:

```bash
kubectl port-forward -n microservices svc/frontend 8080:8080
```

Chạy smoke test:

```bash
curl http://localhost:8080/_healthz
curl -I http://localhost:8080/
```

Sau đó mở trình duyệt tại `http://localhost:8080` để kiểm tra giao diện Online Boutique (và `load-generator` tự động sinh traffic nền).

Kiểm tra trạng thái monitoring và ArgoCD:

```bash
kubectl get pods -n monitoring
kubectl get applications -n argocd
kubectl get pods,svc -n microservices
```

## Trạng thái triển khai

| Thành phần | Trạng thái |
|---|---|
| AWS VPC và EKS bằng Terraform | Đã có cấu hình |
| ECR repositories | Đã có cấu hình |
| Microservices (Online Boutique) và Redis | Đã có manifest và mã nguồn |
| Kustomize base/overlays | Đã triển khai |
| GitHub Actions CI/CD | Đã có workflow |
| ArgoCD App-of-Apps | Đã có manifest |
| Prometheus và Grafana | Đã có cấu hình |
| Fault injection và data collection | Đã có script |
| ML training và prediction | Đã có pipeline và tài liệu benchmark |
| MLflow experiment tracking | Đã tích hợp trong training code |
| RCA API FastAPI | Đang phát triển; hiện có Pydantic schemas |

Các README ở từng thư mục cần được xem là tài liệu vận hành; một số phần có thể mô tả hướng phát triển hoặc kế hoạch tiếp theo.

## Dọn dẹp tài nguyên

```bash
kubectl delete -f argocd/apps/microservices-dev.yaml --ignore-not-found
kubectl delete namespace microservices monitoring ml-stack argocd --ignore-not-found

cd terraform
terraform destroy
```

> ⚠️ EKS, EC2 node group và NAT Gateway có thể phát sinh chi phí liên tục. Khuyến nghị dọn dẹp tài nguyên sau khi hoàn thành demo và kiểm tra AWS Budget trước khi chạy Terraform.
