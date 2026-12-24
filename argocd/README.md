# Kiến Trúc GitOps & Hướng Dẫn Vận Hành ArgoCD

Tài liệu mô tả kiến trúc GitOps cho dự án **AI-Powered Root Cause Analysis for Kubernetes Microservices**.

---

## 1. Nguyên Lý Phân Tách CI và CD

Dự án áp dụng triệt để nguyên lý GitOps:

1. **GitHub Actions chỉ làm CI:**
   - Kích hoạt khi Developer push một Git Tag (vd: `v1.0.1`).
<<<<<<< HEAD
   - Kiểm tra syntax, chạy test, build Docker image cho 4 dịch vụ (`api-gateway`, `order-service`, `payment-service`, `rca-api`).
=======
   - Kiểm tra syntax, build Docker image cho dàn dịch vụ Online Boutique và `rca-api`.
>>>>>>> main
   - Push image lên Amazon ECR với tag định danh `v1.0.1` và `latest`.
   - **Tuyệt đối không can thiệp** vào Kubernetes cluster.

2. **GitHub Actions Dispatch phê duyệt (Approve & Promote):**
   - Quản lý / Kỹ sư trưởng kích hoạt bằng tay trên giao diện GitHub Actions (`workflow_dispatch`).
   - Chọn phiên bản tag cần phát hành (vd: `v1.0.1`) và môi trường đích (`dev`, `staging`, `prod`).
   - Workflow kiểm tra xem tag đã có trên ECR chưa, cập nhật file `kustomization.yaml` tương ứng rồi commit vào Git.

3. **ArgoCD đảm nhận toàn bộ CD:**
   - ArgoCD theo dõi Git repository.
   - Mỗi Application dùng một overlay và namespace riêng: `microservices-dev`, `microservices-staging`, hoặc `microservices-prod`.
   - DEV và STAGING tự động đồng bộ overlay tương ứng; PROD chỉ đồng bộ thủ công sau khi được phê duyệt.
   - Các overlay không quản lý Namespace dùng chung. `CreateNamespace=true` tạo namespace đích khi sync.
   - Pruning đang tắt trong giai đoạn chuyển đổi để giữ nguyên workload cũ trong namespace `microservices`.

> **Lưu ý chuyển đổi an toàn:** Không xóa namespace `microservices` hoặc bật pruning cho đến khi đã xác nhận workload mới trong cả ba namespace riêng hoạt động ổn định và đã có kế hoạch dọn tài nguyên cũ.

---

## 2. Cấu Trúc Thư Mục GitOps

<<<<<<< HEAD
```
=======
```text
>>>>>>> main
k8s-ai-root-cause-analysis/
├── .github/workflows/
│   ├── ci.yml                 # CI: Build & Push ECR theo Git Tag
│   └── cd-approve.yml         # CD: Manual workflow_dispatch approve tag
│
├── kubernetes/
<<<<<<< HEAD
│   ├── base/                  # Manifests gốc (api-gateway, order, payment, rca-api)
│   │   ├── api-gateway/
│   │   ├── order-service/
│   │   ├── payment-service/
=======
│   ├── base/                  # Manifests gốc (Online Boutique + redis-cart + rca-api)
│   │   ├── frontend/
│   │   ├── checkout-service/
│   │   ├── payment-service/
│   │   ├── redis-cart/
>>>>>>> main
│   │   ├── rca-api/
│   │   └── kustomization.yaml
│   └── overlays/              # Cấu hình theo môi trường
│       ├── dev/kustomization.yaml     # namespace microservices-dev
│       ├── staging/kustomization.yaml # namespace microservices-staging
│       └── prod/kustomization.yaml    # namespace microservices-prod
│
└── argocd/
    ├── apps/                  # Khai báo ArgoCD Applications
    │   ├── app-of-apps.yaml
    │   ├── microservices-dev.yaml
    │   ├── microservices-staging.yaml
    │   └── microservices-prod.yaml
    ├── install/               # Cài đặt ArgoCD
    │   ├── argocd-namespace.yaml
    │   └── README.md
    └── README.md
```

---

## 3. Các Lệnh Vận Hành Thường Dùng (ArgoCD CLI)

```bash
# Xem danh sách ứng dụng đang chạy
argocd app list

# Kiểm tra chi tiết trạng thái đồng bộ và sức khỏe (Health)
argocd app get microservices-dev

# Đồng bộ ứng dụng thủ công (bắt buộc đối với môi trường prod)
argocd app sync microservices-prod

# Xem lịch sử các lần triển khai
argocd app history microservices-dev

# Rollback nhanh về phiên bản commit trước đó
argocd app rollback microservices-dev <ID_REVISION>

# So sánh sự sai lệch giữa cluster và file cấu hình trên Git
argocd app diff microservices-dev
```

Để yêu cầu phê duyệt trước khi workflow cập nhật manifest PROD, cấu hình GitHub Environment `prod` với Required reviewers trong repository settings. Sau khi manifest đã được cập nhật, PROD vẫn cần thao tác sync thủ công trong Argo CD.
