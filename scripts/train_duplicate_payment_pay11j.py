"""Train the approved models on the final 90-case dataset without overwriting artifacts."""

import csv
import hashlib
import json
import sys
from pathlib import Path

import joblib
from sklearn.metrics import (
    accuracy_score, average_precision_score, confusion_matrix, f1_score,
    precision_score, recall_score, roc_auc_score,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.prepare_duplicate_payment_ml_datasets import FEATURE_COLUMNS
from scripts.train_duplicate_payment_baseline import load_split, prepare_features
from scripts.train_duplicate_payment_baseline import select_model as select_logistic
from scripts.train_duplicate_payment_random_forest import select_model as select_forest


DATASET = ROOT / "data" / "synthetic" / "duplicate_payment_final_v1"
RESULTS = ROOT / "benchmarks" / "results"
OUTPUTS = {
    "logistic_regression": RESULTS / "duplicate_payment_logistic_regression_v2_90case.joblib",
    "random_forest": RESULTS / "duplicate_payment_random_forest_v2_90case.joblib",
    "validation": RESULTS / "pay_11j_validation_v2_90case.json",
    "report": RESULTS / "pay_11j_results_v2_90case.json",
}
EXPECTED = {
    "train": {"duplicate": 5, "not_duplicate": 21},
    "validation": {"duplicate": 7, "not_duplicate": 16},
    "test": {"duplicate": 5, "not_duplicate": 21},
}
LIMITATIONS = [
    "The 90 candidate cases are synthetic, not a representative real-world sample.",
    "Five opposite-label feature-vector collision groups make some outcomes indistinguishable.",
    "Seven instalment cases use same-day payments.",
    "currencyMatch is true for every eligible feature row.",
    "paymentReferenceSimilarity and samePaymentRun contain missing values.",
    "Evidence is synthetic ground truth, not independently verified bank or authorization evidence.",
    "Neither real-world prevalence nor model calibration is established.",
    "The 26-row test split has only five duplicates; metrics are unstable and are not production accuracy.",
    "The final dataset is identical to the earlier 90-case pilot, not an independent sample.",
]


def load_checked(split):
    frame = load_split(DATASET / "prepared" / f"binary_{split}.csv", split)
    if frame["label"].value_counts().to_dict() != EXPECTED[split]:
        raise ValueError(f"{split} label counts do not match the approved dataset")
    return frame


def validate_membership(frames):
    with (DATASET / "pairs.csv").open(newline="", encoding="utf-8") as stream:
        pairs = list(csv.DictReader(stream))
    if len(pairs) != 90 or sum(row["label"] == "uncertain" for row in pairs) != 15:
        raise ValueError("Unexpected candidate or uncertain count")
    for split, frame in frames.items():
        expected = {
            row["pair_id"] for row in pairs
            if row["split_name"] == split and row["eligibility"] == "eligible"
            and row["label"] in ("duplicate", "not_duplicate")
        }
        if set(frame["pair_id"]) != expected:
            raise ValueError(f"{split} membership differs from eligible binary pairs")


def evaluate_once(model, features, labels, frame):
    predictions = model.predict(features)
    probabilities = model.predict_proba(features)[:, 1]
    metrics = {
        "confusion_matrix": confusion_matrix(labels, predictions, labels=[0, 1]).tolist(),
        "accuracy": float(accuracy_score(labels, predictions)),
        "precision": float(precision_score(labels, predictions, zero_division=0)),
        "recall": float(recall_score(labels, predictions, zero_division=0)),
        "f1": float(f1_score(labels, predictions, zero_division=0)),
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "average_precision": float(average_precision_score(labels, probabilities)),
    }
    rows = [
        {
            "pair_id": row.pair_id, "actual": row.label,
            "predicted": "duplicate" if int(prediction) else "not_duplicate",
            "duplicate_probability": float(probability),
        }
        for row, prediction, probability in zip(
            frame.itertuples(index=False), predictions, probabilities
        )
    ]
    return {"metrics": metrics, "predictions": rows}


def choose_model(evaluations):
    def rank(name):
        metrics = evaluations[name]["metrics"]
        return (
            metrics["f1"], metrics["recall"],
            -metrics["confusion_matrix"][0][1],
            int(name == "logistic_regression"),
        )
    return max(evaluations, key=rank)


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def main():
    existing = [str(path) for path in OUTPUTS.values() if path.exists()]
    if existing:
        raise FileExistsError(f"Refusing to overwrite PAY-11J outputs: {existing}")
    train = load_checked("train")
    validation = load_checked("validation")
    validate_membership({"train": train, "validation": validation})
    x_train, y_train = prepare_features(train)
    x_validation, y_validation = prepare_features(validation)
    logistic, lr_selection = select_logistic(x_train, y_train, x_validation, y_validation)
    forest, rf_selection = select_forest(x_train, y_train, x_validation, y_validation)
    models = {"logistic_regression": logistic, "random_forest": forest}
    validation_results = {
        name: evaluate_once(model, x_validation, y_validation, validation)
        for name, model in models.items()
    }
    choice = choose_model(validation_results)
    validation_record = {
        "dataset": str(DATASET.relative_to(ROOT)),
        "feature_columns": list(FEATURE_COLUMNS),
        "split_counts": EXPECTED,
        "selection_policy": (
            "Highest validation duplicate F1, then recall, then fewest false positives; "
            "prefer logistic regression on a remaining tie. Predictions require human review."
        ),
        "selected_model": choice,
        "configuration_selection": {
            "logistic_regression": lr_selection,
            "random_forest": rf_selection,
        },
        "validation": validation_results,
        "limitations": LIMITATIONS,
    }
    write_json(OUTPUTS["validation"], validation_record)
    for name, model in models.items():
        with OUTPUTS[name].open("xb") as stream:
            joblib.dump(model, stream)

    test = load_checked("test")
    validate_membership({"test": test})
    x_test, y_test = prepare_features(test)
    test_results = {
        name: evaluate_once(model, x_test, y_test, test)
        for name, model in models.items()
    }
    report = {
        **validation_record,
        "test": test_results,
        "model_artifacts": {
            name: {
                "path": str(OUTPUTS[name].relative_to(ROOT)),
                "sha256": hashlib.sha256(OUTPUTS[name].read_bytes()).hexdigest(),
            }
            for name in models
        },
    }
    write_json(OUTPUTS["report"], report)
    print(json.dumps({
        "selected_model": choice,
        "validation": {name: result["metrics"] for name, result in validation_results.items()},
        "test": {name: result["metrics"] for name, result in test_results.items()},
    }, indent=2))


if __name__ == "__main__":
    main()
