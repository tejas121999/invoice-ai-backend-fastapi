"""Cached loading and contract validation for trained duplicate-payment models."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
from fastapi import HTTPException
from starlette import status

from app.services.production_pair_feature_adapter import APPROVED_FEATURE_NAMES


PROJECT_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = PROJECT_ROOT / "benchmarks" / "results"
MODEL_ARTIFACTS = {
    "logistic_regression": (
        "duplicate_payment_logistic_regression.joblib",
        "Logistic Regression",
    ),
    "random_forest": (
        "duplicate_payment_random_forest.joblib",
        "Random Forest",
    ),
}
EXPECTED_FEATURE_COUNT = 13


def _model_feature_names(model: Any) -> tuple[str, ...] | None:
    feature_names = getattr(model, "feature_names_in_", None)
    if feature_names is None and hasattr(model, "named_steps"):
        for step_name in ("imputer", "scaler", "classifier"):
            step = model.named_steps.get(step_name)
            feature_names = getattr(step, "feature_names_in_", None)
            if feature_names is not None:
                break
    if feature_names is None:
        return None
    return tuple(str(name) for name in feature_names)


def _model_feature_count(model: Any) -> int | None:
    count = getattr(model, "n_features_in_", None)
    if count is None and hasattr(model, "named_steps"):
        for step_name in ("imputer", "scaler", "classifier"):
            step = model.named_steps.get(step_name)
            count = getattr(step, "n_features_in_", None)
            if count is not None:
                break
    try:
        return int(count) if count is not None else None
    except (TypeError, ValueError):
        return None


def _model_classes(model: Any) -> list[Any] | None:
    classes = getattr(model, "classes_", None)
    if classes is None and hasattr(model, "named_steps"):
        classes = getattr(model.named_steps.get("classifier"), "classes_", None)
    if classes is None:
        return None
    return list(classes)


def validate_model_contract(model: Any, artifact_name: str) -> dict[str, Any]:
    feature_names = _model_feature_names(model)
    feature_count = _model_feature_count(model)
    classes = _model_classes(model)

    if feature_count != EXPECTED_FEATURE_COUNT:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "ML model feature contract is invalid.",
                "artifact_name": artifact_name,
                "expected_feature_count": EXPECTED_FEATURE_COUNT,
                "actual_feature_count": feature_count,
            },
        )
    if feature_names is None or feature_names != tuple(APPROVED_FEATURE_NAMES):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "ML model feature names or order are invalid.",
                "artifact_name": artifact_name,
                "expected_feature_names": list(APPROVED_FEATURE_NAMES),
                "actual_feature_names": (
                    list(feature_names) if feature_names is not None else None
                ),
            },
        )
    if not callable(getattr(model, "predict", None)) or not callable(
        getattr(model, "predict_proba", None)
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "ML model does not expose required prediction methods.",
                "artifact_name": artifact_name,
            },
        )
    if not classes:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "ML model class labels are unavailable.",
                "artifact_name": artifact_name,
            },
        )

    return {
        "artifact_name": artifact_name,
        "feature_count": feature_count,
        "feature_names": list(feature_names),
        "feature_contract_valid": True,
        "classes": classes,
    }


@lru_cache(maxsize=None)
def load_model_artifact(artifact_path: str, artifact_name: str) -> dict[str, Any]:
    path = Path(artifact_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "ML model artifact is unavailable.",
                "artifact_name": artifact_name,
            },
        )
    try:
        model = joblib.load(path)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "ML model artifact could not be loaded.",
                "artifact_name": artifact_name,
            },
        ) from exc

    metadata = validate_model_contract(model, artifact_name)
    return {"model": model, "metadata": metadata}


def get_duplicate_payment_model(model_key: str) -> dict[str, Any]:
    try:
        artifact_name, _ = MODEL_ARTIFACTS[model_key]
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "Unknown duplicate-payment model.",
                "model_key": model_key,
            },
        ) from exc
    return load_model_artifact(str(RESULTS_DIR / artifact_name), artifact_name)


def get_duplicate_payment_models() -> dict[str, dict[str, Any]]:
    return {
        model_key: get_duplicate_payment_model(model_key)
        for model_key in MODEL_ARTIFACTS
    }


def clear_model_cache() -> None:
    load_model_artifact.cache_clear()


def get_logistic_regression_model() -> dict[str, Any]:
    return get_duplicate_payment_model("logistic_regression")


def get_random_forest_model() -> dict[str, Any]:
    return get_duplicate_payment_model("random_forest")
