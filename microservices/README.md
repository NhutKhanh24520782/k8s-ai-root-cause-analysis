# Microservices

Thư mục `microservices/` chứa ứng dụng mẫu được chạy bằng Docker Compose và các container image dùng cho microservices workload. Hệ thống hiện sử dụng bộ demo gồm nhiều dịch vụ độc lập, traffic generator, frontend và các backend bằng nhiều ngôn ngữ.

Các service được thiết kế để:

- Tạo luồng request liên tục trong môi trường local hoặc Kubernetes.
- Thử nghiệm giao tiếp giữa nhiều microservices.
- Cung cấp workload phục vụ thu thập metrics, fault injection và dữ liệu RCA.
- Đóng gói từng service thành Docker image riêng.

## Kiến trúc thư mục

```text
microservices/
├── docker-compose.yml
├── docker-compose.local.yml
├── .env.example
├── test_script.sh
├── test_script.ps1
├── services/
│   ├── adservice/
│   ├── cartservice/
│   ├── checkoutservice/
│   ├── currencyservice/
│   ├── emailservice/
│   ├── frontend/
│   ├── loadgenerator/
│   ├── paymentservice/
│   ├── productcatalogservice/
│   ├── recommendationservice/
│   ├── shippingservice/
│   └── shoppingassistantservice/
└── metrics/
    ├── api_logs.txt
    ├── order-service_logs.txt
    └── payment-service_logs.txt
```

## Danh sách service

| Service | Vai trò chính |
| --- | --- |
| `frontend` | Giao diện và entry point của ứng dụng |
| `loadgenerator` | Sinh traffic tự động để tạo workload |
| `adservice` | Cung cấp quảng cáo |
| `cartservice` | Quản lý giỏ hàng |
| `checkoutservice` | Điều phối luồng thanh toán |
| `currencyservice` | Chuyển đổi tiền tệ |
| `emailservice` | Gửi email thông báo |
| `paymentservice` | Xử lý thanh toán |
| `productcatalogservice` | Quản lý danh mục sản phẩm |
| `recommendationservice` | Gợi ý sản phẩm |
| `shippingservice` | Tính toán và xử lý vận chuyển |
| `shoppingassistantservice` | Hỗ trợ tìm kiếm hoặc tư vấn mua sắm |

Mỗi thư mục trong `services/` có Dockerfile riêng. Một số service có README hoặc mã nguồn nội bộ riêng; xem tài liệu trong thư mục tương ứng khi cần thay đổi implementation.

## Yêu cầu

- Docker Engine hoặc Docker Desktop.
- Docker Compose V2 (`docker compose`).
- Python 3.11+ nếu cần chạy các script kiểm tra hoặc thu thập telemetry.
- AWS CLI và quyền truy cập ECR nếu muốn push image lên Amazon ECR.

## Cấu hình biến môi trường

Tạo file `.env` từ mẫu:

```bash
cd microservices
cp .env.example .env
```

Các biến thường dùng:

| Biến | Mục đích |
| --- | --- |
| `IMAGE_TAG` | Tag dùng cho các Docker image local |
| `ORDER_DB_PASSWORD` | Mật khẩu database Order |
| `PAYMENT_DB_PASSWORD` | Mật khẩu database Payment |

Không commit file `.env` hoặc mật khẩu thật.

## Chạy bằng Docker Compose

Compose local build image trực tiếp từ các thư mục service:

```bash
export IMAGE_TAG=dev
docker compose -f microservices/docker-compose.local.yml up --build
```

Kiểm tra container đang chạy:

```bash
docker compose -f microservices/docker-compose.local.yml ps
```

Xem log:

```bash
docker compose -f microservices/docker-compose.local.yml logs -f
```

Dừng stack:

```bash
docker compose -f microservices/docker-compose.local.yml down
```

Compose chính tại `docker-compose.yml` sử dụng biến `IMAGE_PREFIX` và `IMAGE_TAG` cho image của từng service:

```bash
export IMAGE_PREFIX=local
export IMAGE_TAG=dev

docker compose -f microservices/docker-compose.yml build
docker compose -f microservices/docker-compose.yml up
```

## Build từng service

Ví dụ build một service:

```bash
docker build \
  -t frontend:dev \
  microservices/services/frontend
```

Tên image có thể thay đổi tùy environment và registry đích.

## Push image lên Amazon ECR

Cấu hình AWS và registry:

```bash
export AWS_REGION=ap-southeast-1
export AWS_PROFILE=<aws-profile>
export ECR_REGISTRY=<account-id>.dkr.ecr.ap-southeast-1.amazonaws.com

aws ecr get-login-password --region "$AWS_REGION" |
  docker login \
    --username AWS \
    --password-stdin "$ECR_REGISTRY"
```

Build và push từng image:

```bash
for SERVICE in \
  adservice \
  cartservice \
  checkoutservice \
  currencyservice \
  emailservice \
  frontend \
  loadgenerator \
  paymentservice \
  productcatalogservice \
  recommendationservice \
  shippingservice \
  shoppingassistantservice; do

  docker build \
    -t "$ECR_REGISTRY/$SERVICE:v1.0.0" \
    "microservices/services/$SERVICE"

  docker push "$ECR_REGISTRY/$SERVICE:v1.0.0"
done
```

Trong quy trình GitOps của repository, GitHub Actions nên là bước được ưu tiên để build và push image thay vì chạy thủ công.

## Kiểm tra dịch vụ

Với các service được triển khai trên Kubernetes, kiểm tra bằng cách port-forward Service tương ứng.

Ví dụ:

```bash
kubectl port-forward -n microservices svc/frontend 8080:8080
curl http://localhost:8080/
```

Các script `test_script.sh` và `test_script.ps1` là ví dụ smoke test cũ cho môi trường local hoặc các service trên port `8000`, `8001` và `8002`. Hãy đối chiếu port và Service hiện có trước khi chạy vì compose hiện tại có thể không expose cùng endpoint.

```bash
bash microservices/test_script.sh
```

## Docker và Secrets

- Không hardcode credential trong Dockerfile hoặc Compose file.
- Truyền database password qua Kubernetes Secret trong quá trình triển khai EKS.
- Dùng environment variable hoặc ConfigMap cho cấu hình không nhạy cảm.
- Dùng tag image bất biến như Git SHA hoặc SemVer cho release.
- Tránh dùng `latest` cho môi trường staging và production.

## Liên quan đến Kubernetes

Manifest triển khai workload nằm ngoài thư mục này:

- [Kustomize base](../kubernetes/base/)
- [Environment overlays](../kubernetes/overlays/)
- [PostgreSQL manifests](../kubernetes/postgres/)
- [Monitoring](../monitoring/)

Lệnh triển khai đầy đủ và pipeline promotion được mô tả tại [README gốc](../README.md).
