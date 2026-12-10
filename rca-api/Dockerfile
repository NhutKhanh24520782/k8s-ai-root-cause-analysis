# Build from the repository root, because the image needs code from rca-api/
# and ml/src/, plus the model exported by ML:
#     docker build -f rca-api/Dockerfile -t rca-api .
#
# The XGBoost model (ml/models/xgboost_re1_re2/, about 0.6 MB, committed in git)
# is baked into the image: a new model means a new image tag.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY rca-api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# API code
COPY rca-api/main.py rca-api/schemas.py rca-api/inference.py ./

# Inference code handed over by ML
COPY ml/src/predict_xgboost.py ml/src/rcaeval_loader.py ./ml/src/

# Exported model (only the files the predictor loads)
COPY ml/models/xgboost_re1_re2/xgboost_rca_model.json \
     ml/models/xgboost_re1_re2/label_encoder.json \
     ml/models/xgboost_re1_re2/feature_names.json \
     ./ml/models/xgboost_re1_re2/

ENV ML_SRC_DIR=/app/ml/src
ENV MODEL_DIR=/app/ml/models/xgboost_re1_re2

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
