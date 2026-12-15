# Build from the repository root, because the image needs code from rca-api/
# and ml/src/, plus the model exported by ML:
#     docker build -f rca-api/Dockerfile -t rca-api .
#
# The XGBoost model (ml/models/xgboost/, about 1.5 MB, committed in git)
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

# Exported model: the files the predictor loads, plus manifest.json for the version
COPY ml/models/xgboost/xgboost_rca_model.json \
     ml/models/xgboost/label_encoder.json \
     ml/models/xgboost/feature_names.json \
     ml/models/xgboost/manifest.json \
     ./ml/models/xgboost/

ENV ML_SRC_DIR=/app/ml/src
ENV MODEL_DIR=/app/ml/models/xgboost

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
