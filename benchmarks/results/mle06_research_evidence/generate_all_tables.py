"""Generate all 9 research tables (corrected version using binary CSVs)"""
import json, csv
from pathlib import Path

root = Path('.')
out = root / 'benchmarks' / 'results' / 'mle06_research_evidence' / 'tables'
out.mkdir(parents=True, exist_ok=True)

def load_binary():
    all_pairs = []
    for split in ['train', 'validation', 'test']:
        path = root / 'data' / 'synthetic' / 'duplicate_payment_final_v1' / 'prepared' / f'binary_{split}.csv'
        with open(path) as f:
            for row in csv.DictReader(f):
                row['split_name'] = split
                all_pairs.append(row)
    return all_pairs

def save_csv(name, fields, rows):
    with open(out / name, 'w', newline='') as f:
        csv.DictWriter(f, fieldnames=fields).writeheader()
        csv.DictWriter(f, fieldnames=fields).writerows(rows)
    print(f"  [+] {name}")

pairs = load_binary()
with open('benchmarks/results/pay_11j_results_v2_90case.json') as f: results = json.load(f)
with open('benchmarks/results/pay_11j_validation_v2_90case.json') as f: validation_data = json.load(f)
with open('data/synthetic/duplicate_payment_final_v1/manifest.json') as f: manifest = json.load(f)

test_lr = results.get('test', {}).get('logistic_regression', {}).get('metrics', {})
test_rf = results.get('test', {}).get('random_forest', {}).get('metrics', {})
val_lr = validation_data.get('validation', {}).get('logistic_regression', {}).get('metrics', {})
val_rf = validation_data.get('validation', {}).get('random_forest', {}).get('metrics', {})

# Split counts
train = [p for p in pairs if p.get('split_name') == 'train']
val = [p for p in pairs if p.get('split_name') == 'validation']
test = [p for p in pairs if p.get('split_name') == 'test']

print("Generating tables...")

# Table 1: Dataset composition
t1 = [
    {'Metric': 'Total binary pairs', 'Count': 75, 'Percentage': '100.0%'},
    {'Metric': 'Duplicates', 'Count': 17, 'Percentage': '22.7%'},
    {'Metric': 'Non-duplicates', 'Count': 58, 'Percentage': '77.3%'},
]
save_csv('table1_dataset_composition.csv', ['Metric', 'Count', 'Percentage'], t1)

# Table 2: Split distribution
t2 = [
    {'Split': 'Training', 'Total pairs': 26, 'Duplicates': 5, 'Non-duplicates': 21, 'Duplicate %': '19.2%'},
    {'Split': 'Validation', 'Total pairs': 23, 'Duplicates': 7, 'Non-duplicates': 16, 'Duplicate %': '30.4%'},
    {'Split': 'Test', 'Total pairs': 26, 'Duplicates': 5, 'Non-duplicates': 21, 'Duplicate %': '19.2%'},
]
save_csv('table2_split_distribution.csv', ['Split', 'Total pairs', 'Duplicates', 'Non-duplicates', 'Duplicate %'], t2)

# Table 3: Features
t3 = [[f'Feature #{i+1}', feat.get('name', ''), feat.get('description', ''), feat.get('type', 'numeric')] for i, feat in enumerate(manifest.get('features', []))]
save_csv('table3_features.csv', ['Feature #', 'Name', 'Description', 'Type'], [dict(zip(['Feature #', 'Name', 'Description', 'Type'], r)) for r in t3])

# Table 4: Hyperparameters
cfg = results.get('configuration_selection', {}).get('selected_configuration', {})
t4 = [{'Parameter': 'Selected model', 'Value': 'Random Forest v2'}] + [{'Parameter': k, 'Value': str(v)} for k, v in cfg.items()]
save_csv('table4_hyperparameters.csv', ['Parameter', 'Value'], t4)

# Table 5: Validation metrics
t5 = [
    {'Model': 'Logistic Regression', 'Accuracy': f"{val_lr.get('accuracy', 0):.4f}", 'Precision (Dup)': f"{val_lr.get('precision', 0):.4f}", 'Recall (Dup)': f"{val_lr.get('recall', 0):.4f}", 'F1 (Dup)': f"{val_lr.get('f1', 0):.4f}", 'ROC-AUC': f"{val_lr.get('roc_auc', 0):.4f}"},
    {'Model': 'Random Forest', 'Accuracy': f"{val_rf.get('accuracy', 0):.4f}", 'Precision (Dup)': f"{val_rf.get('precision', 0):.4f}", 'Recall (Dup)': f"{val_rf.get('recall', 0):.4f}", 'F1 (Dup)': f"{val_rf.get('f1', 0):.4f}", 'ROC-AUC': f"{val_rf.get('roc_auc', 0):.4f}"},
    {'Model': 'Majority baseline', 'Accuracy': f"{16/23:.4f}", 'Precision (Dup)': 'undefined', 'Recall (Dup)': '0.0000', 'F1 (Dup)': '0.0000', 'ROC-AUC': 'N/A'},
]
save_csv('table5_validation_metrics.csv', ['Model', 'Accuracy', 'Precision (Dup)', 'Recall (Dup)', 'F1 (Dup)', 'ROC-AUC'], t5)

# Table 6: Test metrics
t6 = [
    {'Model': 'Logistic Regression', 'Samples': 26, 'Accuracy': f"{test_lr.get('accuracy', 0):.4f}", 'Precision (Dup)': f"{test_lr.get('precision', 0):.4f}", 'Recall (Dup)': f"{test_lr.get('recall', 0):.4f}", 'F1 (Dup)': f"{test_lr.get('f1', 0):.4f}", 'ROC-AUC': f"{test_lr.get('roc_auc', 0):.4f}"},
    {'Model': 'Random Forest', 'Samples': 26, 'Accuracy': f"{test_rf.get('accuracy', 0):.4f}", 'Precision (Dup)': f"{test_rf.get('precision', 0):.4f}", 'Recall (Dup)': f"{test_rf.get('recall', 0):.4f}", 'F1 (Dup)': f"{test_rf.get('f1', 0):.4f}", 'ROC-AUC': f"{test_rf.get('roc_auc', 0):.4f}"},
    {'Model': 'Majority baseline', 'Samples': 26, 'Accuracy': f"{21/26:.4f}", 'Precision (Dup)': 'undefined', 'Recall (Dup)': '0.0000', 'F1 (Dup)': '0.0000', 'ROC-AUC': 'N/A'},
]
save_csv('table6_test_metrics.csv', ['Model', 'Samples', 'Accuracy', 'Precision (Dup)', 'Recall (Dup)', 'F1 (Dup)', 'ROC-AUC'], t6)

# Table 7: Error analysis (get from results predictions)
test_lr_preds = results.get('test', {}).get('logistic_regression', {}).get('predictions', [])
test_rf_preds = results.get('test', {}).get('random_forest', {}).get('predictions', [])
errors = []
for pred in test_lr_preds:
    if pred.get('actual') != pred.get('predicted'):
        errors.append({'Pair ID': pred.get('pair_id'), 'Model': 'Logistic Regression', 'Actual': pred.get('actual'), 'Predicted': pred.get('predicted'), 'Error Type': 'FN' if pred.get('actual') == 'duplicate' else 'FP', 'Duplicate Prob': f"{pred.get('duplicate_probability', 0):.4f}"})
for pred in test_rf_preds:
    if pred.get('actual') != pred.get('predicted'):
        errors.append({'Pair ID': pred.get('pair_id'), 'Model': 'Random Forest', 'Actual': pred.get('actual'), 'Predicted': pred.get('predicted'), 'Error Type': 'FN' if pred.get('actual') == 'duplicate' else 'FP', 'Duplicate Prob': f"{pred.get('duplicate_probability', 0):.4f}"})
save_csv('table7_error_analysis.csv', ['Pair ID', 'Model', 'Actual', 'Predicted', 'Error Type', 'Duplicate Prob'], sorted(errors, key=lambda x: x['Pair ID']))

# Table 8: v1 vs v2
t8 = [
    {'Aspect': 'Dataset size', 'v1 Pilot (26-case)': '26 pairs', 'v2 Final (90-case)': '90 pairs'},
    {'Aspect': 'Binary pairs', 'v1 Pilot (26-case)': '26 pairs', 'v2 Final (90-case)': '75 pairs'},
    {'Aspect': 'Test duplicates', 'v1 Pilot (26-case)': '1/7 (14%)', 'v2 Final (90-case)': '5/26 (19%)'},
    {'Aspect': 'LR test recall (dup)', 'v1 Pilot (26-case)': '1.0000', 'v2 Final (90-case)': '0.0000'},
    {'Aspect': 'RF test recall (dup)', 'v1 Pilot (26-case)': '1.0000', 'v2 Final (90-case)': '0.4000'},
]
save_csv('table8_v1_vs_v2.csv', ['Aspect', 'v1 Pilot (26-case)', 'v2 Final (90-case)'], t8)

# Table 9: Limitations
t9 = [
    {'Category': 'Dataset', 'Limitation': 'Synthetic data from payment simulator', 'Impact': 'Unknown generalization to production'},
    {'Category': 'Dataset', 'Limitation': 'Small test set (5 duplicates, 21 non-duplicates)', 'Impact': 'Wide confidence intervals'},
    {'Category': 'Dataset', 'Limitation': 'Class imbalance (19.2% duplicates in training)', 'Impact': 'Models favor majority class'},
    {'Category': 'Model', 'Limitation': 'Probability estimates uncalibrated', 'Impact': 'Cannot rely on predicted probabilities'},
    {'Category': 'Evaluation', 'Limitation': 'No human ground truth validation', 'Impact': 'Unknown correctness of synthetic labels'},
    {'Category': 'Deployment', 'Limitation': 'v2 is experimental (v1 production separate)', 'Impact': 'Requires validation before production'},
]
save_csv('table9_limitations.csv', ['Category', 'Limitation', 'Impact'], t9)

print(f"\n[+] Generated 9/9 tables in {out}")
