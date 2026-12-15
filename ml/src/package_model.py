"""Package trained XGBoost artifacts for Docker container builds and AWS S3 upload."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import tarfile
from typing import Optional, Sequence

INFERENCE_FILES = (
    "xgboost_rca_model.json",
    "xgboost_rca_model.ubj",
    "label_encoder.json",
    "feature_names.json",
    "default_baselines.json",
    "manifest.json",
)

ARCHIVE_EXTRA_FILES = (
    "evaluation_report.json",
    "confusion_matrix.png",
    "evaluation_metrics.png",
    "feature_importance.png",
)


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_model(
    model_dir: str = "ml/models/xgboost",
    api_model_dir: str = "rca-api/model",
    archive_path: str = "ml/artifacts/rca-xgboost-model.tar.gz",
) -> dict[str, str]:
    """Copy inference artifacts to rca-api/model and build a .tar.gz archive + sha256."""
    for fname in INFERENCE_FILES:
        src = os.path.join(model_dir, fname)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Missing required model artifact: {src}")

    os.makedirs(api_model_dir, exist_ok=True)
    for fname in INFERENCE_FILES:
        shutil.copy2(os.path.join(model_dir, fname), os.path.join(api_model_dir, fname))

    os.makedirs(os.path.dirname(os.path.abspath(archive_path)), exist_ok=True)
    with tarfile.open(archive_path, "w:gz") as tar:
        for fname in INFERENCE_FILES + ARCHIVE_EXTRA_FILES:
            src = os.path.join(model_dir, fname)
            if os.path.exists(src):
                tar.add(src, arcname=fname)

    checksum = _sha256_file(archive_path)
    sha_path = archive_path + ".sha256"
    with open(sha_path, "w", encoding="utf-8") as f:
        f.write(f"{checksum}  {os.path.basename(archive_path)}\n")

    print(f"[OK] Synced inference artifacts -> {api_model_dir}")
    print(f"[OK] Built model archive        -> {archive_path} ({os.path.getsize(archive_path)} bytes)")
    print(f"[OK] SHA-256                    -> {checksum}")
    return {
        "api_model_dir": api_model_dir,
        "archive_path": archive_path,
        "sha256_path": sha_path,
        "sha256": checksum,
    }


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Package XGBoost model for Docker & AWS.")
    parser.add_argument("--model-dir", default="ml/models/xgboost", help="Trained model directory")
    parser.add_argument("--api-model-dir", default="rca-api/model", help="Destination inside rca-api")
    parser.add_argument(
        "--archive-path",
        default="ml/artifacts/rca-xgboost-model.tar.gz",
        help="Output tar.gz archive path",
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    package_model(args.model_dir, args.api_model_dir, args.archive_path)


if __name__ == "__main__":
    main()
