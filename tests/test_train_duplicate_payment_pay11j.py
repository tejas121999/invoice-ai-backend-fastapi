import tempfile
import unittest
from pathlib import Path

import pandas as pd

from scripts.train_duplicate_payment_pay11j import choose_model, evaluate_once, write_json


class Pay11JTests(unittest.TestCase):
    def test_selection_prioritizes_f1_then_recall_and_false_positives(self):
        def result(f1, recall, false_positives):
            return {"metrics": {
                "f1": f1, "recall": recall,
                "confusion_matrix": [[0, false_positives], [0, 0]],
            }}
        scores = {
            "logistic_regression": result(0.5, 0.4, 1),
            "random_forest": result(0.6, 0.3, 5),
        }
        self.assertEqual(choose_model(scores), "random_forest")
        scores["logistic_regression"] = result(0.6, 0.3, 5)
        self.assertEqual(choose_model(scores), "logistic_regression")
        scores["random_forest"] = result(0.6, 0.3, 4)
        self.assertEqual(choose_model(scores), "random_forest")

    def test_output_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            write_json(path, {"original": True})
            with self.assertRaises(FileExistsError):
                write_json(path, {"replacement": True})
            self.assertIn("original", path.read_text(encoding="utf-8"))

    def test_evaluation_records_one_prediction_per_pair(self):
        class FakeModel:
            def predict(self, features):
                return [0, 1]

            def predict_proba(self, features):
                import numpy as np
                return np.array([[0.8, 0.2], [0.1, 0.9]])

        frame = pd.DataFrame({
            "pair_id": ["a", "b"], "label": ["not_duplicate", "duplicate"],
        })
        result = evaluate_once(FakeModel(), frame, pd.Series([0, 1]), frame)
        self.assertEqual(result["metrics"]["confusion_matrix"], [[1, 0], [0, 1]])
        self.assertEqual([row["pair_id"] for row in result["predictions"]], ["a", "b"])
        self.assertEqual(result["metrics"]["average_precision"], 1.0)


if __name__ == "__main__":
    unittest.main()
