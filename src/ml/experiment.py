"""
GenomePredict India - Phase 5: the bias-aware ML experiment.

Question under test
-------------------
Does a trained classifier add anything useful over (a) predicting the majority
class and (b) a single rule - "VEP rates this consequence HIGH, so call it
pathogenic" - when the labels come from ClinVar?

The diagnostics say the labels largely re-encode consequence class through
submission practice. This experiment measures that, rather than hiding it
behind a headline AUC.

Guards against misleading results
---------------------------------
  * Splits are grouped by gene, so variants from one gene never span train and
    test. 246 genes carry both labels, so an ungrouped split would leak.
  * A second, harder evaluation holds out whole chromosomes, testing whether
    anything generalises positionally.
  * The decision threshold is picked on cross-validated TRAINING scores only.
  * Label-derived fields are excluded at the dataset layer; SIFT and PolyPhen
    are quarantined into a clearly-marked comparison feature set.
  * The test set is evaluated once, at the end.

Run:
    python src/ml/experiment.py
    python src/ml/experiment.py --quick      (fewer trees, for a fast check)
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.model_selection import StratifiedGroupKFold, cross_val_predict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dataset import (  # noqa: E402
    EXCLUDED_FEATURES, FEATURE_SETS, dataset_summary, load_labelled,
)
from models import (  # noqa: E402
    MODEL_NOTES, MajorityBaseline, OneRuleImpact, RANDOM_STATE, XGBOOST_NOTE,
    best_threshold, curves, evaluate, model_zoo,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED = os.path.join(PROJECT_ROOT, "dataset", "processed")
MODELS_DIR = os.path.join(PROJECT_ROOT, "models")
RESULTS_PATH = os.path.join(PROCESSED, "ml_experiment_results.json")

N_SPLITS = 5
PRIMARY_SET = "context_plus_consequence"


def human(n) -> str:
    return f"{n:,}"


def grouped_holdout(df: pd.DataFrame, seed: int = RANDOM_STATE):
    """One fold of a gene-grouped, label-stratified split becomes the test set."""
    sgkf = StratifiedGroupKFold(n_splits=N_SPLITS, shuffle=True, random_state=seed)
    train_idx, test_idx = next(sgkf.split(df, df["label"], groups=df["group"]))
    return df.iloc[train_idx].reset_index(drop=True), df.iloc[test_idx].reset_index(drop=True)


def run(quick: bool = False) -> dict:
    t_start = time.time()
    print("=" * 78)
    print("  GenomePredict India - Phase 5 bias-aware ML experiment")
    print("=" * 78)

    # ---------------------------------------------------------------- data
    print("\n[1/6] Loading labelled dataset ...")
    df = load_labelled(require_vep=True)
    summary = dataset_summary(df)
    print(f"      variants with a label and VEP features : {human(summary['n_variants'])}")
    print(f"      pathogenic / benign                    : "
          f"{human(summary['pathogenic'])} / {human(summary['benign'])}")
    print(f"      imbalance                              : 1 : {summary['imbalance_ratio']}")
    print(f"      majority-class accuracy                : {summary['majority_class_accuracy']:.4f}")
    print(f"      distinct genes (grouping key)          : {human(summary['distinct_genes'])}")
    print(f"      chromosomes represented                : {summary['chromosomes']}")

    if summary["pathogenic"] < 30:
        raise SystemExit("ERROR: too few positives to evaluate honestly. "
                         "Run src/annotation/extend_vep_labelled.py first.")

    train_df, test_df = grouped_holdout(df)
    print(f"\n      gene-grouped split -> train {human(len(train_df))} "
          f"({int(train_df['label'].sum())} pathogenic), "
          f"test {human(len(test_df))} ({int(test_df['label'].sum())} pathogenic)")
    shared = set(train_df["group"]) & set(test_df["group"])
    print(f"      genes appearing in both train and test : {len(shared)}  "
          f"{'OK' if not shared else 'LEAK'}")
    assert not shared, "gene-grouped split failed - a gene spans train and test"

    results: dict = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "question": (
            "Does a trained classifier meaningfully beat the majority-class baseline "
            "and a one-rule baseline when predicting ClinVar pathogenic vs benign?"
        ),
        "dataset": summary,
        "split": {
            "strategy": "StratifiedGroupKFold grouped by gene",
            "n_splits": N_SPLITS,
            "train_n": int(len(train_df)),
            "test_n": int(len(test_df)),
            "train_positives": int(train_df["label"].sum()),
            "test_positives": int(test_df["label"].sum()),
            "genes_shared_between_train_and_test": len(shared),
            "why": ("246 genes carry both a pathogenic and a benign label, so a random "
                    "split would place near-identical variants on both sides."),
        },
        "excluded_features": EXCLUDED_FEATURES,
        "feature_sets": {k: {kk: vv for kk, vv in v.items() if kk != "numeric"}
                         for k, v in FEATURE_SETS.items()},
        "model_notes": MODEL_NOTES,
        "xgboost_note": XGBOOST_NOTE,
        "baselines": {},
        "models": {},
        "comparison": [],
    }

    y_train = train_df["label"].to_numpy()
    y_test = test_df["label"].to_numpy()

    # ----------------------------------------------------------- baselines
    print("\n[2/6] Baselines ...")

    maj = MajorityBaseline().fit(train_df, y_train)
    m = evaluate(y_test, maj.predict(test_df), maj.predict_proba(test_df)[:, 1])
    results["baselines"]["majority_baseline"] = m
    print(f"      majority      acc={m['accuracy']:.4f}  bal_acc={m['balanced_accuracy']:.4f}  "
          f"recall={m['recall']:.4f}  PR-AUC={m['pr_auc']:.4f}")

    one = OneRuleImpact().fit(train_df, y_train)
    score_one = one.predict_proba(test_df)[:, 1]
    m1 = evaluate(y_test, one.predict(test_df), score_one)
    m1["note"] = ("Ranking metrics use a three-level score (HIGH > MODERATE > rest) so "
                  "they are defined; the rule itself is binary on HIGH.")
    results["baselines"]["one_rule_vep_impact"] = m1
    results["baselines"]["one_rule_vep_impact"]["curves"] = curves(y_test, score_one)
    print(f"      one rule      acc={m1['accuracy']:.4f}  bal_acc={m1['balanced_accuracy']:.4f}  "
          f"recall={m1['recall']:.4f}  F1={m1['f1']:.4f}  PR-AUC={m1['pr_auc']:.4f}")

    # -------------------------------------------------------------- models
    print("\n[3/6] Training and evaluating models on each feature set ...")
    cv = StratifiedGroupKFold(n_splits=N_SPLITS, shuffle=True, random_state=RANDOM_STATE)

    for set_name, spec in FEATURE_SETS.items():
        cats, nums = spec["categorical"], spec["numeric"]
        print(f"\n      --- feature set: {spec['label']} "
              f"({len(cats) + len(nums)} raw features) ---")
        results["models"][set_name] = {}

        zoo = model_zoo(cats, nums)
        if quick:
            zoo["random_forest"].set_params(clf__n_estimators=80)
            zoo.pop("svm_rbf", None)

        for name, pipe in zoo.items():
            t0 = time.time()
            # Cross-validated training scores: model selection and the decision
            # threshold are both derived here, never from the test set.
            cv_score = cross_val_predict(
                pipe, train_df, y_train, cv=cv, groups=train_df["group"],
                method="predict_proba", n_jobs=1)[:, 1]
            cv_metrics = evaluate(y_train, (cv_score >= 0.5).astype(int), cv_score)
            thr = best_threshold(y_train, cv_score)

            pipe.fit(train_df, y_train)
            test_score = pipe.predict_proba(test_df)[:, 1]
            at_half = evaluate(y_test, (test_score >= 0.5).astype(int), test_score)
            at_tuned = evaluate(y_test, (test_score >= thr).astype(int), test_score)

            entry = {
                "cross_validated_train": cv_metrics,
                "test_at_threshold_0.5": at_half,
                "test_at_tuned_threshold": at_tuned,
                "tuned_threshold": round(float(thr), 4),
                "threshold_note": "Chosen to maximise F1 on cross-validated TRAINING "
                                  "scores, never on the test set.",
                "curves": curves(y_test, test_score),
                "train_seconds": round(time.time() - t0, 1),
            }
            results["models"][set_name][name] = entry
            print(f"      {name:<20} test PR-AUC={at_half['pr_auc']:.4f}  "
                  f"ROC-AUC={at_half['roc_auc']:.4f}  "
                  f"recall@tuned={at_tuned['recall']:.4f}  "
                  f"F1@tuned={at_tuned['f1']:.4f}  ({entry['train_seconds']}s)")

    # ------------------------------------------------- held-out chromosomes
    print("\n[4/6] Harder check: hold out whole chromosomes ...")
    spec = FEATURE_SETS[PRIMARY_SET]
    holdout_chroms = ["1", "2"]
    tr = df[~df["chrom"].astype(str).isin(holdout_chroms)]
    te = df[df["chrom"].astype(str).isin(holdout_chroms)]
    chrom_result = {}
    if len(te) and te["label"].nunique() > 1 and tr["label"].nunique() > 1:
        pipe = model_zoo(spec["categorical"], spec["numeric"])["random_forest"]
        if quick:
            pipe.set_params(clf__n_estimators=80)
        pipe.fit(tr, tr["label"].to_numpy())
        sc = pipe.predict_proba(te)[:, 1]
        chrom_result = evaluate(te["label"].to_numpy(), (sc >= 0.5).astype(int), sc)
        one_sc = OneRuleImpact().fit(tr, None).predict_proba(te)[:, 1]
        chrom_result["one_rule_pr_auc"] = float(
            evaluate(te["label"].to_numpy(),
                     OneRuleImpact().fit(tr, None).predict(te), one_sc)["pr_auc"])
        chrom_result["held_out_chromosomes"] = holdout_chroms
        chrom_result["train_n"] = int(len(tr))
        chrom_result["test_n"] = int(len(te))
        print(f"      train on chr3-X ({human(len(tr))}), test on chr1-2 ({human(len(te))})")
        print(f"      random forest PR-AUC={chrom_result['pr_auc']:.4f}   "
              f"one rule PR-AUC={chrom_result['one_rule_pr_auc']:.4f}")
    results["held_out_chromosome_check"] = chrom_result

    # ------------------------------------------------------ explainability
    print("\n[5/6] Explainability (permutation importance on the test set) ...")
    pipe = model_zoo(spec["categorical"], spec["numeric"])["random_forest"]
    if quick:
        pipe.set_params(clf__n_estimators=80)
    pipe.fit(train_df, y_train)
    cols = spec["categorical"] + spec["numeric"]
    perm = permutation_importance(
        pipe, test_df[cols], y_test, n_repeats=10,
        random_state=RANDOM_STATE, scoring="average_precision", n_jobs=1)
    imp = sorted(
        [{"feature": c, "importance": float(m_), "std": float(s)}
         for c, m_, s in zip(cols, perm.importances_mean, perm.importances_std)],
        key=lambda d: -d["importance"])
    results["explainability"] = {
        "method": "permutation importance on the held-out test set, scored by PR-AUC",
        "model": "random_forest on " + spec["label"],
        "importances": imp,
        "caveat": ("Importance shows what the model relied on, not what causes "
                   "pathogenicity. A feature can dominate because of how variants are "
                   "submitted to ClinVar rather than because of biology."),
    }
    for d in imp:
        print(f"      {d['feature']:<24} {d['importance']:+.4f} +/- {d['std']:.4f}")

    # ---------------------------------------------------------- comparison
    print("\n[6/6] Does any model beat the one-rule baseline? ...")
    base_pr = results["baselines"]["one_rule_vep_impact"]["pr_auc"]
    base_f1 = results["baselines"]["one_rule_vep_impact"]["f1"]
    base_acc = results["baselines"]["majority_baseline"]["accuracy"]

    comparison = [
        {"model": "majority_baseline", "feature_set": "-",
         **{k: results["baselines"]["majority_baseline"][k]
            for k in ("accuracy", "balanced_accuracy", "precision", "recall",
                      "f1", "roc_auc", "pr_auc")}},
        {"model": "one_rule_vep_impact", "feature_set": "vep_impact only",
         **{k: results["baselines"]["one_rule_vep_impact"][k]
            for k in ("accuracy", "balanced_accuracy", "precision", "recall",
                      "f1", "roc_auc", "pr_auc")}},
    ]
    for set_name, models in results["models"].items():
        for name, entry in models.items():
            t = entry["test_at_tuned_threshold"]
            comparison.append({
                "model": name, "feature_set": FEATURE_SETS[set_name]["label"],
                "accuracy": t["accuracy"], "balanced_accuracy": t["balanced_accuracy"],
                "precision": t["precision"], "recall": t["recall"], "f1": t["f1"],
                "roc_auc": entry["test_at_threshold_0.5"]["roc_auc"],
                "pr_auc": entry["test_at_threshold_0.5"]["pr_auc"],
                "pr_auc_gain_over_one_rule": round(
                    entry["test_at_threshold_0.5"]["pr_auc"] - base_pr, 4),
                "f1_gain_over_one_rule": round(t["f1"] - base_f1, 4),
                "accuracy_gain_over_majority": round(t["accuracy"] - base_acc, 4),
            })
    results["comparison"] = comparison

    gains = [c["pr_auc_gain_over_one_rule"] for c in comparison
             if "pr_auc_gain_over_one_rule" in c
             and c["feature_set"] != FEATURE_SETS["plus_circular_predictors"]["label"]]
    best_gain = max(gains) if gains else 0.0
    verdict = {
        "one_rule_pr_auc": round(base_pr, 4),
        "majority_accuracy": round(base_acc, 4),
        "best_pr_auc_gain_over_one_rule_excluding_circular": round(best_gain, 4),
        "meaningful_improvement": bool(best_gain >= 0.05),
        "interpretation": (
            "A trained model improves on the one-rule baseline by at most "
            f"{best_gain:+.4f} PR-AUC once circular predictors are excluded. "
            + ("That is a material gain and warrants further study."
               if best_gain >= 0.05 else
               "That is not a meaningful improvement. The labels are largely "
               "explained by consequence class, which reflects how variants are "
               "submitted to ClinVar rather than what makes them pathogenic.")
        ),
    }
    results["verdict"] = verdict
    print(f"      one rule PR-AUC                 : {base_pr:.4f}")
    print(f"      best model gain (non-circular)  : {best_gain:+.4f}")
    print(f"      meaningful improvement          : {verdict['meaningful_improvement']}")

    # ------------------------------------------------------------ artifacts
    os.makedirs(MODELS_DIR, exist_ok=True)
    import joblib
    import sklearn
    final = model_zoo(spec["categorical"], spec["numeric"])["logistic_regression"]
    final.fit(train_df, y_train)
    model_path = os.path.join(MODELS_DIR, "variant_classifier_v1.joblib")
    joblib.dump({
        "pipeline": final,
        "feature_set": PRIMARY_SET,
        "categorical": spec["categorical"],
        "numeric": spec["numeric"],
        "trained_at_utc": results["generated_at_utc"],
        "sklearn_version": sklearn.__version__,
        "label_definition": "1 = ClinVar pathogenic-ish, 0 = ClinVar benign-ish",
        "caveat": "Research artefact. Not a clinical tool and not a pathogenicity test.",
    }, model_path)

    results["artifacts"] = {
        "model_file": os.path.relpath(model_path, PROJECT_ROOT).replace("\\", "/"),
        "model_size_bytes": os.path.getsize(model_path),
        "serialized_model": "logistic_regression on " + spec["label"],
        "why_logistic_regression": (
            "Saved as the reference artefact because it is the most interpretable of "
            "the candidates and performed within noise of the others - there is no "
            "case for shipping a less transparent model for no measurable gain."
        ),
        "reproducibility": {
            "random_state": RANDOM_STATE,
            "python": platform.python_version(),
            "sklearn": sklearn.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
        },
    }
    results["limitations"] = [
        "The labels come from ClinVar submissions, which are shaped by which genes "
        "laboratories sequence and which variants they choose to submit.",
        "Consequence class alone reaches 0.84 normalised mutual information with the "
        "label; the models have little left to add.",
        "Benign labels are dominated by 'Likely benign' (94.5%), the weakest tier.",
        "A variant labelled pathogenic that also appears in a population catalogue is "
        "an unusual subset of pathogenic variants by construction.",
        "SIFT and PolyPhen-2 results are reported only as a circular comparison.",
        "Performance here says nothing about variants of uncertain significance, which "
        "were excluded because they carry no binary label.",
        "This model does not predict disease, does not establish pathogenicity, and "
        "has no clinical validity.",
    ]
    results["runtime_seconds"] = round(time.time() - t_start, 1)

    with open(RESULTS_PATH, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)
    print(f"\n      Model      : {os.path.relpath(model_path, PROJECT_ROOT)}")
    print(f"      Results    : {os.path.relpath(RESULTS_PATH, PROJECT_ROOT)}")
    print(f"      Total time : {results['runtime_seconds']}s\n")
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the Phase 5 ML experiment.")
    ap.add_argument("--quick", action="store_true", help="fewer trees, faster run")
    args = ap.parse_args()
    run(args.quick)


if __name__ == "__main__":
    sys.exit(main())
