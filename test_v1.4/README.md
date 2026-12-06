# XGBoost cho Online Boutique & EKS (Nhãn nhị phân 0 / 1)

Model XGBoost (`binary:logistic`) dùng các đặc trưng hệ thống để phân loại trạng thái thành **2 nhãn số** theo chuẩn đầu vào XGBoost:
- `0`: Bình thường (`normal`)
- `1`: Có lỗi (`fault` — gộp các lỗi `cpu`, `mem`, `disk`, `delay`, `loss`, `socket`, hoặc `cpu_stress`, `payment_failure`, `db_slowness`, `memory_leak`, `network_latency` trên dataset nhóm)

*(Vẫn giữ tùy chọn `--label-mode multiclass` nếu cần phân loại nhiều lớp).*

## Cài thư viện

```bash
python -m pip install xgboost==3.4.1 numpy==2.5.5 pandas==3.1.2 scikit-learn==1.9.1 huggingface-hub==2.5.0 pyarrow==26.0.1 matplotlib==3.11.2 joblib==1.6.0
```

## Chạy dự đoán & train lại

### 1. Chạy trên toàn bộ RCAEval RE1-OB + RE2-OB (215 case, 390.270 dòng)
```bash
# Kiểm tra dự đoán trên model RE1+RE2 đã train sẵn
python ml/src/predict_xgboost.py --model-dir ml/models/xgboost_re1_re2 --csv ml/data/rcaeval_re1_re2_full_01.csv

# Train lại từ CSV đã tạo sẵn (không cần tải lại từ Hugging Face)
python ml/src/train_xgboost.py --data ml/data/rcaeval_re1_re2_full_01.csv --output-dir ml/models/chay_lai

# Hoặc tải & build lại toàn bộ RE1-OB + RE2-OB từ đầu
python ml/src/train_xgboost.py --fetch --dataset "RE1-OB,RE2-OB" --cases-per-fault 0 --max-samples 0 --data ml/data/rcaeval_re1_re2_full_01.csv --output-dir ml/models/xgboost_re1_re2
```

### 2. Chạy trên bộ mẫu 2.000 dòng (nhãn 0 / 1)
```bash
python ml/src/train_xgboost.py --output-dir ml/models/chay_lai
python ml/src/predict_xgboost.py --model-dir ml/models/chay_lai
```

### 3. Chạy trên dataset đồ án của nhóm (`ml/data/dataset_cleaned.csv`)
```bash
python ml/src/train_xgboost.py --data ml/data/dataset_cleaned.csv --output-dir ml/models/xgboost_group
python ml/src/predict_xgboost.py --model-dir ml/models/xgboost_group --csv ml/data/dataset_cleaned.csv
```

## Code và model

| File | Chức năng |
| --- | --- |
| `ml/src/rcaeval_loader.py` | Tải dữ liệu RCAEval (`RE1-OB`, `RE2-OB`, ...) và tạo 43 đặc trưng (mặc định nhãn `0`/`1`) |
| `ml/src/train_xgboost.py` | Train XGBoost (`binary:logistic`), đánh giá theo case/run và xuất model + CSV dự đoán |
| `ml/src/predict_xgboost.py` | Nạp model đã train và chạy kiểm tra dự đoán |
| `ml/models/xgboost_re1_re2/xgboost_rca_model.json` | Model RE1+RE2 đã train sẵn (nhãn `0`/`1`) |

## Xem kết quả test & file CSV đầu ra

- `ml/models/xgboost_re1_re2/evaluation_report.json`: kết quả đánh giá trên 54 case test (77.544 dòng) — Accuracy **98,89%**, Macro-F1 **0,9889**, ROC-AUC **0,9949**.
- `ml/models/xgboost_re1_re2/predictions_test_rows.csv`: chi tiết dự đoán từng dòng (`true_label`, `predicted_label`, `prob_0`, `prob_1`, `correct`).
- `ml/models/xgboost_re1_re2/case_predictions_summary.csv`: tổng hợp độ chính xác theo từng case trên tập test.
- `ml/models/xgboost_group/evaluation_report.json`: kết quả trên dataset của nhóm (`dataset_cleaned.csv`) — Accuracy **99,33%**, Macro-F1 **0,9882**, ROC-AUC **0,9998**.

> **Lưu ý Git:** Thư mục model & kết quả `ml/models/xgboost_re1_re2/` (~9 MB) đã được mở khóa trong `.gitignore` để push lên Git. File dữ liệu thô `ml/data/rcaeval_re1_re2_full_01.csv` (~260 MB) vượt giới hạn 100 MB của GitHub nên vẫn được ignore (chạy lệnh `--fetch` ở trên để tải/tạo lại trên máy).
