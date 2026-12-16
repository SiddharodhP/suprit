"""
GenomePredict India - Phase 5 test suite.

The tests that matter most here are the guards: that label-derived fields can
never reach a model, that gene-grouped splits really are disjoint, and that the
reported numbers come from the artefacts rather than from prose.

Run:
    python src/ml/test_ml.py
    python src/ml/test_ml.py --api      (also exercise the endpoints)

Plain `python`, not `python -I`: scikit-learn lives in site-packages.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import unittest
import urllib.request
from datetime import datetime, timezone

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dataset import (  # noqa: E402
    EXCLUDED_FEATURES, FEATURE_SETS, dataset_summary, load_labelled,
)
from models import (  # noqa: E402
    MajorityBaseline, OneRuleImpact, best_threshold, curves, evaluate,
    make_preprocessor, model_zoo,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED = os.path.join(PROJECT_ROOT, "dataset", "processed")
RESULTS_PATH = os.path.join(PROCESSED, "ml_experiment_results.json")
MODEL_PATH = os.path.join(PROJECT_ROOT, "models", "variant_classifier_v1.joblib")
REPORT_PATH = os.path.join(PROJECT_ROOT, "results", "ml_test_report.json")

API_BASE = "http://127.0.0.1:8000"
TEST_API = False

# Anything in here appearing as a model feature would mean the model can read
# the answer instead of learning. Checked literally against the feature lists.
#
# Some names must match exactly rather than as a substring: 'region_label' is
# the genomic region, not the target, and 'mc' would otherwise match any word
# containing those two letters.
FORBIDDEN_SUBSTRINGS = ["clnsig", "clnrevstat", "review_star", "clndn", "clnvc",
                        "variation_id", "allele_id", "gene_name", "gene_id", "gidx"]
FORBIDDEN_EXACT = ["mc", "label", "y", "target", "clinvar_class"]


# ==========================================================================
# Leakage guards
# ==========================================================================

class TestLeakageGuards(unittest.TestCase):

    def test_no_feature_set_contains_a_label_derived_field(self):
        for name, spec in FEATURE_SETS.items():
            for col in spec["categorical"] + spec["numeric"]:
                low = col.lower()
                for bad in FORBIDDEN_SUBSTRINGS:
                    self.assertNotIn(
                        bad, low, f"feature set '{name}' exposes '{col}' (matched '{bad}')")
                for bad in FORBIDDEN_EXACT:
                    self.assertNotEqual(
                        low, bad, f"feature set '{name}' exposes the target field '{col}'")

    def test_gene_identity_is_not_a_feature(self):
        for name, spec in FEATURE_SETS.items():
            cols = spec["categorical"] + spec["numeric"]
            self.assertNotIn("gene_name", cols, name)
            self.assertNotIn("gene_id", cols, name)
            self.assertNotIn("gidx", cols, name)

    def test_exclusion_list_documents_every_major_leak(self):
        joined = " ".join(EXCLUDED_FEATURES.keys()).lower()
        for must in ("clnsig", "mc", "clnvc", "review", "gene identity"):
            self.assertIn(must, joined, f"'{must}' is not documented as excluded")

    def test_circular_predictors_are_isolated(self):
        """SIFT and PolyPhen may appear only in the set marked as circular."""
        for name, spec in FEATURE_SETS.items():
            cols = set(spec["categorical"])
            if {"sift", "polyphen"} & cols:
                self.assertEqual(name, "plus_circular_predictors", name)
                self.assertIn("HIGH", spec["leakage_risk"])


# ==========================================================================
# Dataset
# ==========================================================================

def have_db() -> bool:
    return os.path.exists(os.path.join(PROCESSED, "annotations.db"))


@unittest.skipUnless(have_db(), "annotations.db not present")
class TestDataset(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.df = load_labelled(require_vep=True)

    def test_labels_are_binary_and_complete(self):
        self.assertTrue(set(self.df["label"].unique()) <= {0, 1})
        self.assertEqual(int(self.df["label"].isna().sum()), 0)

    def test_conflicting_assertions_are_excluded(self):
        low = self.df["clnsig"].fillna("").str.lower()
        self.assertEqual(int(low.str.contains("conflict").sum()), 0,
                         "conflicting assertions must not be forced into a class")

    def test_uncertain_assertions_are_excluded(self):
        low = self.df["clnsig"].fillna("").str.lower()
        self.assertEqual(int(low.str.contains("uncertain").sum()), 0)

    def test_every_row_has_a_group(self):
        self.assertEqual(int(self.df["group"].isna().sum()), 0)

    def test_require_vep_filters_correctly(self):
        self.assertEqual(int((self.df["vep_impact"] == "not_annotated").sum()), 0)

    def test_no_duplicate_variants(self):
        self.assertEqual(int(self.df["vid"].duplicated().sum()), 0)

    def test_summary_matches_the_frame(self):
        s = dataset_summary(self.df)
        self.assertEqual(s["n_variants"], len(self.df))
        self.assertEqual(s["pathogenic"], int(self.df["label"].sum()))
        self.assertAlmostEqual(s["majority_class_accuracy"],
                               1 - self.df["label"].mean(), places=6)

    def test_all_feature_columns_exist(self):
        for name, spec in FEATURE_SETS.items():
            for col in spec["categorical"] + spec["numeric"]:
                self.assertIn(col, self.df.columns, f"{name} needs '{col}'")

    def test_no_missing_values_in_features(self):
        for spec in FEATURE_SETS.values():
            for col in spec["categorical"] + spec["numeric"]:
                self.assertEqual(int(self.df[col].isna().sum()), 0,
                                 f"'{col}' has missing values after preparation")


@unittest.skipUnless(have_db(), "annotations.db not present")
class TestSplitting(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from experiment import grouped_holdout
        cls.df = load_labelled(require_vep=True)
        cls.train, cls.test = grouped_holdout(cls.df)
        cls.grouped_holdout = staticmethod(grouped_holdout)

    def test_no_gene_spans_train_and_test(self):
        shared = set(self.train["group"]) & set(self.test["group"])
        self.assertEqual(shared, set(),
                         "a gene appearing on both sides would leak near-identical variants")

    def test_no_variant_appears_twice(self):
        both = set(self.train["vid"]) & set(self.test["vid"])
        self.assertEqual(both, set())

    def test_split_covers_every_row(self):
        self.assertEqual(len(self.train) + len(self.test), len(self.df))

    def test_both_sides_contain_positives(self):
        self.assertGreater(int(self.train["label"].sum()), 0)
        self.assertGreater(int(self.test["label"].sum()), 0)

    def test_split_is_reproducible(self):
        tr2, te2 = self.grouped_holdout(self.df)
        self.assertEqual(list(self.test["vid"]), list(te2["vid"]))


# ==========================================================================
# Models and metrics
# ==========================================================================

class TestBaselines(unittest.TestCase):

    def test_majority_baseline_predicts_one_class(self):
        X = pd.DataFrame({"a": range(10)})
        y = np.array([0] * 9 + [1])
        m = MajorityBaseline().fit(X, y)
        self.assertTrue((m.predict(X) == 0).all())
        self.assertAlmostEqual(float(m.predict_proba(X)[0, 1]), 0.1)

    def test_one_rule_flags_high_impact_only(self):
        X = pd.DataFrame({"vep_impact": ["HIGH", "MODERATE", "LOW", "MODIFIER"]})
        r = OneRuleImpact().fit(X, None)
        self.assertEqual(list(r.predict(X)), [1, 0, 0, 0])

    def test_one_rule_scores_are_ordered(self):
        X = pd.DataFrame({"vep_impact": ["HIGH", "MODERATE", "LOW"]})
        s = OneRuleImpact().fit(X, None).predict_proba(X)[:, 1]
        self.assertGreater(s[0], s[1])
        self.assertGreater(s[1], s[2])

    def test_one_rule_learns_nothing(self):
        """It must behave identically whatever it is fitted on."""
        X = pd.DataFrame({"vep_impact": ["HIGH", "LOW"]})
        a = OneRuleImpact().fit(X, np.array([1, 0])).predict(X)
        b = OneRuleImpact().fit(X, np.array([0, 1])).predict(X)
        self.assertEqual(list(a), list(b))


class TestMetrics(unittest.TestCase):

    def test_evaluate_against_a_hand_computed_case(self):
        y_true = np.array([1, 1, 0, 0, 0, 0])
        y_pred = np.array([1, 0, 1, 0, 0, 0])
        m = evaluate(y_true, y_pred, y_pred.astype(float))
        self.assertEqual(m["confusion_matrix"],
                         {"tn": 3, "fp": 1, "fn": 1, "tp": 1})
        self.assertAlmostEqual(m["precision"], 0.5)
        self.assertAlmostEqual(m["recall"], 0.5)
        self.assertAlmostEqual(m["f1"], 0.5)
        self.assertAlmostEqual(m["accuracy"], 4 / 6)
        self.assertAlmostEqual(m["balanced_accuracy"], (0.5 + 0.75) / 2)

    def test_auc_is_none_when_one_class_only(self):
        m = evaluate(np.zeros(5, dtype=int), np.zeros(5, dtype=int), np.zeros(5))
        self.assertIsNone(m["roc_auc"])
        self.assertIsNone(m["pr_auc"])

    def test_pr_auc_of_a_perfect_ranking_is_one(self):
        y = np.array([0, 0, 1, 1])
        m = evaluate(y, y, np.array([0.1, 0.2, 0.9, 0.95]))
        self.assertAlmostEqual(m["pr_auc"], 1.0, places=6)

    def test_curves_are_thinned_and_bounded(self):
        rng = np.random.default_rng(0)
        y = rng.integers(0, 2, 500)
        s = rng.random(500)
        c = curves(y, s, max_points=50)
        self.assertLessEqual(len(c["roc"]["fpr"]), 50)
        self.assertTrue(all(0 <= v <= 1 for v in c["pr"]["precision"]))

    def test_threshold_selection_returns_a_probability(self):
        rng = np.random.default_rng(1)
        y = rng.integers(0, 2, 200)
        s = rng.random(200)
        self.assertTrue(0.0 <= best_threshold(y, s) <= 1.0)


class TestPreprocessing(unittest.TestCase):

    def test_rare_categories_are_folded_together(self):
        """A term seen twice must not become a private channel to the label."""
        df = pd.DataFrame({
            "vep_consequence": ["missense_variant"] * 40 + ["ultra_rare_term"] * 2,
            "abs_length_change": [0] * 42,
        })
        pre = make_preprocessor(["vep_consequence"], ["abs_length_change"])
        out = pre.fit_transform(df)
        self.assertEqual(out.shape[0], 42)
        names = list(pre.named_transformers_["cat"].get_feature_names_out())
        self.assertTrue(any("infrequent" in n for n in names),
                        "min_frequency should bucket the rare term")

    def test_unseen_category_does_not_crash_prediction(self):
        train = pd.DataFrame({"vep_impact": ["HIGH"] * 20 + ["LOW"] * 20,
                              "n_genes": [1] * 40})
        pre = make_preprocessor(["vep_impact"], ["n_genes"]).fit(train)
        out = pre.transform(pd.DataFrame({"vep_impact": ["SOMETHING_NEW"], "n_genes": [1]}))
        self.assertEqual(out.shape[0], 1)

    def test_model_zoo_builds_all_candidates(self):
        zoo = model_zoo(["vep_impact"], ["n_genes"])
        self.assertEqual(set(zoo), {"logistic_regression", "random_forest",
                                    "gradient_boosting", "decision_tree", "svm_rbf"})

    def test_every_candidate_exposes_probabilities(self):
        """PR-AUC needs scores, so every model must support predict_proba."""
        for name, pipe in model_zoo(["vep_impact"], ["n_genes"]).items():
            self.assertTrue(hasattr(pipe, "predict_proba"), name)


# ==========================================================================
# Artefacts produced by the experiment
# ==========================================================================

def have_results() -> bool:
    return os.path.exists(RESULTS_PATH)


@unittest.skipUnless(have_results(), "experiment has not been run")
class TestExperimentArtifacts(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(RESULTS_PATH, encoding="utf-8") as fh:
            cls.r = json.load(fh)

    def test_results_contain_the_required_sections(self):
        for k in ("dataset", "split", "baselines", "models", "comparison",
                  "verdict", "explainability", "limitations", "artifacts",
                  "excluded_features"):
            self.assertIn(k, self.r, k)

    def test_both_baselines_are_reported(self):
        self.assertIn("majority_baseline", self.r["baselines"])
        self.assertIn("one_rule_vep_impact", self.r["baselines"])

    def test_majority_baseline_has_zero_recall(self):
        self.assertAlmostEqual(self.r["baselines"]["majority_baseline"]["recall"], 0.0)

    def test_split_had_no_shared_genes(self):
        self.assertEqual(self.r["split"]["genes_shared_between_train_and_test"], 0)

    def test_every_required_metric_is_present(self):
        for row in self.r["comparison"]:
            for metric in ("accuracy", "balanced_accuracy", "precision",
                           "recall", "f1", "roc_auc", "pr_auc"):
                self.assertIn(metric, row, f"{row['model']} missing {metric}")

    def test_verdict_is_consistent_with_the_comparison_table(self):
        """The headline gain must match what the table actually shows."""
        circular = self.r["feature_sets"]["plus_circular_predictors"]["label"]
        gains = [c["pr_auc_gain_over_one_rule"] for c in self.r["comparison"]
                 if "pr_auc_gain_over_one_rule" in c and c["feature_set"] != circular]
        self.assertAlmostEqual(
            self.r["verdict"]["best_pr_auc_gain_over_one_rule_excluding_circular"],
            max(gains), places=4)

    def test_verdict_flag_matches_its_own_threshold(self):
        gain = self.r["verdict"]["best_pr_auc_gain_over_one_rule_excluding_circular"]
        self.assertEqual(self.r["verdict"]["meaningful_improvement"], bool(gain >= 0.05))

    def test_circular_set_is_labelled_as_such(self):
        self.assertIn("HIGH", self.r["feature_sets"]["plus_circular_predictors"]
                      ["leakage_risk"])

    def test_no_clinical_claim_anywhere_in_the_results(self):
        blob = json.dumps(self.r).lower()
        for phrase in ("diagnos", "clinically validated", "predicts disease",
                       "treatment recommendation"):
            if phrase in blob:
                # Permitted only inside an explicit denial.
                self.assertTrue(
                    any(neg in blob for neg in ("not a clinical", "no clinical validity",
                                                "does not predict disease",
                                                "not a pathogenicity",
                                                "not a diagnostic")),
                    f"'{phrase}' appears without a disclaimer")

    def test_limitations_mention_submission_bias(self):
        blob = " ".join(self.r["limitations"]).lower()
        self.assertIn("submi", blob)


@unittest.skipUnless(os.path.exists(MODEL_PATH), "no serialised model")
class TestSerializedModel(unittest.TestCase):

    def test_model_loads_and_predicts(self):
        import joblib
        bundle = joblib.load(MODEL_PATH)
        self.assertIn("pipeline", bundle)
        self.assertIn("caveat", bundle)
        row = pd.DataFrame([{
            "variant_type": "SNV", "region_label": "Coding exon",
            "gene_biotype": "protein_coding", "indel_frame": "not_an_indel",
            "vep_consequence": "stop_gained", "vep_impact": "HIGH",
            "abs_length_change": 0, "n_genes": 1,
        }])
        p = bundle["pipeline"].predict_proba(row)[0, 1]
        self.assertTrue(0.0 <= p <= 1.0)

    def test_high_impact_scores_above_synonymous(self):
        """A sanity check on direction, not a claim about biology."""
        import joblib
        pipe = joblib.load(MODEL_PATH)["pipeline"]
        base = {"variant_type": "SNV", "region_label": "Coding exon",
                "gene_biotype": "protein_coding", "indel_frame": "not_an_indel",
                "abs_length_change": 0, "n_genes": 1}
        hi = pipe.predict_proba(pd.DataFrame([{**base, "vep_impact": "HIGH",
                                               "vep_consequence": "stop_gained"}]))[0, 1]
        lo = pipe.predict_proba(pd.DataFrame([{**base, "vep_impact": "LOW",
                                               "vep_consequence": "synonymous_variant"}]))[0, 1]
        self.assertGreater(hi, lo)


# ==========================================================================
# API
# ==========================================================================

def api_up() -> bool:
    try:
        with urllib.request.urlopen(API_BASE + "/api/health", timeout=5) as r:
            return r.status == 200
    except Exception:       # noqa: BLE001
        return False


class TestAPI(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if not TEST_API:
            raise unittest.SkipTest("pass --api to test the running server")
        if not api_up():
            raise unittest.SkipTest(f"no server at {API_BASE}")

    def get(self, path):
        with urllib.request.urlopen(API_BASE + path, timeout=90) as r:
            self.assertEqual(r.status, 200, path)
            return json.loads(r.read())

    def test_ml_endpoints(self):
        self.assertTrue(self.get("/api/ml/status")["experiment_present"])
        r = self.get("/api/ml/results")
        self.assertIn("verdict", r)
        self.get("/api/ml/diagnostics")

    def test_inspector_tracks_impact(self):
        base = ("variant_type=SNV&region_label=Coding+exon&gene_biotype=protein_coding"
                "&indel_frame=not_an_indel&abs_length_change=0&n_genes=1")
        hi = self.get(f"/api/ml/inspect?{base}&vep_impact=HIGH&vep_consequence=stop_gained")
        lo = self.get(f"/api/ml/inspect?{base}&vep_impact=LOW&vep_consequence=synonymous_variant")
        self.assertGreater(hi["model_probability_pathogenic_label"],
                           lo["model_probability_pathogenic_label"])
        self.assertIn("what_this_is_not", hi)

    def test_earlier_phases_still_work(self):
        for p in ("/api/summary", "/api/annotation/status", "/api/priority/summary",
                  "/api/variants?chrom=1&page_size=3"):
            self.get(p)


# ==========================================================================

def main() -> int:
    global TEST_API
    ap = argparse.ArgumentParser(description="Phase 5 test suite.")
    ap.add_argument("--api", action="store_true")
    args = ap.parse_args()
    TEST_API = args.api

    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tests_run": result.testsRun,
        "passed": result.testsRun - len(result.failures) - len(result.errors)
                  - len(result.skipped),
        "failures": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped),
        "failure_details": [{"test": str(t), "message": m.strip().splitlines()[-1]}
                            for t, m in result.failures + result.errors],
    }
    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(f"\nReport: {os.path.relpath(REPORT_PATH, PROJECT_ROOT)}")
    print(f"  run={report['tests_run']} passed={report['passed']} "
          f"failed={report['failures']} errors={report['errors']} "
          f"skipped={report['skipped']}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
