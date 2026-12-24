# Hệ Thống Sơ Đồ Kiến Trúc Toàn Diện (DevSecOps CI/CD, AIOps RCA, AWS EKS & Tổng Hợp)

Tài liệu này tổng hợp **4 sơ đồ kiến trúc chuẩn** được trích xuất trực tiếp từ mã nguồn thực tế của dự án `k8s-ai-root-cause-analysis`:
1. **Sơ đồ 1:** Luồng DevSecOps CI/CD chạy song song (Validate + Checkov + Trivy + SonarQube) & GitOps CD (Argo CD).
2. **Sơ đồ 2:** Kiến trúc Chẩn đoán Nguyên nhân gốc Sự cố Tự động (AIOps & Machine Learning Pipeline với Grafana Beyla eBPF).
3. **Sơ đồ 3:** Kiến trúc Hạ tầng Đám mây AWS (`ap-southeast-1`, Terraform IaC, VPC 2-AZ, EKS, ECR, OIDC/IRSA).
4. **Sơ đồ 4:** Sơ đồ Tổng hợp Toàn bộ Hệ thống (End-to-End Master Architecture).

---

## 1. Sơ đồ DevSecOps CI/CD Chạy Song Song & GitOps CD Pipeline

Phản ánh chính xác `.github/workflows/ci.yml`, `.github/workflows/cd-approve.yml`, `sonar-project.properties` và `argocd/apps/app-of-apps.yaml`. Toàn bộ 5 tác vụ kiểm tra chất lượng và bảo mật ở **Stage 1** khởi chạy đồng thời tại `t = 0s`, kết hợp cơ chế **Selective Build + ECR Manifest Re-tag** ở **Stage 2**.

```mermaid
flowchart TD
    DEV["Developer Push Code / PR / Release Tag v*"] --> GHA["GitHub Actions CI Workflow (ci.yml)"]

    subgraph STAGE1 ["Stage 1: Parallel Validation & DevSecOps Security Gate (5 Jobs chay song song tai t = 0s)"]
        direction LR
        J_VAL["1A. Validate & Pytest - Compile Python, 28 Unit Tests, Kustomize dev/staging/prod"]
        J_CHK["1B. Checkov IaC Scan - Terraform, Kubernetes, Dockerfile (SARIF Report)"]
        J_TRV_FS["1C. Trivy Filesystem Scan - Dependency CVEs, Secrets & Misconfig (JSON Report)"]
        J_SONAR["1D. SonarQube / SonarCloud - SAST, Code Smells & Quality Gate"]
        J_DIFF["1E. Path-Based Change Detection - Git Diff 13 Services & Check Prev Tag on ECR"]
    end

    GHA --> J_VAL
    GHA --> J_CHK
    GHA --> J_TRV_FS
    GHA --> J_SONAR
    GHA --> J_DIFF

    J_VAL --> EVENT_CHECK{"Loai Su Kien Git?"}
    J_CHK --> EVENT_CHECK
    J_TRV_FS --> EVENT_CHECK
    J_SONAR --> EVENT_CHECK
    J_DIFF --> EVENT_CHECK

    subgraph STAGE2A ["Stage 2A: Pull Request Verification (Parallel Matrix)"]
        PR_BUILD["Docker Buildx Changed Services (GHA Cache)"] --> PR_TRIVY["Trivy Container Image Scan (CRITICAL / HIGH)"]
    end

    subgraph STAGE2B ["Stage 2B: Release Tag v* — Selective Build & Instant Re-tag (Song song)"]
        direction LR
        OIDC_CI["AWS IAM OIDC Auth (Keyless AssumeRole)"]
        REL_BUILD["Changed Services Matrix: Build + Trivy Image Scan + Multi-Arch Push"]
        REL_RETAG["Unchanged Services: ECR Manifest Re-tag (Reuse Digest, 0s Rebuild)"]
        OIDC_CI --> REL_BUILD
        OIDC_CI --> REL_RETAG
    end

    EVENT_CHECK -->|"Pull Request"| PR_BUILD
    EVENT_CHECK -->|"Push Tag v*"| OIDC_CI

    ECR[("Amazon ECR - 13 Private Repositories (11 Microservices + load-generator + rca-api)")]
    REL_BUILD --> ECR
    REL_RETAG --> ECR

    ECR --> GH_REL["Stage 3: Create GitHub Release (Bang tổng hợp 13 Image URI)"]

    subgraph CD_FLOW ["Controlled CD Promotion & Argo CD GitOps (cd-approve.yml)"]
        DISPATCH["Manual Workflow Dispatch (Chon Service, Tag v*, Env: dev / staging / prod)"]
        APPROVAL["GitHub Environment Protection & Verify ECR Image Tag via OIDC"]
        KUSTOMIZE["Cap nhat newTag trong kubernetes/overlays/env/kustomization.yaml & Git Push"]
        ARGOCD["Argo CD App-of-Apps (ai-rca-root-app: Auto-Sync & Self-Heal)"]

        DISPATCH --> APPROVAL --> KUSTOMIZE --> ARGOCD
    end

    GH_REL -.->|"Kich hoat Promote"| DISPATCH
    ARGOCD --> EKS_DEV["EKS: microservices-dev"]
    ARGOCD --> EKS_STG["EKS: microservices-staging"]
    ARGOCD --> EKS_PROD["EKS: microservices-prod"]
    ECR -.->|"Kubelet Pull Image"| EKS_DEV
    ECR -.->|"Kubelet Pull Image"| EKS_STG
    ECR -.->|"Kubelet Pull Image"| EKS_PROD

    classDef sec fill:#fff3cd,stroke:#d97706,stroke-width:2px,color:#111827
    classDef ci fill:#dbeafe,stroke:#2563eb,stroke-width:1.5px,color:#111827
    classDef aws fill:#ffedd5,stroke:#ea580c,stroke-width:2px,color:#111827
    classDef gitops fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#111827

    class J_CHK,J_TRV_FS,J_SONAR,PR_TRIVY sec
    class J_VAL,J_DIFF,PR_BUILD,REL_BUILD,REL_RETAG,GH_REL ci
    class OIDC_CI,ECR aws
    class DISPATCH,APPROVAL,KUSTOMIZE,ARGOCD,EKS_DEV,EKS_STG,EKS_PROD gitops
```

---

## 2. Sơ đồ Luồng Chẩn Đoán Nguyên Nhân Gốc Tự Động (AIOps & ML Pipeline)

Mô tả chi tiết từ khâu huấn luyện mô hình chéo hệ thống (`RCAEval`) đến vòng lặp suy luận thời gian thực trên cụm EKS kết hợp **Grafana Beyla eBPF** (thu thập HTTP/gRPC RED không sửa code), `cAdvisor`, `kube-state-metrics`, `Prometheus`, `Alertmanager`, `FastAPI rca-api` và `Slack`.

```mermaid
flowchart LR
    subgraph OFFLINE_ML ["1. Offline Cross-System ML Pipeline (ml/src/)"]
        direction TB
        RCAEVAL[("RCAEval Benchmark Dataset (Sock Shop + Train Ticket: 459k mau)")]
        LOADER["Canonical Telemetry & 43 Service-Agnostic Features (rcaeval_loader.py)"]
        XGB_TRAIN["Train XGBoost Binary Classifier & Track tren MLflow"]
        MODEL_ART["Export Artifacts: xgboost_rca_model.json + feature_names.json"]
        RCAEVAL --> LOADER --> XGB_TRAIN --> MODEL_ART
    end

    subgraph WORKLOADS ["2. EKS Microservices & Zero-Code Telemetry"]
        direction TB
        OB_PODS["Online Boutique (10 HTTP/gRPC Services) + redis-cart"]
        FAULT_INJ["Fault Injection (eks_inject_fault.py: CPU, Mem, Down, Redis, tc netem)"]
        BEYLA["Grafana Beyla eBPF DaemonSet (HTTP/gRPC Rate, Error 5xx/!=OK, p50/p90 Latency)"]
        CADVISOR["Kubelet cAdvisor (Container CPU % & Working Set Memory)"]
        KSM["kube-state-metrics (Deployment Available Replicas)"]

        FAULT_INJ -.->|"Gay loi thuc nghiem"| OB_PODS
        OB_PODS -->|"Kernel eBPF Uprobes/Kprobes"| BEYLA
        OB_PODS -->|"Cgroup v2"| CADVISOR
        OB_PODS -->|"K8s API State"| KSM
    end

    subgraph MON ["3. Monitoring & Alerting (namespace: monitoring)"]
        direction TB
        PROM[("Prometheus TSDB (15s Scrape & Rule Eval)")]
        RULES["PrometheusRule (application-rules.yaml: CPU, Mem, Down, Latency, ErrorRate)"]
        AM["Alertmanager (Route category=application, env=dev)"]
        GRAFANA["Grafana Dashboards (Microservices Overview & RCA Model Monitoring)"]

        PROM --> RULES -->|"Firing Alert"| AM
        PROM --> GRAFANA
    end

    BEYLA -->|":9400/metrics"| PROM
    CADVISOR --> PROM
    KSM --> PROM

    subgraph RCA_SVC ["4. FastAPI RCA Inference Service (rca-api)"]
        direction TB
        WH["POST /alertmanager (Dedup 10m TTL & Wait startsAt + 30s)"]
        QUERY_PROM["Query Prometheus Range: Baseline (T-30m..T-10m) & Fault Window (T-3m..T)"]
        FE_ONLINE["Dynamic Baseline Stats + Carry-Forward + 43 Engineered Features"]
        INFER["XGBoost Classifier (fault vs normal + Confidence)"]
        ZSCORE["Baseline Z-Score Localization (Top-3 Suspected Services + Primary Metric)"]
        METRICS_EP["GET /metrics (rca_predictions_total, fault_probability, latency)"]

        WH --> QUERY_PROM --> FE_ONLINE
        FE_ONLINE --> INFER
        FE_ONLINE --> ZSCORE
    end

    MODEL_ART -.->|"Dong goi vao Docker Image"| INFER
    AM -->|"Webhook Payload"| WH
    QUERY_PROM <-->|"PromQL query_range"| PROM
    METRICS_EP -->|"ServiceMonitor 15s"| PROM

    subgraph NOTIFY ["5. Incident Response"]
        SLACK["Slack Channel (Block Kit RCA Card: Predicted Label, Confidence, Top-3 Root Causes, Prom Link)"]
    end

    INFER --> SLACK
    ZSCORE --> SLACK
    AM -.->|"Raw Infra/App Alert"| SLACK

    classDef ml fill:#f3e8ff,stroke:#7e22ce,stroke-width:2px,color:#111827
    classDef ebpf fill:#ffedd5,stroke:#ea580c,stroke-width:2px,color:#111827
    classDef mon fill:#dbeafe,stroke:#2563eb,stroke-width:1.5px,color:#111827
    classDef rca fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#111827
    classDef out fill:#fce7f3,stroke:#db2777,stroke-width:2px,color:#111827

    class RCAEVAL,LOADER,XGB_TRAIN,MODEL_ART ml
    class BEYLA,FAULT_INJ ebpf
    class PROM,RULES,AM,GRAFANA mon
    class WH,QUERY_PROM,FE_ONLINE,INFER,ZSCORE,METRICS_EP rca
    class SLACK out
```

---

## 3. Sơ đồ Kiến Trúc Hạ Tầng Đám Mây AWS (`ap-southeast-1`, Terraform IaC)

Phản ánh chính xác cấu trúc mô-đun Terraform (`terraform/bootstrap`, `modules/vpc`, `modules/eks`, `modules/ecr`, `modules/irsa`) trên vùng **AWS Singapore (`ap-southeast-1`)**.

```mermaid
flowchart TB
    USERS["Users / SRE Team / GitHub Actions Runners"]

    subgraph AWS_GLOBAL ["AWS Account & Regional Managed Services (ap-southeast-1)"]
        direction LR
        S3_TF[("Amazon S3 State Bucket (SSE-S3 AES256, Versioning, TLS-Only)")]
        IAM_OIDC["AWS IAM OIDC & IRSA (GitHub OIDC, ALB Controller Role, EBS CSI Role)"]
        ECR_REG[("Amazon ECR - 13 Private Repos (Retention: 10 Images)")]
        CW_LOGS[("Amazon CloudWatch Logs (EKS api, audit, authenticator)")]
    end

    subgraph VPC ["VPC: ai-rca-dev-vpc (10.0.0.0/16) — Multi-AZ"]
        IGW["Internet Gateway (ai-rca-dev-igw)"]

        subgraph PUB_SUBNETS ["Public Subnets (Route 0.0.0.0/0 -> IGW)"]
            direction LR
            PUB_A["Public Subnet AZ-1a (10.0.1.0/24) - NAT Gateway + Elastic IP & ALB Ingress"]
            PUB_B["Public Subnet AZ-1b (10.0.2.0/24) - ALB Multi-AZ Endpoint"]
        end

        EKS_CP["Amazon EKS Control Plane: ai-rca-dev-cluster (Kubernetes v1.32)"]

        subgraph PRIV_SUBNETS ["Private Subnets (10.0.10.0/24 AZ-1a & 10.0.20.0/24 AZ-1b | Route -> NAT GW)"]
            direction TB
            NG["EKS Managed Node Group: ai-rca-dev-ng (6x EC2 t3.medium, min=4, max=8, AL2023 Kernel 6.1 eBPF)"]

            subgraph K8S_NS ["Kubernetes Namespaces tren Worker Nodes"]
                direction LR
                NS_SYS["kube-system (VPC CNI, CoreDNS, Kube-Proxy, EBS CSI Driver, ALB Controller)"]
                NS_ARGO["argocd (Argo CD Server & App-of-Apps Controller)"]
                NS_MON["monitoring (Prometheus, Grafana + 10Gi EBS gp2 PVC, Alertmanager, Beyla eBPF DS, Node Exporter, KSM)"]
                NS_APP["microservices-dev / staging / prod (11 Online Boutique Pods + redis-cart + rca-api)"]
            end

            NG --- K8S_NS
        end

        IGW --> PUB_A
        IGW --> PUB_B
        PUB_A -->|"Outbound Internet (NAT)"| NG
        PUB_A -->|"HTTP Traffic"| NS_APP
        EKS_CP <-->|"Control Plane <-> Kubelet"| NG
    end

    USERS -->|"HTTPS / Browser / kubectl"| IGW
    USERS -->|"kubectl / OIDC"| EKS_CP
    USERS -.->|"Terraform Apply"| S3_TF
    IAM_OIDC -.->|"AssumeRoleWithWebIdentity"| NS_SYS
    ECR_REG -.->|"Pull Container Images"| NG
    EKS_CP -.->|"Control Plane Logs"| CW_LOGS

    classDef awsSvc fill:#ffedd5,stroke:#ea580c,stroke-width:2px,color:#111827
    classDef netPub fill:#dcfce7,stroke:#16a34a,stroke-width:1.5px,color:#111827
    classDef netPriv fill:#dbeafe,stroke:#2563eb,stroke-width:1.5px,color:#111827
    classDef eksBox fill:#fef3c7,stroke:#d97706,stroke-width:2px,color:#111827

    class S3_TF,IAM_OIDC,ECR_REG,CW_LOGS,IGW awsSvc
    class PUB_A,PUB_B netPub
    class NG,NS_SYS,NS_ARGO,NS_MON,NS_APP netPriv
    class EKS_CP eksBox
```

---

## 4. Sơ đồ Tổng Hợp Toàn Bộ Hệ Thống (End-to-End Master System Architecture)

Sơ đồ tổng thể kết nối trọn vẹn **4 trụ cột của đồ án**: **(1) Parallel DevSecOps CI** → **(2) GitOps CD Multi-Env** → **(3) Hạ tầng AWS EKS IaC** → **(4) Vòng lặp Quan sát eBPF & AIOps Chẩn đoán Nguyên nhân gốc**.

```mermaid
flowchart TB
    subgraph P1 ["1. Parallel DevSecOps CI Pipeline (GitHub Actions - ci.yml)"]
        direction LR
        GIT[("GitHub Monorepo (Code, Terraform, Kustomize, ML Model)")]
        P_JOBS["5 Parallel Jobs (t=0s): Pytest & Kustomize | Checkov IaC | Trivy FS | SonarQube SAST | Change Diff"]
        BUILD_SCAN["Selective Matrix Build + Trivy Image Scan | Parallel ECR Manifest Re-tag"]
        GIT --> P_JOBS --> BUILD_SCAN
    end

    subgraph P2 ["2. Controlled Promotion & GitOps CD (cd-approve.yml + Argo CD)"]
        direction LR
        CD_DISP["CD Approve & Promote (Manual Gate + SemVer & ECR Check)"]
        OVERLAYS["Kustomize Overlays (dev / staging / prod)"]
        ARGO_SYNC["Argo CD App-of-Apps (Auto-Sync & Self-Heal)"]
        CD_DISP --> OVERLAYS --> ARGO_SYNC
    end

    subgraph P3 ["3. AWS Cloud & EKS Platform (Terraform IaC - ap-southeast-1)"]
        direction LR
        TF_AWS["Terraform + S3 Backend + IAM OIDC / IRSA"]
        ECR_ALL[("Amazon ECR (13 Repos)")]
        EKS_CLUSTER["VPC 2-AZ + EKS v1.32 (6x EC2 t3.medium AL2023)"]
        BOUTIQUE["Online Boutique (10 HTTP/gRPC Services + redis-cart + load-generator)"]
        TF_AWS --> EKS_CLUSTER
        EKS_CLUSTER --> BOUTIQUE
    end

    subgraph P4 ["4. Zero-Code eBPF Observability & AIOps Root Cause Analysis"]
        direction LR
        TELEM["Telemetry: Grafana Beyla eBPF (HTTP/gRPC RED) + cAdvisor (CPU/Mem) + kube-state-metrics"]
        PROM_AM["Prometheus (15s TSDB + Alert Rules) -> Alertmanager"]
        RCA_ENGINE["FastAPI rca-api (XGBoost Binary Model + Dynamic Baseline Z-Score Top-3)"]
        OPS_OUT["Slack Block Kit RCA Card & Grafana Dashboards (SRE Team)"]
        TELEM --> PROM_AM --> RCA_ENGINE --> OPS_OUT
    end

    BUILD_SCAN -->|"OIDC Push / Re-tag"| ECR_ALL
    BUILD_SCAN -->|"GitHub Release v*"| CD_DISP
    OVERLAYS -.->|"Commit [skip ci]"| GIT
    ARGO_SYNC -->|"Deploy Manifests"| BOUTIQUE
    ARGO_SYNC -->|"Deploy rca-api"| RCA_ENGINE
    ECR_ALL -.->|"Pull Images"| BOUTIQUE
    ECR_ALL -.->|"Pull rca-api Image"| RCA_ENGINE
    BOUTIQUE -->|"eBPF & Cgroup Metrics"| TELEM

    classDef p1 fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#111827
    classDef p2 fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#111827
    classDef p3 fill:#ffedd5,stroke:#ea580c,stroke-width:2px,color:#111827
    classDef p4 fill:#f3e8ff,stroke:#7e22ce,stroke-width:2px,color:#111827

    class GIT,P_JOBS,BUILD_SCAN p1
    class CD_DISP,OVERLAYS,ARGO_SYNC p2
    class TF_AWS,ECR_ALL,EKS_CLUSTER,BOUTIQUE p3
    class TELEM,PROM_AM,RCA_ENGINE,OPS_OUT p4
```

---

## 5. Bảng Đối Chiếu Thành Phần Thực Tế Trên Sơ Đồ Với Mã Nguồn

| Phân hệ trên sơ đồ | Công nghệ / Cấu hình thực tế | Đường dẫn trong dự án |
|---|---|---|
| **Stage 1 Parallel DevSecOps CI** | `pytest` + `kubectl kustomize` + **Checkov** (`terraform,kubernetes,dockerfile`) + **Trivy FS** (`vuln,secret,misconfig`) + **SonarQube** + `detect-changes` chạy song song | `.github/workflows/ci.yml`, `sonar-project.properties` |
| **Stage 2 Container Security & ECR** | **Trivy Image Scan** (`CRITICAL,HIGH`) trước khi push; **Selective Buildx** song song với **ECR Manifest Re-tag** qua AWS OIDC | `.github/workflows/ci.yml` |
| **CD Promotion & GitOps** | Manual Dispatch + Environment Protection → cập nhật `kustomization.yaml` → **Argo CD App-of-Apps** (`selfHeal: true`) | `.github/workflows/cd-approve.yml`, `argocd/apps/`, `kubernetes/overlays/` |
| **AWS Infrastructure (IaC)** | S3 State (`AES256`, TLS-only), VPC `10.0.0.0/16` (2 AZ, 1 NAT GW), EKS `1.32` (`6x t3.medium` AL2023), 13 ECR repos, IRSA (`ALB`, `EBS CSI`) | `terraform/` |
| **eBPF & Monitoring Stack** | **Grafana Beyla v3.46.0** (DaemonSet `:9400/metrics`), `kube-prometheus-stack` (Prometheus 15s, Alertmanager, 2 Grafana Dashboards, 10Gi EBS `gp2`) | `monitoring/helm-values/`, `monitoring/prometheus-rules/dev/`, `monitoring/grafana-dashboards/` |
| **AIOps RCA Engine** | FastAPI `rca-api` (`/alertmanager`, `/predict`, `/metrics`), **XGBoost** (43 features từ `RCAEval`) + **Dynamic Baseline Z-Score Top-3** → **Slack Block Kit** | `rca-api/`, `ml/src/`, `ml/models/xgboost/`, `scripts/fault_injection/` |
