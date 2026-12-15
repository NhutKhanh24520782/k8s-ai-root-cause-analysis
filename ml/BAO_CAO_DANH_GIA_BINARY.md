# Báo cáo Đánh giá Mô hình XGBoost RCA (Binary: Normal vs Fault)

## 1. Mục tiêu bài toán

Phân loại nhị phân trạng thái hệ thống microservices từ dữ liệu telemetry (CPU, RAM, Latency, Load, Error Rate):

- **`0` (Normal / Negative):** Hệ thống hoạt động bình thường (trước thời điểm tiêm lỗi).
- **`1` (Fault / Positive):** Hệ thống đang gặp sự cố (sau thời điểm tiêm lỗi).

---

## 2. Dữ liệu sử dụng & Cân bằng (Nguồn: `phamquiluan/RCAEval`)

Mô hình được huấn luyện chéo hệ thống (**cross-system**): chỉ học trên **Train Ticket (`TT`) + Sock Shop (`SS`)**, sau đó kiểm thử hoàn toàn độc lập trên **Online Boutique (`OB`)**.

| Tập dữ liệu | Nguồn dataset | Số case | Tổng số dòng | Phân bố lớp `0` / `1` | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| **Train** | `RE1-TT, RE1-SS, RE2-TT, RE2-SS` | 430 | **459.158** | `229.579` / `229.579` (50% / 50%) | Cân bằng 1:1 |
| **Test** | `RE1-OB, RE2-OB` | 215 | **386.940** | `193.470` / `193.470` (50% / 50%) | Unseen system (`OB`), cân bằng 1:1 |

- **Số đặc trưng đầu vào:** 43 features độc lập với tên service (`z-score`, `ratio`, `delta` so với baseline bình thường của từng case).
- **Cấu hình XGBoost:** `binary:logistic`, `n_estimators = 250`, `max_depth = 6`, `learning_rate = 0.08`, `subsample = 0.85`, `colsample_bytree = 0.85`, `class_weight = balanced`.

---

## 3. Bảng tiêu chí đánh giá (Issue #14)

| Tiêu chí | Kết quả | Ý nghĩa |
| --- | --- | --- |
| **Accuracy** | **93.49%** (`0.9349`) | Tỷ lệ dự đoán đúng trên tổng 386.940 mẫu test Online Boutique |
| **Precision** | **94.65%** (`0.9465`) | Trong các mẫu dự đoán là lỗi (`1`), 94.65% là lỗi thực sự |
| **Recall** | **92.19%** (`0.9219`) | Trong các mẫu thực sự là lỗi (`1`), model phát hiện được 92.19% |
| **F1-score** | **93.40%** (`0.9340`) | Trung bình điều hòa giữa Precision và Recall |

### Confusion Matrix (Ma trận nhầm lẫn — 386.940 mẫu test)

| Thực tế (Actual) \ Dự đoán (Predicted) | Fault (`1`, Positive) | Normal (`0`, Negative) |
| --- | --- | --- |
| **Fault (`1`, Positive)** | **TP = 178.351** | **FN = 15.119** |
| **Normal (`0`, Negative)** | **FP = 10.074** | **TN = 183.396** |

- **Chi tiết từng lớp:**
  - Lớp `0` (Normal): Precision = `0.924`, Recall = `0.948`, F1 = `0.936`
  - Lớp `1` (Fault): Precision = `0.947`, Recall = `0.922`, F1 = `0.934`

---

## 4. Top 5 đặc trưng quan trọng nhất

1. `mean_lat_z` (`0.3057`) — Độ lệch chuẩn trung bình của độ trễ (latency) toàn hệ thống
2. `max_lat_ratio` (`0.1876`) — Tỷ lệ tăng độ trễ lớn nhất so với baseline
3. `max_cpu_z` (`0.0867`) — Mức tăng bất thường CPU lớn nhất (z-score)
4. `max_lat_z` (`0.0692`) — Mức tăng bất thường latency lớn nhất (z-score)
5. `n_svc_mem_z_gt3` (`0.0379`) — Số lượng service có RAM vượt ngưỡng `z > 3`

---

## 5. Hình ảnh trực quan kèm theo

- `ml/models/xgboost_tt_ss_to_ob_binary/confusion_matrix.png`
- `ml/models/xgboost_tt_ss_to_ob_binary/evaluation_metrics.png`
- `ml/models/xgboost_tt_ss_to_ob_binary/feature_importance.png`
