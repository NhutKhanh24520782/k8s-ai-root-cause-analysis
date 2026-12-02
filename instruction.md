# End-to-End Deployment & CI/CD GitOps Guide

Tài liệu hướng dẫn toàn diện quy trình khởi tạo và vận hành hệ thống từ hạ tầng **Terraform**, quy trình **CI/CD bằng GitHub Actions** đến triển khai tự động **GitOps qua ArgoCD** trên Amazon EKS.

---

## Kiến trúc tổng quan

```
Terraform Apply
    ↓
EKS Cluster + ECR Repos + VPC
    ↓
kubectl config → Namespaces → Secrets
    ↓
Docker Build → ECR Push
    ↓
PostgreSQL (StatefulSet) → Microservices → kube-prometheus-stack
    ↓
Smoke Tests
```

---

## 2. Quy trình triển khai chi tiết từng bước

### Bước 1 — Khởi tạo hạ tầng AWS bằng Terraform

1. **Khởi tạo S3 Remote State & DynamoDB Lock** (nếu chưa có):
   ```bash
   cd terraform/bootstrap
   terraform init
   terraform apply -auto-approve
   cd ../
   ```

2. **Provision VPC, EKS Cluster, ECR & IAM Roles**:
   ```bash
   terraform init
   terraform plan -out=tfplan
   terraform apply tfplan
   ```

---

### Bước 2 — Cấu hình `kubectl` & EBS CSI Driver

1. **Cập nhật kubeconfig local**:
   ```bash
   aws eks update-kubeconfig --region ap-southeast-1 --name ai-rca-dev-cluster

   # Kiểm tra các node đã ở trạng thái Ready
   kubectl get nodes
   ```

2. **Cài đặt AWS EBS CSI Driver Add-on** (cần thiết cho PVC của database):
   ```bash
   aws eks create-addon \
     --cluster-name ai-rca-dev-cluster \
     --addon-name aws-ebs-csi-driver \
     --region ap-southeast-1

   # Kiểm tra StorageClass
   kubectl get sc
   ```

---

### Bước 3 — Tạo Namespaces & Secrets (Bắt buộc trước khi chạy App)

> ⚠️ **Lưu ý quan trọng về Secret trong GitOps:**  
> Mật khẩu và thông tin đăng nhập database **không được commit lên Git**. Do đó, bạn phải tạo Secret trực tiếp trên cluster một lần lúc bootstrap hoặc thông qua Secret Manager.

1. **Tạo Namespaces**:
   ```bash
   kubectl apply -f kubernetes/base/namespaces.yaml
   # Kiểm tra:
   kubectl get namespaces | grep -E "microservices|monitoring|ml-stack"
   ```

2. **Tạo Secrets cho Database & Microservices**:
   ```bash
   # Secret cho Order Service & Order DB
   kubectl create secret generic order-db-secret \
     --namespace microservices \
     --from-literal=POSTGRES_HOST=order-db \
     --from-literal=POSTGRES_PORT=5432 \
     --from-literal=POSTGRES_DB=orders_db \
     --from-literal=POSTGRES_USER=order_user \
     --from-literal=POSTGRES_PASSWORD=order_password_123

   # Secret cho Payment Service & Payment DB
   kubectl create secret generic payment-db-secret \
     --namespace microservices \
     --from-literal=POSTGRES_HOST=payment-db \
     --from-literal=POSTGRES_PORT=5432 \
     --from-literal=POSTGRES_DB=payment_db \
     --from-literal=POSTGRES_USER=payment_user \
     --from-literal=POSTGRES_PASSWORD=payment_password_123

   # Kiểm tra lại Secret:
   kubectl get secrets -n microservices
   ```

---

### Bước 4 — Triển khai PostgreSQL StatefulSets

Microservices phụ thuộc vào database để vượt qua kiểm tra Readiness Probe (`/health`). Hãy deploy database trước:

```bash
# Lấy ECR registry URL từ terraform output
ECR_REGISTRY=$(terraform -chdir=terraform output -json ecr_repository_urls \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(list(d.values())[0].split('/')[0])")

echo "ECR: $ECR_REGISTRY"
# Ví dụ: 274118253913.dkr.ecr.ap-southeast-1.amazonaws.com

# Login Docker vào ECR
aws ecr get-login-password --region ap-southeast-1 \
  | docker login --username AWS --password-stdin $ECR_REGISTRY

# Build và push từng service
for svc in api-gateway order-service payment-service; do
  docker build -t $ECR_REGISTRY/$svc:1.0.0 microservices/services/$svc/
  docker push $ECR_REGISTRY/$svc:1.0.0
  echo "✅ Pushed $svc"
done
```

### Bước 5 — Deploy PostgreSQL StatefulSets
```bash
kubectl apply -f kubernetes/postgres/order_db/
kubectl apply -f kubernetes/postgres/payment_db/

# Chờ cả 2 database đạt trạng thái Ready (khoảng 1-2 phút)
kubectl wait --for=condition=ready pod/order-db-0 -n microservices --timeout=120s
kubectl wait --for=condition=ready pod/payment-db-0 -n microservices --timeout=120s

# Kiểm tra Pods & PVC:
kubectl get statefulset,pvc,svc -n microservices
```

---

### Bước 5 — Cài đặt và cấu hình ArgoCD (GitOps Engine)

1. **Cài đặt ArgoCD vào EKS Cluster**:
   ```bash
   kubectl create namespace argocd
   kubectl apply -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

   # Chờ các pod ArgoCD sẵn sàng:
   kubectl wait --for=condition=ready pod -l app.kubernetes.io/name=argocd-server -n argocd --timeout=180s
   ```

2. **Lấy mật khẩu đăng nhập ArgoCD UI**:
   - Trên Linux / macOS / Git Bash:
     ```bash
     kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 --decode
     ```
   - Trên Windows PowerShell:
     ```powershell
     kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | %{ [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($_)) }
     ```

3. **Mở giao diện ArgoCD UI**:
   ```bash
   kubectl port-forward svc/argocd-server -n argocd 8080:443
   # Truy cập: https://localhost:8080 (User: admin)
   ```

4. **Triển khai ArgoCD Application**:
   ```bash
   # Triển khai môi trường dev (trỏ vào kubernetes/overlays/dev)
   kubectl apply -f argocd/apps/microservices-dev.yaml

   # (Tùy chọn) Hoặc triển khai toàn bộ qua App-of-Apps:
   # kubectl apply -f argocd/apps/app-of-apps.yaml
   ```

---

### Bước 6 — Quy trình CI: Đóng gói & Đẩy Image lên ECR

Khi có thay đổi code và sẵn sàng release:

1. **Tạo và đẩy Git Tag định dạng SemVer (`v*.*.*`)**:
   ```bash
   # Ví dụ release v1.0.12
   git tag v1.0.12
   git push origin v1.0.12
   ```

2. **GitHub Actions (`ci.yml`) sẽ tự động**:
   - Chạy Unit tests & linter.
   - Build Docker images cho các services (`api-gateway`, `order-service`, `payment-service`).
   - Đẩy images lên Amazon ECR với tag chính xác `v1.0.12`.
   - Tạo GitHub Release tự động.

---

### Bước 7 — Quy trình CD: Phê duyệt & Cập nhật Kustomize Overlay

Để đưa phiên bản mới vào môi trường cụ thể (`dev`, `staging`, hoặc `prod`):

1. Vào GitHub Repository $\rightarrow$ chọn tab **Actions**.
2. Chọn workflow **CD Release Approval & Promote** (`cd-approve.yml`).
3. Nhấp vào **Run workflow**:
   - **Target Environment**: chọn `dev` (hoặc `staging`, `prod`).
   - **Release Image Tag**: nhập `v1.0.12` (bắt buộc đúng định dạng `v*.*.*`).
4. **Workflow sẽ tự động thực hiện**:
   - Kiểm tra tag `v1.0.12` đã tồn tại trên Amazon ECR chưa.
   - Cập nhật trường `newTag: v1.0.12` trong file [kubernetes/overlays/dev/kustomization.yaml](file:///d:/new-devops/k8s-ai-root-cause-analysis/kubernetes/overlays/dev/kustomization.yaml).
   - Chạy `kubectl kustomize` kiểm tra tính hợp lệ.
   - Tự động tạo commit và push lên Git với `[skip ci]`.

---

### Bước 8 — ArgoCD Tự động Đồng bộ (Reconcile) & Kiểm tra

1. ArgoCD tự động phát hiện commit mới trên Git.
2. ArgoCD tiến hành Rolling Update các Deployment tương ứng với tag mới.
3. Kiểm tra trạng thái Pods trong cluster:
   ```bash
   kubectl get pods -n microservices -w
   ```
4. Khi quá trình hoàn tất:
   - Các pods `api-gateway`, `order-service`, `payment-service` đều ở trạng thái `Running (1/1)`.
   - Trên ArgoCD UI: Ứng dụng báo **Synced** và **Healthy**.

---

### Bước 9 — Cài đặt Monitoring (Prometheus & Grafana)

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update

helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring --create-namespace \
  --values monitoring/helm-values/kube-prometheus-stack-values.yaml \
  --wait --timeout 5m

# Kiểm tra pods monitoring:
kubectl get pods -n monitoring
```

---

## 3. Xử lý sự cố thường gặp (Troubleshooting)

### Lỗi 1: `CreateContainerConfigError: secret "order-db-secret" not found`
- **Nguyên nhân**: Pod `order-service` cần các biến môi trường từ `order-db-secret` nhưng Secret này chưa được tạo trong namespace `microservices`.
- **Khắc phục**: Chạy lệnh tạo Secret ở **Bước 3.2**. Pod sẽ tự động nhận Secret và chuyển sang trạng thái `Running`.

### Lỗi 2: `Readiness probe failed: connect: connection refused (port 8001 / 8002)`
- **Nguyên nhân**: `order-service` hoặc `payment-service` không thể kết nối tới cơ sở dữ liệu `order-db` hoặc `payment-db` qua DNS nội bộ `5432`.
- **Khắc phục**: Kiểm tra database đã chạy chưa:
  ```bash
  kubectl get pods -n microservices | grep db
  ```
  Nếu chưa, chạy lại lệnh apply database ở **Bước 4**.

### Lỗi 3: `ImagePullBackOff` hoặc `ErrImagePull`
- **Nguyên nhân**:
  - Image tag trong Kustomize overlay không tồn tại trên Amazon ECR.
  - Node group của EKS thiếu quyền IAM `AmazonEC2ContainerRegistryReadOnly` để pull image từ ECR.
- **Khắc phục**:
  - Kiểm tra các image tags trên ECR:
    ```bash
    aws ecr describe-images --repository-name order-service --region ap-southeast-1
    ```
  - Kiểm tra xem đã kích hoạt workflow CI cho tag đó chưa (Bước 6).

---

## 4. Kiểm thử hệ thống sau khi triển khai (Smoke Tests)

```bash
# 1. Port-forward API Gateway
kubectl port-forward -n microservices svc/api-gateway 8000:8000

# 2. Kiểm tra Health Check
curl http://localhost:8000/health

# 3. Tạo đơn hàng mẫu
curl -X POST http://localhost:8000/orders \
  -H "Content-Type: application/json" \
  -d '{"item_name":"Laptop Gaming","quantity":1}'

# 4. Kiểm tra danh sách đơn hàng
curl http://localhost:8000/orders
```

---

## Quy trình Chạy Fault Injection, Thu thập Data & Train Model ML (Thành viên 3 — Đình Tân)

Phần này hướng dẫn các thành viên trong nhóm (hoặc người kiểm thử) chạy và kiểm tra toàn bộ pipeline của **Thành viên 3 (Phase A3 & Phase B1)**: từ **Bơm lỗi (Fault Injection)**, **Thu thập dữ liệu Prometheus**, **Feature Engineering**, đến **Huấn luyện mô hình ML (MLflow tracking)** và **Kiểm tra suy luận (Inference test)**.

### 1. Chuẩn bị môi trường Python

Cài đặt các thư viện cần thiết cho phần Machine Learning:
```bash
pip install -r ml/requirements.txt
```
*(Yêu cầu Python >= 3.10. Gồm: `scikit-learn`, `pandas`, `numpy`, `joblib`, `mlflow-skinny`, `pydantic`, `skops`, `matplotlib`)*

---

### Cách 1: Kiểm thử nhanh không cần bật cluster EKS (Offline Synthetic Mode — Khuyến nghị)
>  **Phù hợp nhất để các bạn trong nhóm test nhanh code ML trên máy cá nhân mà không tốn chi phí AWS EKS.**

#### Bước 1 — Tạo dataset chuẩn hóa:
```bash
python scripts/data_collection/generate_synthetic_data.py --samples 900 --output ml/data/dataset_cleaned.csv
```
*Tạo 900 mẫu metrics theo 36 chu kỳ (`run_id`), đầy đủ 6 nhãn sự cố theo đúng phân phối Prometheus thực tế.*

#### Bước 2 — Huấn luyện mô hình (Feature Engineering + Group Split + MLflow):
```bash
python ml/src/train.py
```
*Script sẽ tự động:*
1. Tính toán 5 derived features: `gw_to_order_latency_ratio`, `error_cascade_score`, `order_cpu_spike`, `payment_mem_growth_rate`, `db_latency_vs_order_latency`.
2. Chia tập Train/Test theo `run_id` (tránh rò rỉ dữ liệu).
3. Huấn luyện 3 mô hình: Baseline (Dummy), Random Forest, Gradient Boosting.
4. Log metrics, tham số và model vào MLflow (`./mlruns`).
5. Xuất model tối ưu ra `ml/models/rca_random_forest.joblib`, ma trận nhầm lẫn `ml/models/confusion_matrix.png`, và báo cáo `ml/models/evaluation_report.json` (Macro F1 đạt **~0.99**).

#### Bước 3 — Bật giao diện MLflow UI xem kết quả thực nghiệm:
```bash
mlflow ui --backend-store-uri ./mlruns --port 5000
```
*Mở trình duyệt truy cập: [http://localhost:5000](http://localhost:5000) để xem bảng so sánh các lần train, biểu đồ tham số, confusion matrix.*

#### Bước 4 — Kiểm thử hàm suy luận (Inference test) bàn giao cho Phase B2:
```bash
python ml/src/predict.py
```
*Script sẽ kiểm thử dự đoán trên 2 mẫu dữ liệu giả định và trả về kết quả JSON đúng chuẩn `rca-api/schemas.py`: nhãn chẩn đoán nguyên nhân gốc (`predicted_root_cause`), độ tin cậy (`confidence`), và top 2 khả năng cao nhất (`top_2_predictions`).*

---

### Cách 2: Chạy trực tiếp trên Live EKS Cluster (Live EKS + Prometheus)
>  **Sử dụng khi cụm EKS đang chạy và đã triển khai microservices + kube-prometheus-stack.**

#### Bước 1 — Port-forward Prometheus về máy local:
```bash
kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090
```

#### Bước 2 — Bơm lỗi vào cụm (Fault Injection):
Có 2 lựa chọn:

* **Lựa chọn A — Bơm lỗi tự động toàn bộ chu kỳ (Khuyến nghị để lấy dataset đầy đủ):**
  ```bash
  # Tự động lần lượt chạy: normal → cpu_stress → memory_leak → db_slowness → payment_failure → network_latency
  python scripts/fault_injection/run_collection_cycle.py --cycles 2 --step-duration 180
  ```

* **Lựa chọn B — Bơm từng lỗi cụ thể để test riêng lẻ:**
  * **CPU Stress (Order Service):**
    ```bash
    python scripts/fault_injection/inject_cpu_stress.py --duration 120
    # Hoặc qua shell script:
    bash scripts/fault_injection/inject_cpu_stress.sh 120
    ```
  * **Payment Service Failure (500 Error):**
    ```bash
    python scripts/fault_injection/inject_payment_failure.py --duration 120 --rate 0.8
    ```
  * **Database Slowness (Trì hoãn query):**
    ```bash
    python scripts/fault_injection/inject_db_slowness.py --delay 3.0 --duration 120
    ```
  * **Memory Leak:**
    ```bash
    python scripts/fault_injection/inject_memory_leak.py --duration 120
    ```
  * **Network Latency:**
    ```bash
    python scripts/fault_injection/inject_network_latency.py --latency 200ms --duration 120
    # Hoặc:
    bash scripts/fault_injection/inject_network_latency.sh 200ms 120
    ```

#### Bước 3 — Thu thập metrics từ Prometheus:
```bash
# Thu thập metrics với rate(...[2m]) tránh jitter
python scripts/data_collection/collect_metrics.py \
  --prom-url http://localhost:9090 \
  --output ml/data/dataset_raw.csv \
  --window 60m \
  --step 15s
```

#### Bước 4 — Làm sạch & Export dataset chuẩn:
```bash
python scripts/data_collection/export_dataset.py \
  --input ml/data/dataset_raw.csv \
  --output ml/data/dataset_cleaned.csv
```
*(Tùy chọn tải lên S3: `python scripts/data_collection/upload_to_s3.py --bucket <S3_BUCKET_NAME> --file ml/data/dataset_cleaned.csv`)*

#### Bước 5 — Huấn luyện và cập nhật mô hình:
```bash
python ml/src/train.py
```

---

### 3. Cấu trúc tài nguyên bàn giao cho Phase B2 (Phước Thọ — FastAPI)

Các thành viên phụ trách Phase B2 có thể tích hợp trực tiếp dựa trên các artifacts đã chuẩn bị sẵn:
1. **Model đã huấn luyện:** `ml/models/rca_random_forest.joblib`
2. **Hàm suy luận chuẩn:** `ml/src/predict.py` (`predict_root_cause(metrics_dict)`)
3. **Pydantic Schemas:** `rca-api/schemas.py` (`RCARequest`, `RCAResponse`, `TopPrediction`)
4. **Tài liệu bàn giao chi tiết:** `docs/handover_b1_to_b2.md`

---

## 5. Dọn dẹp tài nguyên (Teardown)

Khi không sử dụng, hủy tài nguyên AWS để tránh phát sinh chi phí duy trì:

```bash
# 1. Xóa các applications và namespaces trên K8s
kubectl delete -f argocd/apps/microservices-dev.yaml --ignore-not-found
kubectl delete namespace microservices monitoring ml-stack argocd --ignore-not-found

# 2. Hủy toàn bộ hạ tầng AWS qua Terraform
cd terraform
terraform destroy -auto-approve
```

> ⚠️ **Chi phí:** EKS cluster + NAT Gateway + EC2 nodes tốn ~$5–10/ngày. Nhớ `terraform destroy` sau khi test xong!
