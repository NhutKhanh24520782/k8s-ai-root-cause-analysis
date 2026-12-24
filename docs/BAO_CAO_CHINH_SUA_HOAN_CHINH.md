# Bản Rà Soát & Nội Dung Chỉnh Sử­a Hoàn Chỉnh Cho Báo Cáo Đồ Án (35 Trang)

Tài liệu này đối chiếu toàn bộ 35 trang PDF **Báo cáo Đồ án Môn học NT548.R12 — AI-Powered Root Cause Analysis for Kubernetes Microservices** với mã nguồn và kết quả thực nghiệm thực tế trên cụm Amazon EKS của repository `k8s-ai-root-cause-analysis`.

- **Phần I:** Bảng kiểm toán đầy đủ các mục đang bị bỏ trống, các thông tin không khớp với project và lỗi đánh số/chính tả theo từng trang.
- **Phần II:** Nội dung văn bản và bảng biểu hoàn chỉnh (chuẩn văn phong báo cáo đồ án UIT) để bạn **copy–paste thay thế trực tiếp** vào file Word / Google Docs của báo cáo.

---

## PHẦN I — TỔNG HỢP CÁC ĐIỂM CÒN THIẾU & KHÔNG KHỚP THEO TỪNG TRANG

### 1. Bốn mục đang bị bỏ trống hoàn toàn trong báo cáo PDF
1. **Trang 1 (Bìa — Bảng nhóm thực hiện):** Mới có tên trưởng nhóm (`Lâm Mai Hồ Nhựt Khánh - 24520782`), còn 2 dòng thành viên để trống.
2. **Trang 15 — Mục `2.5.8. Bộ dữ liệu sử dụng`:** Có tiêu đề nhưng **trống hoàn toàn nội dung**.
3. **Trang 21 — Mục `3.7. Thiết kế các kịch bản sự cố mô phỏng`:** Có tiêu đề nhưng **trống hoàn toàn nội dung** (kéo theo nhảy số từ `Bảng 3.3` sang `Bảng 3.6`).
4. **Trang 24 — Mục `4.3.2. Áp dụng Prometheus Alert Rules và Dashboard Grafana`:** Có tiêu đề nhưng **trống hoàn toàn nội dung**.

### 2. Năm nhóm nội dung không khớp với mã nguồn thực tế của project
1. **Trạng thái `rca-api` và luồng `Alertmanager → RCA API → Slack` (Trang 6, 7, 10, 14, 16, 18, 20, 21, 29, 32–34):**
   - **Báo cáo hiện ghi:** *"Ngoài phạm vi hiện thực"*, *"Alertmanager chưa cấu hình receiver"*, *"RCA API nằm ở namespace `ml-stack` cổng `8080`, đang bị comment trong Kustomize"*, *"dùng `scripts/aiops_slack_bridge.py` ở chế độ mô phỏng"*.
   - **Thực tế trong project:** `rca-api/` (`main.py`, `inference.py`, `schemas.py`, `Dockerfile`, `requirements.txt`, `tests/test_api.py`) đã hiện thực đầy đủ và chạy thật ở cổng **`8000`** ngay trong namespace `microservices-dev` (cùng overlay `staging`, `prod`), không dùng namespace `ml-stack` và đã xóa `aiops_slack_bridge.py`. Alertmanager đã cấu hình đầy đủ 3 receiver (`rca-webhook`, `application-slack`, `infrastructure-slack`) và kiểm chứng E2E gửi thẻ chẩn đoán Block Kit lên Slack đạt `7/7` (`HTTP 200`).
2. **Mô hình ML, bộ dữ liệu và hợp đồng API (Trang 6, 15, 16, 17, 20, 21, 27–31):**
   - **Báo cáo hiện ghi:** Lẫn lộn giữa hai phiên bản cũ — Trang 15 ghi XGBoost `multi:softprob` 6 lớp, còn Chương 4–5 lại ghi `train.py` / `predict.py` / `feature_engineering.py` (Random Forest & HistGradientBoosting trên 900 mẫu mô phỏng của 3 service cũ `api-gateway`, `order-service`, `payment-service` + PostgreSQL, schema `MetricSnapshotRequest` 15 chỉ số).
   - **Thực tế trong project:** Thư mục `ml/src/` hiện gồm `rcaeval_loader.py`, `train_xgboost.py`, `predict_xgboost.py`, `evaluate_model.py`, `package_model.py`. Mô hình triển khai thực tế (`ml/models/xgboost/`) là **XGBoost phân loại nhị phân (`binary:logistic`: `0 = normal`, `1 = fault`) với 43 đặc trưng độc lập tên dịch vụ (service-agnostic)** kết hợp **thuật toán xếp hạng `rank_anomalous_services` theo z-score** để định vị Top-3 dịch vụ nghi ngờ gốc (`suspected_services`). Mô hình được huấn luyện chéo hệ thống (**cross-system**) trên tập dữ liệu chuẩn quốc tế **`phamquiluan/RCAEval`** (`Train Ticket + Sock Shop`: 430 cases, `459.158` mẫu) và kiểm thử độc lập trên **`Online Boutique`** (`215` cases, `386.940` mẫu, đạt **Accuracy 93,49%, F1 93,40%**; đánh giá lặp 10 lần đạt **Accuracy 93,79% ± 0,57%, F1 93,60% ± 0,55%**). Schema thật trong `rca-api/schemas.py` là `PredictRequest` (cửa sổ chuỗi thời gian `samples` + `baseline_samples`), `PredictResponse` và `AlertmanagerPayload`.
3. **Kịch bản tiêm lỗi & kiểm thử E2E (Trang 26–27):**
   - **Báo cáo hiện ghi:** Dùng các script cũ đã xóa (`inject_cpu_stress.py`, `inject_db_slowness.py`...) tiêm cờ `SIMULATE_*` bằng `kubectl set env` vào `order-service` và `api-gateway`.
   - **Thực tế trong project:** Dùng `scripts/fault_injection/eks_inject_fault.py` và `run_aiops_e2e.py` tiêm lỗi trực tiếp ở tầng hạ tầng Kubernetes (đốt CPU, cấp phát RAM trong pod, scale replicas về 0 kèm tạm dừng Argo CD `selfHeal`, làm nghẽn CPU `redis-cart`, tạo trễ gói tin `tc netem delay 2200ms` trên `frontend`) áp dụng được cho mọi microservice Online Boutique mà không cần sửa code ứng dụng.
4. **Thông số Terraform, ECR, Kubernetes & CI/CD (Trang 6, 7, 8, 10, 22, 23, 24, 25, 30):**
   - **Số ECR repositories:** Trong `terraform/main.tf` là **13 repositories** (11 dịch vụ Online Boutique + `shopping-assistant-service` + **`rca-api`**), không phải 12.
   - **Node group mặc định trong `terraform/variables.tf`:** Giá trị mặc định thật là **`desired = 3, min = 1, max = 4`** (báo cáo ghi nhầm `desired = 2, min = 1, max = 3`). Trong `terraform.tfvars.example` là `desired = 6, min = 4, max = 8`, Kubernetes `1.32`.
   - **Manifest cũ đã xóa:** Trang 10 còn nhắc `kubernetes/postgres/`, Trang 33 còn nhắc `kubernetes/microservices/` — cả hai thư mục này đã được dọn sạch khỏi repo.
   - **CI workflow (`ci.yml`):** Job `validate` kiểm tra cú pháp Python cho cả `microservices/services` **và `rca-api`**; bản GitHub Release liệt kê 12 image ECR (gồm cả `rca-api`). Lệnh cài Argo CD dùng bản cố định `v3.6.6` kèm `--server-side --force-conflicts`; Helm `kube-prometheus-stack` dùng `--version 96.3.0`.
5. **Lỗi chính tả & đánh số Bảng/Hình:**
   - **Chính tả:** Trang 2 `thực tiễn.Mặc dù` → `thực tiễn. Mặc dù`; Mục lục (Trang 4) & Trang 22 `4.2.1. Khởi tạo Remote State Backen` → `4.2.1. Khởi tạo Remote State Backend`; Trang 15 dẫn nhầm *"Bảng 2.1 so sánh ba họ mô hình cây"* (Bảng 2.1 ở Trang 8 là bảng dịch vụ AWS).
   - **Đánh số:** Trang 22 mục `4.1` đánh số danh sách là `5, 6, 7, 8` thay vì `1, 2, 3, 4`. Toàn bộ bảng/hình ở Chương 4 đang bị đánh đầu số `3.x` (`Bảng 3.1`, `Bảng 3.3`, `Hình 3.1`, `Bảng 3.4`, `Bảng 3.5`, `Hình 3.2`) thay vì `Bảng 4.x` / `Hình 4.x`; toàn bộ bảng/hình ở Chương 5 đang bị đánh đầu số `4.x` (`Bảng 4.1`, `Hình 4.1`, `Bảng 4.2`) thay vì `Bảng 5.x` / `Hình 5.x`.

---

## PHẦN II — NỘI DUNG CHUẨN ĐỂ THAY THẾ / BỔ SUNG VÀO BÁO CÁO

---

### CHƯƠNG 1. GIỚI THIỆU ĐỀ TÀI

#### 1. Cập nhật Mục `1.2. Mục tiêu đề tài` (Ý 4 & Ý 5, Trang 6)
> 4. Xây dựng bộ kịch bản tiêm lỗi tầng hạ tầng (`scripts/fault_injection/eks_inject_fault.py`, `run_aiops_e2e.py`) tác động trực tiếp lên các dịch vụ Online Boutique trên EKS cho các nhóm sự cố: `normal`, `cpu_stress`, `memory_leak`, `payment_failure` (mất khả dụng dịch vụ), `db_slowness` (nghẽn tài nguyên `redis-cart`) và `network_latency` (`tc netem`).
> 5. Xây dựng pipeline huấn luyện mô hình **XGBoost** phân loại trạng thái sự cố (`normal` / `fault`) từ 43 đặc trưng chuỗi thời gian trên bộ dữ liệu chuẩn **RCAEval** theo phương pháp huấn luyện chéo hệ thống (cross-system), kết hợp thuật toán xếp hạng độ lệch chuẩn (`z-score`) để định vị Top-3 dịch vụ nghi ngờ gốc, triển khai thành dịch vụ **FastAPI RCA API** trên EKS và tự động gửi báo cáo chẩn đoán qua **Slack** khi Alertmanager phát cảnh báo.

#### 2. Thay thế Mục `1.3. Phạm vi và kiến trúc tổng thể` (Trang 6)
> - **Hạ tầng Cloud:** AWS Region `ap-southeast-1` (trải trên 2 AZ `ap-southeast-1a` và `ap-southeast-1b`), Amazon EKS (mặc định Kubernetes `1.31` trong `variables.tf`, cấu hình triển khai thực tế `1.32` trong `terraform.tfvars.example`), Managed Node Group dùng EC2 `t3.medium` (mặc định `desired = 3, min = 1, max = 4`; cấu hình đầy đủ `desired = 6, min = 4, max = 8`) và **13 kho chứa image trên Amazon ECR**.
> - **Ứng dụng mục tiêu:** Hệ thống thương mại điện tử **Online Boutique** gồm 11 microservices triển khai trên EKS (`frontend`, `checkout-service`, `product-catalog-service`, `cart-service`, `payment-service`, `currency-service`, `shipping-service`, `email-service`, `recommendation-service`, `ad-service`, `load-generator`) kết hợp `redis-cart` làm kho lưu giỏ hàng (riêng `shopping-assistant-service` có mã nguồn và ECR repository nhưng tắt trong Kustomize base vì phụ thuộc dịch vụ GCP bên ngoài).
> - **Phân hệ Giám sát eBPF & AIOps RCA khép kín:** Kết hợp **Grafana Beyla eBPF** (thu thập tự động HTTP/gRPC RED không sửa mã nguồn) với `kube-prometheus-stack` (Prometheus, Alertmanager, Grafana, `kube-state-metrics`, `node-exporter`) và `ServiceMonitor` của `rca-api`. Khi `PrometheusRule` phát hiện sự cố, Alertmanager kích hoạt webhook tới **FastAPI RCA API** (`rca-api`, cổng `8000`), truy vấn cửa sổ baseline động và sự cố từ Prometheus, chạy mô hình **XGBoost** cùng bộ định vị `z-score` và gửi thẻ chẩn đoán Block Kit về Slack.
> - **Quy trình DevSecOps CI/CD & Giới hạn phạm vi hiện tại:** Pipeline CI trên GitHub Actions thực thi song song 5 tác vụ kiểm tra (`Pytest & Kustomize`, `Checkov IaC`, `Trivy Filesystem`, `SonarQube SAST`, `Change Detection`) kết hợp build chọn lọc, quét `Trivy Image` và re-tag manifest trên ECR trước khi Argo CD đồng bộ. Luồng tự động hóa `Alertmanager → rca-api → Slack` hiện cấu hình định tuyến cho môi trường `dev` (`microservices-dev`).

*(Lưu ý cho **Hình 1.1 - Trang 7**: Đổi ô đầu tiên từ `12 repositories` thành `13 repositories`; đổi ô `Tầng 4 - AIOps / RCA` thành `Fault injection · 43 features · XGBoost + Z-Score`; đổi ô góc phải dưới từ `RCA API (kế hoạch) ...` nét đứt thành ô nét liền `RCA API (FastAPI :8000) → Truy vấn Prometheus → Dự đoán & gửi Slack`).*

---

### CHƯƠNG 2. CƠ SỞ LÝ THUYẾT

#### 1. Sửa nhỏ các mục `2.1.2`, `2.2.3` và `2.5.6` (Trang 8, 10, 14)
- **Bảng 2.1 (Trang 8 — dòng Amazon ECR):** Đổi `12 repository` thành **`13 repository`** (12 image ứng dụng Online Boutique + `rca-api`).
- **Mục 2.2.3 (Trang 10 — mục Namespace & Secret):**
  - Bỏ cụm `ml-stack dành cho RCA API dự kiến`; sửa thành: *"Namespace: cô lập tài nguyên theo môi trường (`microservices-dev`, `microservices-staging`, `microservices-prod` — nơi chạy cả Online Boutique và `rca-api`) và theo chức năng (`monitoring`, `argocd`)."*
  - Bỏ câu nhắc `kubernetes/postgres/` vì thư mục legacy này đã xóa khỏi dự án.
- **Mục 2.4.3 (Trang 12 — Các giai đoạn của CI/CD Pipeline):** Thay bằng 6 bước thực tế trong `.github/workflows/ci.yml` & `cd-approve.yml`:
  > 1. **Parallel Quality & DevSecOps Gate (Stage 1 — 5 jobs song song):** Khởi chạy đồng thời kiểm tra cú pháp Python + `28` bài test `pytest` + validate Kustomize (`dev/staging/prod`), quét IaC bằng **Checkov** (Terraform, Kubernetes, Dockerfile), quét lỗ hổng thư viện/secret bằng **Trivy FS**, phân tích tĩnh **SonarQube SAST** và phát hiện dịch vụ thay đổi (`detect-changes` trên 13 services).
  > 2. **PR Build & Image Scan (Pull Request):** Build song song các dịch vụ thay đổi (tận dụng GitHub Actions cache) và quét lỗ hổng image bằng **Trivy Container Scan** (`CRITICAL/HIGH`).
  > 3. **Selective Build, Push & Instant Re-tag (Tag `v*`):** Xác thực AWS qua OIDC; chạy song song nhánh build đa kiến trúc + quét Trivy + đẩy ECR cho các dịch vụ có thay đổi và nhánh **re-tag manifest trực tiếp trên ECR** (không cần build lại) cho các dịch vụ không đổi.
  > 4. **Release:** Tự động tạo GitHub Release kèm bảng tổng hợp 13 Image URI trên ECR.
  > 5. **Approve & Promote (`cd-approve.yml`):** Phê duyệt thủ công qua `workflow_dispatch` + GitHub Environment, xác thực tag trên ECR rồi cập nhật `newTag` vào `kubernetes/overlays/<env>/kustomization.yaml` kèm `[skip ci]`.
  > 6. **GitOps Sync:** Argo CD App-of-Apps phát hiện commit mới và đồng bộ về cụm EKS (`dev/staging` tự động, `prod` đồng bộ thủ công).
- **Mục 2.5.6 (Trang 14 — dòng Alertmanager):** Thay toàn bộ ý Alertmanager bằng:
  > - **Alertmanager:** thành phần gom nhóm, khử trùng lặp và định tuyến cảnh báo của stack. Trong dự án, Alertmanager được cấu hình gắn Secret `slack-webhooks` để định tuyến cảnh báo hạ tầng (`category="infrastructure"`) về kênh Slack hạ tầng, đồng thời định tuyến kép (`continue: true`) các cảnh báo ứng dụng ở môi trường `dev` (`category="application", env="dev"`) vừa tới kênh Slack cảnh báo thô, vừa tới endpoint `POST /alertmanager` của dịch vụ `rca-api` để kích hoạt chẩn đoán nguyên nhân gốc tự động.

#### 2. Thay thế đoạn cuối Mục `2.5.7. XGBoost` (Trang 15)
*(Giữ nguyên phần công thức lý thuyết đầu mục 2.5.7, thay đoạn cuối viết nhầm `multi:softprob` 6 lớp bằng đoạn sau):*
> Trong kiến trúc triển khai thực tế của đề tài, bài toán chẩn đoán sự cố trực tuyến trên cụm Kubernetes đa dịch vụ được tách thành hai bước bổ trợ để đảm bảo khả năng tổng quát hóa xuyên hệ thống (cross-system):
> 1. **Phát hiện trạng thái sự cố nhị phân bằng XGBoost (`objective = binary:logistic`):** Phân loại cửa sổ thời gian hiện tại thuộc trạng thái bình thường (`0 = normal`) hay sự cố (`1 = fault`) dựa trên 43 đặc trưng thống kê độc lập với tên dịch vụ (`n_estimators = 250`, `max_depth = 6`, `learning_rate = 0.08`, `subsample = 0.85`, `colsample_bytree = 0.85`, `reg_lambda = 1.0`).
> 2. **Định vị dịch vụ gốc bằng xếp hạng độ lệch chuẩn (`z-score` localization):** So sánh trực tiếp các chỉ số của từng microservice với đường cơ sở (baseline) khỏe mạnh ngay trước sự cố để xếp hạng Top-3 dịch vụ nghi ngờ nhất (`suspected_services`) kèm chỉ số bất thường chính (`cpu`, `mem_mib`, `latency_ms`, `error_rate`).

#### 3. Bổ sung mới hoàn toàn Mục `2.5.8. Bộ dữ liệu sử dụng` (Đang để trống ở Trang 15)
> **2.5.8. Bộ dữ liệu sử dụng**
>
> Đề tài sử dụng hai nguồn dữ liệu phục vụ hai mục đích kiểm chứng bổ trợ nhau:
>
> 1. **Bộ dữ liệu chuẩn quốc tế `RCAEval` (`phamquiluan/RCAEval` trên Hugging Face) — dùng để huấn luyện và kiểm thử chéo mô hình XGBoost:**
>    - `RCAEval` là bộ benchmark công khai cho bài toán Root Cause Analysis trên hệ thống microservices, bao gồm chuỗi thời gian đa biến (CPU, bộ nhớ, độ trễ p50/p90, tải request/giây, tỷ lệ lỗi) thu thập từ các kịch bản tiêm lỗi thực tế (CPU hog, memory leak, network delay, packet loss, disk/socket stress) kèm mốc thời gian tiêm lỗi `inject_time.txt`.
>    - Để đánh giá nghiêm ngặt khả năng tổng quát hóa và tránh hiện tượng học thuộc tên dịch vụ, nhóm áp dụng chiến lược **huấn luyện chéo hệ thống (cross-system evaluation)**:
>      - **Tập huấn luyện (Train):** Chỉ lấy từ hai hệ thống **Train Ticket (`RE1-TT`, `RE2-TT`)** và **Sock Shop (`RE1-SS`, `RE2-SS`)** với tổng cộng **430 ca sự cố (`459.158` dòng mẫu)**, cân bằng tỷ lệ `1:1` giữa giai đoạn bình thường trước khi tiêm lỗi (`229.579` mẫu lớp `0`) và giai đoạn sự cố sau khi tiêm lỗi (`229.579` mẫu lớp `1`).
>      - **Tập kiểm thử độc lập (Test):** Lấy hoàn toàn từ hệ thống **Online Boutique (`RE1-OB`, `RE2-OB`)** — ứng dụng mục tiêu của đồ án nhưng **không xuất hiện trong tập huấn luyện** — gồm **215 ca sự cố (`386.940` dòng mẫu, cân bằng `1:1`)**, cùng kịch bản đánh giá lặp 10 lần độc lập (`1.584` mẫu/lần) để đo độ ổn định (Mean ± Std).
> 2. **Dữ liệu telemetry thời gian thực trên cụm Amazon EKS (`ai-rca-dev-cluster`) — dùng để kiểm thử vận hành End-to-End:**
>    - Khi có cảnh báo thực tế trên cụm EKS, dịch vụ `rca-api` truy vấn trực tiếp Prometheus API (`/api/v1/query_range`, bước lấy mẫu `15s`) trên cửa sổ đường cơ sở `[startsAt - 30m, startsAt - 10m]` và cửa sổ sự cố `[startsAt - 3m, startsAt]`, hợp nhất đồng thời HTTP/gRPC RED từ **Grafana Beyla eBPF**, CPU/RAM từ `cAdvisor` và trạng thái sẵn sàng từ `kube-state-metrics`.

---

### CHƯƠNG 3. THIẾT KẾ HỆ THỐNG

#### 1. Cập nhật `Bảng 3.1`, `Bảng 3.2`, `Bảng 3.3`, `Mục 3.4` và `Bảng 3.5` (Trang 16–22)
- **Bảng 3.1 (Trang 16):**
  - Thêm dòng: *"Kiểm thử tự động & quét bảo mật DevSecOps"* → `Pytest, Checkov (IaC), Trivy (FS & Image), SonarQube (SAST)`.
  - Dòng *"Giám sát tài nguyên..."*: sửa thành `Grafana Beyla eBPF, kube-prometheus-stack, PrometheusRule, Grafana`.
  - Dòng *"Thu thập, làm sạch..."*: sửa thành `Mô-đun rcaeval_loader.py (chuẩn hóa RCAEval & cửa sổ động Prometheus)`.
  - Dòng *"Phân loại nguyên nhân gốc..."*: sửa thành `Pipeline ML (XGBoost 43 đặc trưng + Z-Score Localizer), MLflow`.
  - Dòng *"Trả kết quả chẩn đoán..."*: bỏ chữ `(kế hoạch)`, sửa thành `Dịch vụ FastAPI RCA API (/predict, /alertmanager) và thông báo Slack Block Kit`.
- **Bảng 3.2 (Trang 17):**
  - Dòng `2. GitOps CI/CD`: `GitHub Actions, Checkov, Trivy, SonarQube, Kustomize, Argo CD`.
  - Dòng `3. Giám sát`: `Helm, Grafana Beyla (eBPF), Prometheus, Grafana, Alertmanager`.
  - Dòng `4. AIOps / RCA`: `Python, XGBoost, FastAPI, pandas, scikit-learn, MLflow`.
- **Mục 3.4 (Trang 19 — ý `1. Phát hành` ngay dưới Hình 3.2):** Sửa *"đẩy 11 image lên ECR"* thành: *"khi đẩy tag SemVer (`v*`), sau khi vượt qua cổng kiểm thử & bảo mật song song, CI build đa kiến trúc + quét Trivy cho các dịch vụ thay đổi và re-tag manifest cho các dịch vụ không đổi trên toàn bộ **13 ECR repositories** (gồm cả `rca-api`), sau đó tạo GitHub Release."*
- **Bảng 3.6 ở Trang 22 (Mục 3.8):** Đổi số hiệu thành **`Bảng 3.5. Các biện pháp bảo mật trong thiết kế`** và bổ sung dòng: `DevSecOps trong CI | Chạy song song Checkov (IaC), Trivy (Filesystem/Secret & Container Image) và SonarQube (SAST) trước khi phát hành`.
- **Bảng 3.3. Thiết kế namespace (Trang 18):** **Xóa dòng `ml-stack`** và cập nhật các dòng:

| Namespace | Nội dung | Quản lý bởi |
|---|---|---|
| `microservices-dev` | Online Boutique (11 dịch vụ) + `redis-cart` + `rca-api` (1 replica mỗi dịch vụ) | Argo CD (tự động: `selfHeal` + `prune`) |
| `microservices-staging` | Online Boutique + `rca-api` (2 replicas; riêng `redis-cart`: 1 replica) | Argo CD (tự động: `selfHeal` + `prune`) |
| `microservices-prod` | Online Boutique + `rca-api` (2 replicas; riêng `redis-cart`: 1 replica) | Argo CD (đồng bộ thủ công) |
| `monitoring` | Prometheus, Grafana, Alertmanager, `kube-state-metrics`, `node-exporter`, **Grafana Beyla eBPF** (DaemonSet) | Helm (`kube-prometheus-stack` v96.3.0, `grafana/beyla` v1.16.22) |
| `argocd` | Các thành phần điều phối GitOps của Argo CD (v3.6.6) | `kubectl apply` (manifest chính thức) |

#### 2. Thay thế Mục `3.5. Thiết kế luồng giám sát và cảnh báo` (Trang 20)
> **3.5. Thiết kế luồng giám sát và cảnh báo**
>
> Prometheus thu thập và đánh giá metrics mỗi `15s` (lưu trữ `7 ngày`) từ năm nguồn: **Grafana Beyla eBPF** (thu thập tự động độ trễ `p50`/`p90`, lưu lượng `req/s` và tỷ lệ lỗi HTTP/gRPC mà không sửa mã nguồn), `cAdvisor/kubelet` (CPU, RAM, mạng container), `kube-state-metrics` (số replica sẵn sàng, số lần restart/OOMKilled), `node-exporter` (tài nguyên node EC2) và `rca-api /metrics` (tự giám sát dịch vụ AI). Dữ liệu được trực quan hóa trên Grafana (PVC `10Gi` EBS `gp2`) qua hai dashboard: `microservices-overview.json` và `rca-model-monitoring.json`.
>
> Tập luật cảnh báo (`PrometheusRule`) chia làm hai nhóm: `infra-rules.yaml` (5 luật sức khỏe Pod/tài nguyên gửi về `infrastructure-slack`) và `application-rules.yaml` (5 luật sự cố ứng dụng gắn nhãn `service` và `incident_type`: `AIOpsWorkloadCpuHigh`, `AIOpsWorkloadMemoryHigh`, `AIOpsDeploymentUnavailable`, `AIOpsServiceHighLatency` và `AIOpsServiceHighErrorRate`). Khi cảnh báo ứng dụng ở môi trường `dev` chuyển sang `firing`, Alertmanager định tuyến song song tới kênh `application-slack` và webhook `POST /alertmanager` của `rca-api` để suy luận và trả thẻ chẩn đoán Block Kit về Slack (Hình 3.3 — toàn bộ luồng đã hiện thực).

#### 3. Thay thế Mục `3.6. Thiết kế luồng dữ liệu và mô hình RCA` (Trang 20–21)
> **3.6. Thiết kế luồng dữ liệu và mô hình RCA**
>
> Luồng AIOps gồm hai pha tách biệt nhưng dùng chung bộ tiền xử lý `ml/src/rcaeval_loader.py` để đảm bảo đồng nhất đặc trưng:
> - **Pha huấn luyện ngoại tuyến (Offline Cross-System):** Chuẩn hóa chuỗi thời gian của từng dịch vụ từ bộ dữ liệu `phamquiluan/RCAEval` về 6 đại lượng (`cpu`, `mem_mib`, `latency_ms`, `latency50_ms`, `load_rps`, `error_rate`) → tính đường cơ sở (μ, σ) từ giai đoạn trước tiêm lỗi (`time < inject_time`) → trích xuất **43 đặc trưng thống kê độc lập tên dịch vụ** trên cửa sổ trượt 10 mẫu → huấn luyện chéo mô hình **XGBoost nhị phân** (`0 = normal`, `1 = fault`) trên `Train Ticket + Sock Shop` (`459.158` mẫu), kiểm thử độc lập trên `Online Boutique` (`386.940` mẫu), theo dõi qua MLflow và xuất artifact `xgboost_rca_model.json`.
> - **Pha suy luận trực tuyến (Online trong `rca-api`):** Khi nhận cảnh báo, dịch vụ khử trùng lặp (`TTL 600s`), chờ `startsAt + 30s` rồi truy vấn Prometheus trên hai cửa sổ của chính cụm EKS: **đường cơ sở động** `[startsAt - 30m, startsAt - 10m]` và **cửa sổ sự cố** `[startsAt - 3m, startsAt]`. Từ 43 đặc trưng vừa trích xuất, **XGBoost** dự đoán trạng thái `normal`/`fault` cùng độ tin cậy, kết hợp bộ xếp hạng **Z-Score** (`z = (x − μ_base) / σ_base`) định vị **Top-3 dịch vụ nghi ngờ gốc (`suspected_services`)** và chỉ số bất thường chính.
>
> Hợp đồng giữa hai pha được định nghĩa bằng Pydantic trong `rca-api/schemas.py` gồm `MetricSample`, `PredictRequest` (`samples`, `baseline_samples`), `PredictResponse`, `AlertmanagerPayload` và `HealthCheckResponse`, cho phép phát triển và kiểm thử độc lập giữa mô hình ML và dịch vụ FastAPI.

#### 4. Bổ sung mới hoàn toàn Mục `3.7. Thiết kế các kịch bản sự cố mô phỏng` (Đang để trống ở Trang 21)
> **3.7. Thiết kế các kịch bản sự cố mô phỏng**
>
> Do Online Boutique gồm 11 dịch vụ đa ngôn ngữ không mở sẵn cờ gây lỗi trong mã nguồn, nhóm thiết kế bộ tiêm lỗi không xâm lấn ở tầng container, Pod và mạng Linux (`eks_inject_fault.py`) cùng trình kiểm thử tự động khép kín (`run_aiops_e2e.py`). Năm sự cố vật lý được phân bổ lên 5 dịch vụ khác nhau để tránh nhiễu chéo, tự động hỗ trợ container distroless qua `kubectl debug` và tự khôi phục sạch (`--restore`) sau mỗi kịch bản (Bảng 3.4).
>
> *Bảng 3.4. Thiết kế 6 kịch bản sự cố mô phỏng và ánh xạ cảnh báo trên EKS*
>
> | Kịch bản (`--fault`) | Dịch vụ mục tiêu | Cơ chế tiêm lỗi | Luật cảnh báo Prometheus | Khôi phục (`--restore`) |
> |---|---|---|---|---|
> | `normal` (`webhook`) | Toàn cụm (khỏe mạnh) | Gửi webhook chuẩn lên `/alertmanager`, không tiêm lỗi | `AIOpsHealthyBaseline` | Không thay đổi workload |
> | `cpu_stress` | `ad-service` (`500m`) | Chạy 2 tiến trình đốt CPU liên tục trong `300s` | `AIOpsWorkloadCpuHigh` (`> 0,15` core, `1m`) | Dừng tiến trình & rollout restart |
> | `memory_leak` | `recommendation-service` | Cấp phát và giữ `+175 MiB` RAM trong `240s` | `AIOpsWorkloadMemoryHigh` (`> 180 MiB`, `1m`) | Rollout restart giải phóng RAM |
> | `payment_failure` | `payment-service` | Tạm tắt Argo CD `selfHeal`, scale `replicas = 0` | `AIOpsDeploymentUnavailable` / `HighErrorRate` | Scale `replicas = 1` & bật `selfHeal` |
> | `db_slowness` | `redis-cart` (`200m`) | Gây bão hòa CPU trên Pod Redis trong `300s` | `AIOpsWorkloadCpuHigh` (`> 0,15` core, `1m`) | Rollout restart `redis-cart` |
> | `network_latency` | `frontend` | Ephemeral `netshoot` (`NET_ADMIN`): `tc netem delay 2200ms` | `AIOpsServiceHighLatency` / `Unavailable` | Rollout restart tạo lại netns |

*(Lưu ý đánh số lại bảng ở Mục 3.8 Trang 21 từ `Bảng 3.6` thành **`Bảng 3.5. Các biện pháp bảo mật trong thiết kế`**).*

---

### CHƯƠNG 4. TRIỂN KHAI HỆ THỐNG

#### 1. Sửa các lỗi nhỏ ở Mục `4.1` và `4.2` (Trang 22–23)
- **Mục 4.1 (Trang 22):** Đổi số thứ tự danh sách từ `5, 6, 7, 8` về **`1, 2, 3, 4`**; ở mục 1 đổi `12 ECR repositories` thành **`13 ECR repositories`**; ở mục 4 cập nhật theo luồng `XGBoost (RCAEval)` + `FastAPI rca-api` + `eks_inject_fault.py` / `run_aiops_e2e.py`.
- **Mục 4.2.1 (Mục lục Trang 4 & Trang 22):** Sửa lỗi chính tả tiêu đề `Khởi tạo Remote State Backen` → **`4.2.1. Khởi tạo Remote State Backend`**.
- **Bảng tham số Terraform ở Trang 23 (đánh số lại thành `Bảng 4.1`):**
  - Dòng **Node group:** Cột *"Giá trị mặc định (`variables.tf`)"* sửa từ `desired 2, min 1, max 3` thành **`t3.medium; desired 3, min 1, max 4`** (ghi chú giữ nguyên: `tfvars.example dùng desired 6, min 4, max 8`).
  - Dòng **ECR:** Sửa từ `12 repositories, giữ 10 image` thành **`13 repositories, giữ 10 image`**; cột Ghi chú ghi: `11 dịch vụ Online Boutique + shopping-assistant-service + rca-api`.

#### 2. Cập nhật đoạn cuối `4.3.1` và bổ sung mới hoàn toàn Mục `4.3.2` (Trang 25)
- **Đoạn cuối Mục `4.3.1` (Trang 25):** Xóa câu cũ *"danh sách additionalServiceMonitors được để trống..."* và thay bằng:
  > Trong `kube-prometheus-stack-values.yaml`, trường `additionalServiceMonitors` được khai báo để thu thập tự động endpoint `:8000/metrics` của `rca-api` trên cả 3 namespace môi trường, đồng thời Alertmanager được cấu hình gắn Secret `slack-webhooks` để định tuyến cảnh báo hạ tầng và kích hoạt webhook `/alertmanager`. Để thu thập thêm chỉ số HTTP/gRPC RED mà không sửa mã nguồn các dịch vụ Online Boutique, nhóm cài đặt **Grafana Beyla eBPF** (`grafana/beyla` v1.16.22, image `v3.46.0`, giới hạn RAM `768Mi`, lọc Glob `k8s_namespace: "microservices-dev"`):
  > ```bash
  > helm repo add grafana https://grafana.github.io/helm-charts && helm repo update
  > helm upgrade --install beyla grafana/beyla --namespace monitoring \
  >   --version 1.16.22 --values monitoring/helm-values/beyla-values.yaml --wait
  > ```
- **Mục `4.3.2` (đang để trống ở Trang 25):**
> **4.3.2. Cấu hình Slack Secrets, Prometheus Alert Rules và Dashboard Grafana**
>
> Trước khi cài đặt hoặc nâng cấp `kube-prometheus-stack` (phiên bản chart `96.3.0`), hệ thống khởi tạo hai Kubernetes Secret lưu trữ tách biệt các Slack Incoming Webhook URL (các tệp chứa URL thực được đặt ngoài repository để bảo mật):
> 1. Secret `slack-webhooks` trong namespace `monitoring` (gồm hai khóa `infra-url` và `app-url`) được mount trực tiếp vào Alertmanager để gửi cảnh báo thô.
> 2. Secret `slack-webhook-secret` trong namespace `microservices-dev` (khóa `webhook_url`) được truyền vào biến môi trường `SLACK_WEBHOOK_URL` của Deployment `rca-api` để gửi thẻ kết quả phân tích AI.
>
> ```bash
> kubectl create secret generic slack-webhooks \
>   --namespace monitoring \
>   --from-file=infra-url="<PATH_TO_INFRA_URL>" \
>   --from-file=app-url="<PATH_TO_APP_URL>" \
>   --dry-run=client -o yaml | kubectl apply -f -
>
> kubectl create secret generic slack-webhook-secret \
>   --namespace microservices-dev \
>   --from-file=webhook_url="<PATH_TO_RCA_URL>" \
>   --dry-run=client -o yaml | kubectl apply -f -
> ```
>
> Sau khi CRD `prometheusrules.monitoring.coreos.com` sẵn sàng, áp dụng toàn bộ luật cảnh báo cho môi trường `dev`:
>
> ```bash
> kubectl wait --for=condition=Established crd/prometheusrules.monitoring.coreos.com --timeout=120s
> kubectl apply --recursive -f monitoring/prometheus-rules/dev/
> kubectl get prometheusrules -n monitoring
> ```
>
> Hai tệp dashboard trong `monitoring/grafana-dashboards/` được nạp vào Grafana (`kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80`):
> - **`microservices-overview.json`:** Theo dõi số replica sẵn sàng, mức sử dụng CPU, Memory working set, thông lượng mạng RX/TX và số lần container restart của toàn bộ dịch vụ trong `microservices-dev`.
> - **`rca-model-monitoring.json`:** Theo dõi các chỉ số vận hành của chính dịch vụ `rca-api` qua endpoint `/metrics` (`rca_inference_requests_total`, histogram độ trễ `rca_inference_duration_seconds`, phân bố nhãn `rca_predictions_total`, `rca_prediction_confidence` và `rca_fault_probability`).

#### 3. Cập nhật nhỏ Mục `4.4.1` và `4.4.2` (Trang 24–25)
- **Mục 4.4.1 (Trang 24):** Lệnh cài Argo CD trong dự án dùng phiên bản cố định `v3.6.6` kèm cờ `--server-side --force-conflicts` để tránh vượt giới hạn kích thước annotation của CRD:
  ```bash
  kubectl create namespace argocd
  kubectl apply -n argocd --server-side --force-conflicts \
    -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/install.yaml
  kubectl apply -f argocd/apps/app-of-apps.yaml
  ```
- **Bảng cấu hình 3 môi trường ở Trang 25:** Đánh số lại thành **`Bảng 4.2`**, Hình bên dưới thành **`Hình 4.1`**.
- **Mục 4.4.2 (Trang 26–27 — Quy trình CI trong `.github/workflows/ci.yml`):** Thay thế toàn bộ 4 gạch đầu dòng cũ (`52..55`) bằng kiến trúc DevSecOps song song hiện tại:
  > 1. **Stage 1 — 5 Jobs kiểm thử & bảo mật chạy song song (`t = 0s`):** `validate` (compile Python toàn dự án, chạy `28` unit tests `pytest` cho `rca-api`, kiểm tra render Kustomize 3 môi trường và Docker Compose), `checkov` (quét IaC cho Terraform, Kubernetes, Dockerfile xuất SARIF), `trivy-fs` (quét CVE thư viện, secret và misconfig), `sonarqube` (phân tích tĩnh SAST theo `sonar-project.properties`) và `detect-changes` (so sánh Git diff trên 13 services và đối chiếu tag cũ trên ECR).
  > 2. **Stage 2A — `build-pr` (Pull Request):** Build ma trận song song chỉ các dịch vụ có thay đổi kèm cache theo từng service và quét **Trivy Container Image Scan** (`CRITICAL,HIGH`), không đẩy lên ECR.
  > 3. **Stage 2B — `build-and-push` & `retag-unchanged` chạy song song (khi đẩy tag `v*`):** Xác thực AWS bằng OIDC; các dịch vụ có thay đổi được build, quét Trivy Image và đẩy đa kiến trúc lên ECR, trong khi các dịch vụ không đổi được re-tag manifest trực tiếp trên ECR trong vài giây mà không phải build lại.
  > 4. **Stage 3 — `release`:** Tự động tạo GitHub Release đính kèm bảng 13 Image URI trên ECR và liên kết sang workflow `cd-approve.yml`.

#### 4. Thay thế toàn bộ Mục `4.5` (`4.5.1` → `4.5.4`, Trang 26–29) để khớp 100% với code hiện tại
> **4.5. Triển khai mô phỏng sự cố, huấn luyện mô hình XGBoost RCA và dịch vụ FastAPI RCA API**
>
> **4.5.1. Triển khai bộ script tiêm lỗi và kiểm thử tự động trên EKS**
>
> Thư mục `scripts/fault_injection/` cung cấp hai công cụ chính hoạt động trực tiếp với cụm EKS thông qua `kubectl`:
> - **`eks_inject_fault.py`:** Thực thi tiêm lỗi vật lý vào Pod đang chạy (`cpu_stress`, `memory_leak`, `service_down`, `network_latency`) và khôi phục sạch (`--restore`). Với các container dùng base image tối giản (distroless Go không có shell), script tự động fallback sang `kubectl debug` với ephemeral container (`busybox:1.36` hoặc `nicolaka/netshoot:latest` kèm profile `netadmin` cho `tc netem`). Khi chạy `service_down`, script tự động tạm dừng `selfHeal` trên cả `ai-rca-root-app` và `microservices-dev` để Argo CD không tự phục hồi Pod trước khi Prometheus kịp phát cảnh báo, sau đó bật lại `selfHeal` khi khôi phục.
> - **`run_aiops_e2e.py`:** Trình điều phối kiểm thử và chấm điểm End-to-End tự động (hỗ trợ từng lỗi riêng lẻ hoặc `--fault all --report-json`). Script truy vấn trạng thái `ALERTS{alertstate="firing"}` của Prometheus trực tiếp qua Kubernetes API Server Proxy (`/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:9090/proxy/...` — không cần mở `port-forward` thủ công), đối chiếu log xử lý của `deployment/rca-api`, trích xuất nhãn dự đoán, độ tự tin, danh sách Top-3 `suspected_services`, xác nhận trạng thái gửi Slack (`HTTP 200`) và xuất báo cáo tổng hợp.
>
> **4.5.2. Tiền xử lý dữ liệu RCAEval và trích xuất 43 đặc trưng (`rcaeval_loader.py`)**
>
> Mô-đun `ml/src/rcaeval_loader.py` tự động tải các ca sự cố từ `phamquiluan/RCAEval`, phát hiện danh sách microservice từ tên cột và chuẩn hóa về 6 chuỗi chỉ số cho mỗi dịch vụ: `cpu` (% của 1 core), `mem_mib` (quy đổi từ byte sang MiB), `latency_ms` (p90, quy đổi từ giây sang ms), `latency50_ms` (p50, ms), `load_rps` (requests/s) và `error_rate` (tỷ lệ lỗi).
>
> Trên mỗi ca sự cố, hàm `compute_baseline_stats` chỉ lấy tối đa 120 mẫu thuộc giai đoạn bình thường trước mốc tiêm lỗi (`time < inject_time`) để tính trung bình $\mu$ và độ lệch chuẩn $\sigma$ (có ngưỡng sàn `METRIC_MIN_SCALES` để tránh chia cho 0 khi chỉ số phẳng). Tiếp theo, hàm `engineer_rca_features` tính toán **43 đặc trưng cấp hệ thống** trên cửa sổ trượt `rolling_window = 10` mẫu, chia thành 6 nhóm:
> 1. **Nhóm CPU (7 đặc trưng):** `max_cpu_pct`, `mean_cpu_pct`, `max_cpu_z`, `second_cpu_z`, `mean_cpu_z`, `max_cpu_ratio`, `n_svc_cpu_z_gt3`.
> 2. **Nhóm Bộ nhớ (8 đặc trưng):** `max_mem_delta_mib`, `mean_mem_delta_mib`, `max_mem_z`, `second_mem_z`, `mean_mem_z`, `max_mem_ratio`, `max_mem_growth_mib`, `n_svc_mem_z_gt3`.
> 3. **Nhóm Độ trễ (10 đặc trưng):** `max_lat_ms`, `mean_lat_ms`, `max_lat_z`, `second_lat_z`, `mean_lat_z`, `max_lat_ratio`, `max_lat50_ratio`, `max_lat_tail_vs_base`, `max_lat_jitter_ms`, `n_svc_lat_z_gt3`.
> 4. **Nhóm Tải & Tỷ lệ lỗi (8 đặc trưng):** `max_load_ratio`, `min_load_ratio`, `max_load_drop_ratio`, `mean_load_z`, `max_error_rate`, `sum_error_rate`, `max_error_z`, `n_svc_with_errors`.
> 5. **Nhóm Dịch vụ cửa ngõ `frontend` (6 đặc trưng):** `frontend_cpu_z`, `frontend_mem_z`, `frontend_lat_ms`, `frontend_lat_z`, `frontend_load_ratio`, `frontend_error_rate`.
> 6. **Nhóm Tỷ số tương quan chéo (4 đặc trưng):** `cpu_to_mem_z_ratio`, `lat_to_cpu_z_ratio`, `lat_to_mem_z_ratio`, `error_to_lat_ratio`.
>
> **4.5.3. Huấn luyện chéo hệ thống và đánh giá mô hình XGBoost (`train_xgboost.py`, `evaluate_model.py`)**
>
> Quá trình xây dựng tập dữ liệu, huấn luyện trên `Train Ticket + Sock Shop` và đánh giá chéo trên `Online Boutique` được thực hiện qua các lệnh:
>
> ```bash
> # 1. Tạo tập Train (TT + SS) và tập Test độc lập (Online Boutique)
> python ml/src/rcaeval_loader.py \
>   --dataset RE1-TT,RE1-SS,RE2-TT,RE2-SS --cases-per-fault 0 --max-samples 0 \
>   --output ml/data/training_data.csv
>
> python ml/src/rcaeval_loader.py \
>   --dataset RE1-OB,RE2-OB --cases-per-fault 0 --max-samples 0 \
>   --output ml/data/evaluate_data.csv
>
> # 2. Huấn luyện XGBoost nhị phân và xuất artifact vào ml/models/xgboost/
> python ml/src/train_xgboost.py \
>   --data ml/data/training_data.csv \
>   --dataset RE1-TT,RE1-SS,RE2-TT,RE2-SS \
>   --output-dir ml/models/xgboost
>
> # 3. Đánh giá độ ổn định qua 10 lần chạy độc lập trên Online Boutique
> python ml/src/evaluate_model.py \
>   --model-dir ml/models/xgboost \
>   --test-data ml/data/rcaeval_test_ob.csv \
>   --test-dataset RE1-OB,RE2-OB \
>   --output-dir ml/models/evaluate --runs 10
> ```
>
> *(Ghi chú: Bên cạnh mô hình XGBoost triển khai chính thức ở trên, trong giai đoạn nghiên cứu khả thi ban đầu được ghi nhận tại `docs/evaluation_results.md`, nhóm cũng đã thử nghiệm phân loại 6 lớp trên tập dữ liệu mô phỏng 900 mẫu chia theo `run_id` với Random Forest và HistGradientBoosting theo dõi qua MLflow).*
>
> **4.5.4. Triển khai dịch vụ FastAPI RCA API và kết nối Alertmanager → Slack**
>
> Dịch vụ `rca-api/` đóng gói mô hình `ml/models/xgboost/` trực tiếp vào Docker image (`rca-api/Dockerfile`, nền `python:3.12-slim`) và được bật chính thức trong `kubernetes/base/kustomization.yaml` cùng cả ba overlay `dev`, `staging`, `prod` trên cổng `8000`. Dịch vụ cung cấp 4 endpoint:
> - `GET /health`: Trả về trạng thái hoạt động và phiên bản mô hình (`created_at_utc` từ `manifest.json`).
> - `POST /predict`: Nhận `PredictRequest` (`samples` và `baseline_samples`), gọi `RCAInference.predict()` trả về `predicted_label` (`normal`/`fault`), `confidence`, `fault_probability` và Top-3 `suspected_services`.
> - `POST /alertmanager`: Nhận webhook từ Alertmanager, lọc các cảnh báo `status == "firing"`, khử trùng lặp trong `600s` theo khóa `alertname/namespace/service`, sau đó khởi chạy tác vụ nền (`BackgroundTasks`): chờ `startsAt + 30s`, truy vấn Prometheus hợp nhất 7 chuỗi chỉ số gồm CPU, Memory (cAdvisor), độ trễ `p90`/`p50`, lưu lượng `req/s`, tỷ lệ lỗi HTTP `5xx` & gRPC `!= "OK"` (**Grafana Beyla eBPF**) và tỷ lệ mất khả dụng Deployment (`kube-state-metrics`), điền mẫu khuyết *carry-forward*, thực hiện suy luận và gửi thẻ thông báo Block Kit tới Slack qua `SLACK_WEBHOOK_URL`.
> - `GET /metrics`: Xuất các chỉ số Prometheus tự giám sát dịch vụ `rca-api`.

---

### CHƯƠNG 5. KẾT QUẢ & KẾT LUẬN

#### 1. Thay thế Mục `5.1. Kết quả đạt được` (Trang 30–32)
> **5.1. Kết quả đạt được**
>
> **1. Về Hạ tầng Cloud & GitOps CI/CD:**
> - Hoàn thiện mã nguồn Terraform cấp phát tự động VPC đa AZ, cụm Amazon EKS `ai-rca-dev-cluster`, **13 kho chứa Amazon ECR**, OIDC/IRSA và lưu trữ trạng thái từ xa an toàn trên Amazon S3.
> - Triển khai hoàn chỉnh 11 microservices Online Boutique, `redis-cart` và dịch vụ `rca-api` (tổng cộng **13 Deployments**) trên cụm EKS thông qua GitHub Actions, Kustomize (`dev`, `staging`, `prod`) và Argo CD theo mô hình App-of-Apps (`Sync=Synced`, `Health=Healthy`).
>
> **2. Về Hiệu năng Mô hình XGBoost RCA trên Tập Kiểm thử Độc lập (Cross-System Online Boutique):**
> - Mô hình XGBoost huấn luyện trên `Train Ticket + Sock Shop` (`459.158` mẫu) khi kiểm thử hoàn toàn độc lập trên hệ thống `Online Boutique` chưa từng thấy trong lúc train đạt kết quả cao và ổn định (Bảng 5.1):
>
> *Bảng 5.1. Kết quả đánh giá mô hình XGBoost trên dữ liệu Online Boutique (`RE1-OB, RE2-OB`)*
>
> | Kịch bản đánh giá | Số mẫu kiểm thử | Accuracy | Precision | Recall | F1-Score | Ghi chú |
> |---|---:|---:|---:|---:|---:|---|
> | Kiểm thử toàn bộ (`BAO_CAO_DANH_GIA_BINARY.md`) | 386.940 (215 cases, 1:1) | **93,49%** | **94,65%** | **92,19%** | **93,40%** | `TP=178.351`, `TN=183.396`, `FP=10.074`, `FN=15.119` |
> | Đánh giá lặp 10 lần (`summary_all_runs.json`) | 10 runs × 1.584 mẫu | **93,79% ± 0,57%** | **97,70% ± 0,49%** | **89,83% ± 0,92%** | **93,60% ± 0,55%** | Vượt mục tiêu đề ra (Accuracy ≥ 80%, F1 ≥ 0,75) |
>
> *(Ngoài ra, ở thí nghiệm phân loại đa lớp trên bộ dữ liệu mô phỏng 900 mẫu chia theo `run_id`, Random Forest đạt Accuracy `99,67%` và HistGradientBoosting đạt `100,00%`, xác nhận hiệu quả của kỹ thuật chia tách nhóm chống rò rỉ dữ liệu chuỗi thời gian).*
>
> **3. Về Kiểm thử Vận hành End-to-End Thực tế trên Cụm Amazon EKS (`Inject → Alert → RCA API → Slack`, có tích hợp Grafana Beyla eBPF):**
> - Nhóm đã triển khai **Grafana Beyla eBPF DaemonSet** thu thập tự động độ trễ HTTP/gRPC (`p50`/`p90`), lưu lượng (`req/s`) và tỷ lệ lỗi cho toàn bộ 10 dịch vụ HTTP/gRPC trên 6 node EKS mà không sửa mã nguồn, đồng thời thực thi tự động 6 kịch bản qua `run_aiops_e2e.py` trên `ai-rca-dev-cluster` (`microservices-dev`), lưu kết quả đối chứng trước và sau Beyla tại `docs/live_eks_evaluation.json` và `docs/live_eks_evaluation_with_latency.json` (Bảng 5.2).
>
> *Bảng 5.2. Kết quả kiểm thử End-to-End thực tế trên cụm Amazon EKS trước và sau khi tích hợp Grafana Beyla eBPF (`microservices-dev`)*
>
> | Kịch bản | Dịch vụ mục tiêu | Cảnh báo Prometheus | Alert Firing | Top-3 Dịch vụ nghi ngờ (`rca-api` + Beyla) | Định vị gốc | XGBoost trước Beyla | XGBoost + Beyla eBPF (Confidence) | Gửi Slack |
> |---|---|---|---|---|---|---|---|---|
> | `normal` (baseline) | *(cụm khỏe mạnh)* | `AIOpsHealthyBaseline` | Có | `payment-service`, `cart-service`, `shipping-service` | — | `normal` (99,98%) | **`normal` (99,99%)** | Có (`200`) |
> | `payment_failure` | `payment-service` | `AIOpsDeploymentUnavailable` | Có | **`payment-service`**, `frontend`, `checkout-service` | **Top-1 (#1)** | `normal` (99,91%) | **`fault` (98,61%)** | Có (`200`) |
> | `memory_leak` | `recommendation-service` | `AIOpsWorkloadMemoryHigh` | Có | **`recommendation-service`**, `frontend`, `shipping-service` | **Top-1 (#1)** | `fault` (99,85%) | **`fault` (99,98%)** | Có (`200`) |
> | `cpu_stress` (`500m`) | `ad-service` | `AIOpsWorkloadCpuHigh` | Có | **`ad-service`**, `payment-service`, `cart-service` | **Top-1 (#1)** | `fault` (99,38%) | **`fault` (99,06%)** | Có (`200`) |
> | `db_slowness` (`200m`) | `redis-cart` | `AIOpsWorkloadCpuHigh` | Có | `cart-service`, **`redis-cart`**, `checkout-service` | **Top-2 (#2)** | `normal` (92,62%) | `normal` (51,71%) / **`fault` (82,87%)**\*\* | Có (`200`) |
> | `network_latency` | `frontend` | `AIOpsDeploymentUnavailable` | Có | **`frontend`**, `cart-service`, `ad-service` | **Top-1 (#1)** | `normal` (58,43%) | **`fault` (99,98%)** | Có (`200`) |
>
> *(\*\*Ở lần chạy nối tiếp ngay 3 phút sau khi bật Beyla, cửa sổ baseline `[T-30m, T-10m]` còn giao với giai đoạn chưa có metric Beyla nên xác suất lỗi dừng ở `48,29%` — sát ngưỡng `50%`; khi đối chiếu cùng cửa sổ lỗi `redis-cart` đó với baseline Beyla đã ổn định, mô hình dự đoán chính xác **`fault` với độ tự tin `82,87%`**).*
>
> **Nhận xét từ thực nghiệm trên cụm EKS:**
> - **Độ tin cậy luồng cảnh báo & tự động hóa:** Đạt **100% (`6/6`)** từ khâu phát hiện sự cố, chuyển tiếp webhook qua Alertmanager, truy vấn Prometheus, suy luận tại `rca-api`, gửi thẻ thông báo lên Slack đến khâu tự động khôi phục Pod và bật lại Argo CD `selfHeal`.
> - **Độ chính xác định vị dịch vụ gốc (`suspected_services`):** Đạt **80% Top-1 (`4/5`) và 100% Top-3 (`5/5`)**. Mọi lỗi tác động trực tiếp lên microservice (`payment-service`, `recommendation-service`, `ad-service`, `frontend`) đều được xếp đúng vị trí **#1**. Riêng kịch bản làm nghẽn CPU `redis-cart` (`db_slowness`), Beyla ghi nhận trực tiếp độ trễ gRPC tăng đột biến ở dịch vụ gọi Redis là `cart-service` (**#1** theo `latency_ms`) đi kèm `redis-cart` (**#2** theo `cpu`), phản ánh chính xác chuỗi lan truyền nhân quả `redis-cart → cart-service`.
> - **Hiệu quả đột phá của Grafana Beyla eBPF đối với phân loại nhị phân XGBoost (`50,0% → 83,3%–100%`):** Khi chưa có Beyla (`latency = 0`), hai kịch bản `payment_failure` và `network_latency` bị dự đoán nhầm là `normal` (`99,91%` và `58,43%`) do thiếu ~59% trọng số đặc trưng độ trễ. Sau khi bổ sung RED telemetry từ Beyla eBPF, cả hai kịch bản lập tức được nhận diện chính xác là **`fault` với độ tự tin `98,61%` và `99,98%`**, đồng thời cụm khỏe mạnh giữ **0% báo động giả (`99,99% normal`)**. Với các Pod bị giới hạn cứng `limits.cpu` rất thấp như `200m–300m` (`20%–30%` của 1 core), cgroup Linux khóa trần `max_cpu_pct` thấp hơn phân phối huấn luyện `RCAEval` (`27,5%–64,3%`), trong khi các Pod `500m` (`ad-service`, `frontend`) đạt độ tự tin **`99,06%–99,38% fault`**.
>
> *Bảng 5.3. Trạng thái hiện thực các thành phần của hệ thống*
>
> | Thành phần | Trạng thái hiện thực |
> |---|---|
> | AWS VPC, EKS, 13 ECR repos, IRSA (Terraform) | Hoàn thiện, đã triển khai và kiểm chứng trên AWS |
> | Online Boutique (11 dịch vụ) + `redis-cart` | Hoàn thiện manifest và vận hành ổn định trên EKS |
> | Kustomize base & 3 overlays (`dev`, `staging`, `prod`) | Hoàn thiện (gồm cả `rca-api`) |
> | GitHub Actions CI/CD & Argo CD App-of-Apps | Hoàn thiện (`Synced` & `Healthy`) |
> | Prometheus, Grafana (2 dashboards), Beyla eBPF & Alert Rules | Hoàn thiện (`application-rules.yaml`, `infra-rules.yaml`, `beyla-values.yaml`) |
> | Bộ tiêm lỗi hạ tầng & đánh giá E2E (`eks_inject_fault.py`, `run_aiops_e2e.py`) | Hoàn thiện, hỗ trợ tự động cả 6 kịch bản và xuất JSON report |
> | Pipeline ML XGBoost (RCAEval cross-system) & định vị Z-Score | Hoàn thiện, Accuracy ~93,8% trên tập test Online Boutique |
> | Dịch vụ FastAPI RCA API (`/health`, `/predict`, `/alertmanager`, `/metrics`) | Hoàn thiện, đóng gói Docker image trên ECR và chạy thật trên EKS |
> | Tích hợp luồng `Alertmanager → RCA API → Slack` | Hoàn thiện và kiểm chứng E2E đạt `6/6` trên môi trường `dev` |
> | `shopping-assistant-service` | Có mã nguồn/ECR repo; chủ động tắt trong Kustomize base (phụ thuộc GCP) |

#### 2. Thay thế Mục `5.2. Đánh giá ưu điểm và hạn chế`, `5.3. Hướng phát triển` và `5.4. Kết luận` (Trang 32–34)
> **5.2. Đánh giá ưu điểm và hạn chế**
>
> **Ưu điểm:**
> - Hạ tầng đám mây, cấu hình Kubernetes và quy trình phát hành được tự động hóa hoàn toàn theo chuẩn IaC & GitOps (Terraform, GitHub Actions OIDC, Kustomize, Argo CD), đảm bảo tính tái lập, an toàn (không dùng khóa AWS tĩnh, phê duyệt thủ công cho `prod`) và khả năng quay lui tức thời qua Git.
> - Thu thập đầy đủ tín hiệu RED (Rate, Errors, Duration) tầng ứng dụng HTTP/gRPC cho toàn bộ 10 dịch vụ đa ngôn ngữ mà **không cần sửa mã nguồn** thông qua **Grafana Beyla eBPF DaemonSet**, nâng độ chính xác phân loại nhị phân trực tiếp trên EKS từ `50,0%` lên `83,3%–100%` và định vị dịch vụ gốc đạt `100% Top-3` (`80% Top-1`).
> - Khép kín trọn vẹn vòng lặp vận hành AIOps thời gian thực trên cụm Amazon EKS thật: từ tiêm lỗi hạ tầng → phát cảnh báo Prometheus → định tuyến qua Alertmanager → suy luận tại `rca-api` với đường cơ sở động của chính cụm → gửi báo cáo chẩn đoán trực quan về Slack.
>
> **Hạn chế còn tồn tại:**
> - **Ảnh hưởng của giới hạn cgroup CPU thấp (`200m–300m`) và giao thức TCP thuần (Redis RESP):** Các Pod có `limits.cpu` chỉ `200m` (`redis-cart`) bị khóa trần CPU ở `20%` của 1 core (thấp hơn phân phối huấn luyện trên `RCAEval`), đồng thời Beyla hiện thu thập HTTP/gRPC nên bất thường của Redis phản ánh gián tiếp qua độ trễ gRPC của `cart-service` (`#1`) và CPU của `redis-cart` (`#2`).
> - **Phạm vi định tuyến cảnh báo theo môi trường:** Cấu hình Alertmanager hiện mới nối webhook tự động cho môi trường `dev` (`microservices-dev`), chưa tách route và Secret riêng cho `staging` và `prod`.
> - **Chu trình thu thập dữ liệu tự động:** Tệp `run_collection_cycle.py` vẫn để trống bảng ánh xạ `FAULT_SCRIPTS`, đồng thời workflow CI chính (`ci.yml`) mới build tự động dàn image trong `microservices/docker-compose.yml` khi đẩy tag.
>
> **5.3. Hướng phát triển**
> - **Mở rộng eBPF/Exporter cho tầng cơ sở dữ liệu (Redis/SQL) và Distributed Tracing:** Kết hợp thêm `redis_exporter` và liên kết trace phân tán OpenTelemetry/Tempo với Beyla để tách biệt tức thời độ trễ nội tại của dịch vụ gọi (`cart-service`) với dịch vụ lưu trữ phía sau (`redis-cart`).
> - **Huấn luyện tinh chỉnh (Fine-tuning) hoặc phân loại đa lớp trực tiếp trên dữ liệu EKS:** Hoàn thiện ánh xạ trong `run_collection_cycle.py` với `eks_inject_fault.py` để thu thập tập dữ liệu lớn trực tiếp từ cụm EKS (bao gồm cả các Pod giới hạn `200m–300m` CPU) và huấn luyện mô hình phân biệt chi tiết từng loại lỗi bên cạnh việc định vị dịch vụ gốc.
> - **Mở rộng GitOps & AIOps đa môi trường:** Đưa bước build/push image `rca-api` và chạy kiểm thử đơn vị (`pytest rca-api/tests/`) vào trực tiếp `ci.yml`; mở rộng định tuyến Alertmanager cho cả `microservices-staging` và `microservices-prod`.
> - **Tích hợp bảo mật & quản trị trạng thái nâng cao:** Bổ sung quét bảo mật container/manifest (Trivy) trong pipeline CI và bật cơ chế khóa trạng thái S3 native (`use_lockfile = true`) trên Terraform ≥ 1.10.
>
> **5.4. Kết luận**
>
> Đồ án đã thiết kế, triển khai và kiểm chứng thành công một nền tảng DevOps/GitOps kết hợp AIOps chẩn đoán nguyên nhân gốc sự cố hoàn chỉnh cho kiến trúc Microservices trên Amazon EKS. Toàn bộ chu trình từ cấp phát hạ tầng bằng Terraform, phát hành đa môi trường qua GitHub Actions – Kustomize – Argo CD, giám sát tập trung với Prometheus – Grafana – Alertmanager, cho tới dịch vụ suy luận FastAPI `rca-api` tích hợp mô hình XGBoost và gửi cảnh báo chẩn đoán tự động qua Slack đều đã được hiện thực và kiểm thử đầu-cuối trên cụm thực tế. Các kết quả định lượng và phân tích thực nghiệm cũng chỉ ra lộ trình rõ ràng để tiếp tục nâng cao độ nhạy của mô hình thông qua eBPF/OpenTelemetry ở các giai đoạn tiếp theo.

---

### TÀI LIỆU THAM KHẢO (Bổ sung thêm vào Trang 35)

> 12. Chen, T., & Guestrin, C. (2016). *XGBoost: A Scalable Tree Boosting System*. Proceedings of the 22nd ACM SIGKDD International Conference on Knowledge Discovery and Data Mining (KDD '16), 785–794. https://doi.org/10.1145/2939672.2939785
> 13. Pham, L., Ha, H., & Zhang, H. (2024). *RCAEval: A Benchmark for Root Cause Analysis of Microservice Systems with Telemetry Data*. Hugging Face Datasets: https://huggingface.co/datasets/phamquiluan/RCAEval
> 14. FastAPI Documentation: https://fastapi.tiangolo.com/
