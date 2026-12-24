<<<<<<< HEAD
# Machine Learning Pipeline — B1 (Đình Tân — Machine Learning)

This directory contains the machine learning pipeline for the AI-Powered Root Cause Analysis (RCA) system.

## Subdirectory Structure

```
ml/
├── data/
│   ├── dataset_cleaned.csv         ← Cleaned & validated training dataset (with run_id)
│   └── dataset_summary.txt         ← Descriptive statistics & run distribution
├── notebooks/
│   ├── 01_eda.ipynb                ← Exploratory Data Analysis
│   ├── 02_feature_engineering.ipynb← Feature importance & correlation
│   └── 03_model_comparison.ipynb   ← Baseline vs RF vs Gradient Boosting
├── src/
│   ├── data_loader.py              ← Dataset ingestion (Local / S3) with group extraction
│   ├── feature_engineering.py      ← Derived domain features calculation
│   ├── train.py                    ← Group-based training pipeline & MLflow logging
│   ├── evaluate.py                 ← Confusion matrix & classification metrics
│   └── predict.py                  ← Real-time inference function (Contract 2 schema)
├── models/
│   ├── rca_random_forest.joblib    ← Primary trained Random Forest model artifact (MVP)
│   ├── rca_gradient_boosting.joblib← Secondary Gradient Boosting model artifact
│   ├── label_encoder.joblib        ← Categorical label mapping
│   ├── feature_names.json          ← Ordered feature vector schema
│   ├── evaluation_report.json      ← Comprehensive performance metrics
│   └── confusion_matrix.png        ← Confusion matrix visual plot
└── requirements.txt                ← Python ML dependencies
=======
# ml/ — Pipeline Machine Learning cho K8s Root Cause Analysis (RCA)

Thư mục này chứa toàn bộ mã nguồn tiền xử lý dữ liệu, huấn luyện mô hình **XGBoost**, đánh giá mô hình, suy luận kiểm thử (inference) và đóng gói model cho `rca-api`.

> **Nguồn dữ liệu:** [`phamquiluan/RCAEval`](https://huggingface.co/datasets/phamquiluan/RCAEval) trên Hugging Face.  
> **Hỗ trợ đầy đủ 3 ứng dụng:** Train Ticket (`TT`), Sock Shop (`SS`), và Online Boutique (`OB`) cho cả `RE1`, `RE2` (và `RE3`).

---

## 1. Cấu trúc thư mục & chức năng từng file

```text
ml/
├── BAO_CAO_DANH_GIA_BINARY.md              # Báo cáo đánh giá mô hình phân loại nhị phân (binary)
├── README.md                               # Tài liệu hướng dẫn sử dụng thư mục ml
├── data/                                   # Dữ liệu huấn luyện, đánh giá và các file baseline tương ứng
│   ├── dataset_cleaned.csv                 # Tập dữ liệu đã được làm sạch / tiền xử lý
│   ├── evaluate_data.csv                   # Tập dữ liệu dùng cho đánh giá mô hình
│   ├── evaluate_data_baselines.json        # Giá trị baseline cho tập evaluate_data.csv
│   ├── rcaeval_re1_ob_sample.csv           # Mẫu dữ liệu RCAEval RE1 trên service Online Boutique (OB)
│   ├── rcaeval_re1_ob_sample_baselines.json# Giá trị baseline cho rcaeval_re1_ob_sample.csv
│   ├── rcaeval_re1_re2_full_01_baselines.json# Giá trị baseline cho tập RE1/RE2 đầy đủ (01)
│   ├── training_data.csv                   # Tập dữ liệu chính dùng để huấn luyện mô hình
│   └── training_data_baselines.json        # Giá trị baseline cho training_data.csv
├── models/                                 # Thư mục lưu kết quả đánh giá và artifact của mô hình
│   ├── evaluate/                           # Kết quả tổng hợp và biểu đồ từ quá trình đánh giá đa lần chạy
│   │   ├── metrics_statistics_table.csv    # Bảng thống kê các chỉ số đánh giá (CSV)
│   │   ├── metrics_statistics_table.png    # Ảnh bảng thống kê các chỉ số đánh giá
│   │   ├── multi_run_mean_std.png          # Biểu đồ trung bình và độ lệch chuẩn qua nhiều lần chạy
│   │   ├── summary_all_runs.csv            # Tổng hợp kết quả tất cả các lần chạy (CSV)
│   │   └── summary_all_runs.json           # Tổng hợp kết quả tất cả các lần chạy (JSON)
│   └── xgboost/                            # Artifact và metadata của mô hình XGBoost
│       ├── default_baselines.json          # Giá trị baseline mặc định
│       ├── feature_names.json              # Danh sách tên các feature đầu vào theo đúng thứ tự
│       ├── label_encoder.json              # Bảng ánh xạ nhãn / danh sách tên lớp (labels)
│       ├── manifest.json                   # Metadata tổng hợp phiên bản, cấu hình và thông tin mô hình
│       ├── rca_xgboost_bundle.joblib       # Bundle Python chứa mô hình và các thành phần đi kèm
│       ├── train_metadata.json             # Metadata chi tiết của quá trình huấn luyện
│       ├── xgboost_rca_model.json          # Model XGBoost định dạng JSON (dùng cho inference/API)
│       └── xgboost_rca_model.ubj           # Model XGBoost định dạng nhị phân UBJ
└── src/                                    # Mã nguồn xử lý dữ liệu, huấn luyện, đánh giá và dự đoán
    ├── evaluate_model.py                   # Đánh giá mô hình qua nhiều lần chạy và xuất bảng/biểu đồ tổng hợp
    ├── package_model.py                    # Đóng gói / đồng bộ artifact mô hình phục vụ triển khai
    ├── predict_xgboost.py                  # Chạy dự đoán bằng mô hình XGBoost đã huấn luyện
    ├── rcaeval_loader.py                   # Tải và tiền xử lý dữ liệu RCAEval, tạo feature và baseline
    └── train_xgboost.py                    # Huấn luyện mô hình XGBoost và lưu artifact/metadata
>>>>>>> main
```

## Standardized Fault Labels

<<<<<<< HEAD
The system strictly supports the 6 agreed-upon categories:
1. `normal`: System operates under healthy conditions.
2. `cpu_stress`: CPU saturation on microservice pods.
3. `payment_failure`: Payment service returning 5xx status codes.
4. `db_slowness`: Database query latency elevation impacting upstream services.
5. `memory_leak`: Memory utilization gradually growing over observation period.
6. `network_latency`: Added cross-service network transit latency.

## Derived Features (Feature Engineering)

In addition to raw telemetry metrics, the pipeline engineers 5 domain-informed features:
- **`gw_to_order_latency_ratio`**: `gw_p95 / order_p95` (detects network transit vs service-side bottleneck).
- **`error_cascade_score`**: `(gw_error_rate - payment_error_rate).clip(0)` (tracks upstream error propagation).
- **`order_cpu_spike`**: `order_cpu / rolling_mean(order_cpu, 10)` (identifies acute processor surges).
- **`payment_mem_growth_rate`**: `(payment_mem - shift(payment_mem, 5)) / shift(payment_mem, 5)` (tracks memory leaks).
- **`db_latency_vs_order_latency`**: `db_query_latency_p95 / order_p95` (pinpoints database contention).

## Train/Test Group-Based Split (`run_id`)

To eliminate temporal autocorrelation data leakage between observations of the same incident, train and test sets are split on `run_id`. All rows belonging to a single `run_id` appear exclusively in either Train or Test, ensuring realistic and honest model evaluation.

## MLflow Integration

Training runs are logged to MLflow under experiment `rca-aiops-model`:
- **Parameters logged:** `n_estimators`, `max_depth`, `max_iter`, `learning_rate`
- **Metrics logged:** `macro_f1`, `top2_accuracy`, `accuracy`
- **Artifacts logged:** serialized model (`rca-model`), confusion matrix plot (`confusion_matrix.png`)

## Usage & Execution

```bash
# 1. Train models and log experiments to MLflow
python ml/src/train.py --data ml/data/dataset_cleaned.csv --model all

# 2. Run real-time inference test with sample input
python ml/src/predict.py --sample
```
=======
## 2. Luồng dữ liệu & luồng thực thi tổng thể

### Luồng dữ liệu

```text
Raw dataset -----------> Labeled dataset -------------> Model ----------------------> Đánh giá
            Labeling       (TT và SS)       training           chạy test với OB
```

### Luồng hoạt động

```text
Tải raw dataset (OB, TT, SS)
        │
        ▼
Đánh nhãn & trích xuất feature (rcaeval_loader.py)
  - Tự động phát hiện danh sách service từ file metrics.parquet
  - Tính baseline mean/std từ giai đoạn bình thường trước khi inject lỗi
  - Sinh 43 feature độc lập với tên service (CPU/RAM/Latency/Load/Error z-score & ratio)
  - Xuất 2 file riêng:
      • rcaeval_train_tt_ss.csv  (CHỈ dùng để train)
      • rcaeval_test_ob.csv      (CHỈ dùng để test / đánh giá)
        │
        ▼
Train model XGBoost trên TT + SS (train_xgboost.py)
        │
        ▼
Test trên Online Boutique (OB) & xuất kết quả đánh giá
  - evaluation_report.json
  - confusion_matrix.png
  - evaluation_metrics.png
  - feature_importance.png
        │
        ▼
(Tùy chọn) Đóng gói model sang rca-api (package_model.py)
```

> **Quan trọng:** Online Boutique (`OB`) **KHÔNG** được dùng trong quá trình train. Mô hình chỉ học từ **Train Ticket (`TT`)** và **Sock Shop (`SS`)**, sau đó được kiểm thử chéo (cross-system test) trên **Online Boutique (`OB`)** để đánh giá khả năng tổng quát hóa thực tế.

---

## 3. Cài đặt môi trường

Chạy từ thư mục gốc của repository:

```bash
pip install -r ml/requirements.txt
```

---

## 4. Hướng dẫn chạy từng bước

### Bước 1 — Tạo dataset TRAIN (Train Ticket + Sock Shop, Binary 0/1)

```bash
python ml/src/rcaeval_loader.py \
  --dataset RE1-TT,RE1-SS,RE2-TT,RE2-SS \
  --cases-per-fault 0 \
  --max-samples 0 \
  --data-dir ml/data/rcaeval \
  --output ml/data/training_data.csv
```

> Dataset được gán nhãn **nhị phân** (`0 = normal`, `1 = fault`) và tự động cân bằng 1:1 giữa `0` và `1` trên từng case khi `--max-samples 0`.

### Bước 2 — Tạo dataset TEST (Online Boutique, Binary 0/1)

```bash
python ml/src/rcaeval_loader.py \
  --dataset RE1-OB,RE2-OB \
  --cases-per-fault 0 \
  --max-samples 0 \
  --data-dir ml/data/rcaeval \
  --output ml/data/evaluate_data.csv
```

*(Ngoài ra có thể test riêng từng bộ, ví dụ `--dataset RE2-TT` hoặc `--dataset RE2-SS`, script sẽ tự nhận diện đúng danh sách service của ứng dụng đó.)*

### Bước 3 — Train model trên TT + SS và test/đánh giá trên OB

**Training:**

```bash
python ml/src/train_xgboost.py \
  --data ml/data/training_data.csv \
  --dataset RE1-TT,RE1-SS,RE2-TT,RE2-SS \
  --output-dir ml/models/xgboost
```

**Evaluate multi-time:**

```bash
python ml/src/evaluate_model.py \
  --model-dir ml/models/xgboost \
  --test-data ml/data/rcaeval_test_ob.csv \
  --test-dataset RE1-OB,RE2-OB \
  --output-dir ml/models/evaluate \
  --runs 10
```

Sau khi chạy xong, kiểm tra các file kết quả mặc định ở trong `ml/models/xgboost/`:

- `evaluation_report.json`
- `confusion_matrix.png`
- `evaluation_metrics.png`
- `feature_importance.png`
- `case_predictions_summary.csv`

### Bước 4 — Kiểm thử dự đoán nhanh (tùy chọn)

Chạy kiểm tra trên một số dòng của tập test OB:

```bash
python ml/src/predict_xgboost.py \
  --model-dir ml/models/xgboost \
  --csv ml/data/evaluate_datadate.csv
```

Hoặc chạy dự đoán trực tiếp trên 1 thư mục case raw parquet (hỗ trợ cả OB, TT, SS):

```bash
python ml/src/predict_xgboost.py \
  --model-dir ml/models/xgboost_tt_ss_to_ob \
  --case-dir ml/data/rcaeval/re1ob_adservice_cpu_1
```

### Bước 5 — Đóng gói model cho `rca-api` / AWS (tùy chọn)

```bash
python ml/src/package_model.py \
  --model-dir ml/models/xgboost_tt_ss_to_ob \
  --api-model-dir rca-api/model \
  --archive-path ml/artifacts/rca-xgboost-model.tar.gz
```

---

## 5. Mô tả chi tiết các tham số truyền vào

### `ml/src/rcaeval_loader.py`

| Tham số | Mặc định | Ý nghĩa |
| --------- | ---------- | --------- |
| `--dataset` | `RE1-OB` | Tên bộ dữ liệu RCAEval muốn tải. Có thể truyền 1 bộ (vd: `RE2-TT`) hoặc nhiều bộ cách nhau dấu phẩy (vd: `RE1-TT,RE1-SS,RE2-TT,RE2-SS`). Hỗ trợ: `RE1-OB`, `RE1-SS`, `RE1-TT`, `RE2-OB`, `RE2-SS`, `RE2-TT`, `RE3-OB`, `RE3-SS`, `RE3-TT`. |
| `--cases-per-fault` | `5` | Số case lấy cho **mỗi loại lỗi trong từng bộ dataset** (`0` = lấy toàn bộ). |
| `--max-samples` | `2000` | Tổng số dòng dữ liệu xấp xỉ sau khi lấy mẫu đều (`0` = giữ toàn bộ dòng). |
| `--data-dir` | `ml/data/rcaeval` | Thư mục cache các file parquet raw tải từ Hugging Face. |
| `--output` | `ml/data/rcaeval_re1_ob_sample.csv` | Đường dẫn file CSV đầu ra (sẽ tạo thêm file `*_baselines.json` cùng tên). |
| `--no-balance` | `False` | Tắt cân bằng 1:1 giữa `0` (normal) và `1` (fault) trên từng case khi `--max-samples 0`. |

### `ml/src/train_xgboost.py`

| Tham số | Mặc định | Ý nghĩa |
| --------- | ---------- | --------- |
| `--data` | `ml/data/rcaeval_train_tt_ss.csv` | Đường dẫn file CSV dùng để **train**. |
| `--dataset` | `RE1-TT,RE1-SS,RE2-TT,RE2-SS` | Tên subset RCAEval dùng để tải nếu file `--data` chưa tồn tại (hoặc khi bật `--fetch`). |
| `--test-data` | *(trống)* | Đường dẫn file CSV dùng riêng để **test** (vd: `ml/data/rcaeval_test_ob.csv`). Nếu để trống, script tự chia train/test theo `case_id` từ `--data`. |
| `--test-dataset` | `RE1-OB,RE2-OB` | Tên subset RCAEval dùng để tải nếu truyền `--test-data` nhưng file chưa tồn tại. |
| `--cases-per-fault` | `5` | Số case mỗi lỗi mỗi dataset (chỉ áp dụng khi tải mới, `0` = lấy toàn bộ). |
| `--max-samples` | `2000` | Tổng số dòng tối đa xấp xỉ (chỉ áp dụng khi tải mới, `0` = giữ toàn bộ). |
| `--data-dir` | `ml/data/rcaeval` | Thư mục cache parquet raw. |
| `--fetch` | `False` | Cờ ép tải lại / rebuild CSV từ Hugging Face. |
| `--output-dir` | `ml/models/xgboost_tt_ss_to_ob_binary` | Thư mục xuất model, báo cáo JSON và các file hình ảnh đánh giá. |
| `--test-size` | `0.25` | Tỷ lệ case tách ra làm tập test (chỉ dùng khi **không** truyền `--test-data`). |
| `--n-estimators` | `250` | Số lượng cây (trees) của XGBoost. |
| `--max-depth` | `6` | Độ sâu tối đa của mỗi cây. |
| `--learning-rate` | `0.08` | Tốc độ học (learning rate). |
| `--mlflow` | `False` | Bật ghi log params, metrics và ảnh biểu đồ lên MLflow (`MLFLOW_TRACKING_URI`). |

### `ml/src/predict_xgboost.py`

| Tham số | Mặc định | Ý nghĩa |
| --------- | ---------- | --------- |
| `--model-dir` | `ml/models/xgboost` | Thư mục chứa artifact model đã train (`xgboost_rca_model.json`, `label_encoder.json`, `feature_names.json`). |
| `--csv` | `ml/data/rcaeval_re1_ob_sample.csv` | File CSV để chạy kiểm thử dự đoán mẫu. |
| `--case-dir` | `None` | Đường dẫn tới 1 thư mục case raw (chứa `metrics.parquet` và `inject_time.txt`) để chạy suy luận end-to-end. |

### `ml/src/package_model.py`

| Tham số | Mặc định | Ý nghĩa |
| --------- | ---------- | --------- |
| `--model-dir` | `ml/models/xgboost` | Thư mục model đầu vào. |
| `--api-model-dir` | `rca-api/model` | Thư mục đích để copy các file suy luận cho API. |
| `--archive-path` | `ml/artifacts/rca-xgboost-model.tar.gz` | Đường dẫn file nén `.tar.gz` đầu ra (tạo kèm file `.sha256`). |

---

## 6. Các tiêu chí đánh giá mô hình

| Metric | Ý nghĩa | Công dụng |
| --- | --- | --- |
| **Accuracy** | Tỷ lệ dự đoán đúng trên tổng số mẫu | Đánh giá độ chính xác tổng thể |
| **Precision** | Trong các mẫu dự đoán là một lớp, có bao nhiêu mẫu đúng | Hạn chế dự đoán nhầm (FP) |
| **Recall** | Trong các mẫu thực sự thuộc một lớp, model tìm được bao nhiêu | Hạn chế bỏ sót (FN) |
| **F1-score** | Trung bình điều hòa của Precision và Recall | Cân bằng giữa Precision và Recall |
| **Confusion Matrix** | Ma trận thể hiện số lượng dự đoán đúng/sai (TP, TN, FP, FN) | Phân tích chi tiết lớp nào dễ bị nhầm lẫn |
| **Std (Standard Deviation)** | Độ lệch chuẩn của kết quả đánh giá qua nhiều lần chạy | Đánh giá mức độ ổn định của model |

### Ý nghĩa TP / TN / FP / FN trong Confusion Matrix

| Thành phần | Tên đầy đủ | Ý nghĩa |
| ------------ | ------------ | --------- |
| **TP** | True Positive | Thực tế Positive, dự đoán Positive → Đúng |
| **TN** | True Negative | Thực tế Negative, dự đoán Negative → Đúng |
| **FP** | False Positive | Thực tế Negative, dự đoán Positive → Sai |
| **FN** | False Negative | Thực tế Positive, dự đoán Negative → Sai |

Tất cả các chỉ số trên (bao gồm cả TP/TN/FP/FN cho từng lớp) được lưu tự động trong `evaluation_report.json` và trực quan hóa ra hai file ảnh `confusion_matrix.png` và `evaluation_metrics.png`.

---

## 7. Lưu ý Git

- `.gitignore` bỏ qua `ml/data/`, `ml/models/`, `ml/artifacts/`, `mlruns/` để tránh push file dữ liệu/model nặng lên Git.
- Chỉ commit mã nguồn (`ml/src/*.py`), tài liệu (`ml/README.md`, `ml/requirements.txt`, `ml/Dockerfile.train`) và các hình ảnh báo cáo đánh giá khi cần đưa vào repo sau khi đã duyệt.
>>>>>>> main
