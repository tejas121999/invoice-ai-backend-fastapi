"""Duplicate-payment model inference using validated production allocations."""

from typing import Any
from decimal import Decimal
from math import isfinite
from numbers import Real

import pandas as pd
from fastapi import HTTPException
from sqlalchemy.orm import Session
from starlette import status

from app.ml.model_loader import (
    MODEL_ARTIFACTS,
    get_duplicate_payment_models,
)
from app.services.production_pair_feature_adapter import (
    APPROVED_FEATURE_NAMES,
    generate_production_pair_features,
)


PROBABILITY_WARNING = (
    "These model probability estimates are preliminary and are not calibrated "
    "for real-world duplicate-payment risk. They must not be treated as guaranteed "
    "confidence."
)
BOOLEAN_FEATURES = {"exactAmountMatch", "currencyMatch", "paidAmountMatch", "samePaymentRun"}


def _python_scalar(value: Any) -> Any:
    item = getattr(value, "item", None)
    if callable(item):
        return item()
    return value


def _class_key(class_value: Any) -> str:
    return str(_python_scalar(class_value))


def _prediction_label(class_value: Any) -> str:
    normalized = _python_scalar(class_value)
    if normalized in (0, "0", "not_duplicate", "not duplicate"):
        return "Not Duplicate"
    if normalized in (1, "1", "duplicate"):
        return "Duplicate"
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={
            "message": "ML model returned an unmapped class label.",
            "class_value": _class_key(class_value),
        },
    )


def _model_metadata(loaded: dict[str, Any]) -> dict[str, Any]:
    metadata = loaded["metadata"]
    return {
        "artifact_name": metadata["artifact_name"],
        "feature_count": metadata["feature_count"],
        "feature_names": list(metadata["feature_names"]),
        "feature_contract_valid": metadata["feature_contract_valid"],
        "classes": [_python_scalar(value) for value in metadata["classes"]],
    }


def _ordered_feature_frame(adapter_result: dict[str, Any]) -> pd.DataFrame:
    feature_names = adapter_result.get("feature_names")
    features = adapter_result.get("features")
    if feature_names != list(APPROVED_FEATURE_NAMES):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "Feature adapter returned an invalid feature order.",
                "expected_feature_names": list(APPROVED_FEATURE_NAMES),
                "actual_feature_names": feature_names,
            },
        )
    if not isinstance(features, dict) or tuple(features) != APPROVED_FEATURE_NAMES:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "Feature adapter returned an invalid feature dictionary.",
                "expected_feature_names": list(APPROVED_FEATURE_NAMES),
                "actual_feature_names": (
                    list(features) if isinstance(features, dict) else None
                ),
            },
        )
    for name, value in features.items():
        if value is None:
            continue
        valid = (
            isinstance(value, bool) if name in BOOLEAN_FEATURES
            else isinstance(value, (Real, Decimal)) and not isinstance(value, bool)
            and isfinite(value)
        )
        if not valid:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"message": "Feature adapter returned an invalid feature value.",
                        "feature_name": name},
            )
    return pd.DataFrame(
        [[features[name] for name in APPROVED_FEATURE_NAMES]],
        columns=list(APPROVED_FEATURE_NAMES),
    )


def _predict_with_model(
    model_key: str,
    loaded: dict[str, Any],
    feature_frame: pd.DataFrame,
) -> dict[str, Any]:
    _, model_name = MODEL_ARTIFACTS[model_key]
    model = loaded["model"]
    try:
        predictions = model.predict(feature_frame)
        probabilities = model.predict_proba(feature_frame)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "ML model prediction failed.",
                "model_name": model_name,
                "artifact_name": loaded["metadata"]["artifact_name"],
            },
        ) from exc

    try:
        if len(predictions) != 1 or len(probabilities) != 1:
            raise ValueError("Model did not return one prediction row")
        classes = list(model.classes_)
        if len(classes) == 0 or len(probabilities[0]) != len(classes):
            raise ValueError("Model probability columns do not match classes")
        predicted_class = _python_scalar(predictions[0])
        if not any(predicted_class == _python_scalar(value) for value in classes):
            raise ValueError("Predicted class is not present in model classes")
        probability_estimates = {
            _class_key(class_value): float(probability)
            for class_value, probability in zip(classes, probabilities[0])
        }
        label = _prediction_label(predicted_class)
        for class_value in classes:
            _prediction_label(class_value)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "ML model output could not be mapped to class labels.",
                "model_name": model_name,
                "artifact_name": loaded["metadata"]["artifact_name"],
            },
        ) from exc

    return {
        "model_name": model_name,
        "predicted_class": predicted_class,
        "label": label,
        "class_probability_estimates": probability_estimates,
        "probability_warning": PROBABILITY_WARNING,
        "model_metadata": _model_metadata(loaded),
    }


def predict_duplicate_payment(
    db: Session,
    first_allocation_id: int,
    second_allocation_id: int,
) -> dict[str, Any]:
    """Run independent LR and RF predictions for two validated allocations."""
    loaded_models = get_duplicate_payment_models()
    adapter_result = generate_production_pair_features(
        db,
        first_allocation_id,
        second_allocation_id,
    )
    feature_frame = _ordered_feature_frame(adapter_result)

    return {
        "first_allocation_id": adapter_result["first_allocation_id"],
        "second_allocation_id": adapter_result["second_allocation_id"],
        "features": adapter_result["features"],
        "missing_feature_inputs": adapter_result["missing_feature_inputs"],
        "logistic_regression": _predict_with_model(
            "logistic_regression",
            loaded_models["logistic_regression"],
            feature_frame,
        ),
        "random_forest": _predict_with_model(
            "random_forest",
            loaded_models["random_forest"],
            feature_frame,
        ),
    }
