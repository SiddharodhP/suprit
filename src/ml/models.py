"""
GenomePredict India - Phase 5: baselines, models and metrics.

The two baselines matter more than the models here. The whole point of the
experiment is to find out whether a trained classifier adds anything over:

  * predicting the majority class for everything, and
  * one rule: "VEP calls this high-impact, so call it pathogenic".

If it does not, that is the result.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier
from sklearn.metrics import (
    accuracy_score, average_precision_score, balanced_accuracy_score,
    confusion_matrix, f1_score, precision_recall_curve, precision_score,
    recall_score, roc_auc_score, roc_curve,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

RANDOM_STATE = 42


# --------------------------------------------------------------------------
# Baselines
# --------------------------------------------------------------------------

class MajorityBaseline(BaseEstimator, ClassifierMixin):
    """Predict the training majority class for everything."""

    def fit(self, X, y):
        y = np.asarray(y)
        self.classes_ = np.unique(y)
        self.majority_ = int(np.bincount(y).argmax())
        self.prevalence_ = float(y.mean())
        return self

    def predict(self, X):
        return np.full(len(X), self.majority_, dtype=int)

    def predict_proba(self, X):
        p = np.full((len(X), 2), 0.0)
        p[:, 1] = self.prevalence_
        p[:, 0] = 1 - self.prevalence_
        return p


class OneRuleImpact(BaseEstimator, ClassifierMixin):
    """
    One rule: call a variant pathogenic when VEP rates its consequence HIGH.

    No fitting, no parameters, no learning. It exists so every model has to
    justify itself against a single line of domain logic.

    For ranking metrics it emits a three-level score (HIGH > MODERATE > rest)
    so PR-AUC and ROC-AUC are defined, and this is stated wherever it appears.
    """

    SCORES = {"HIGH": 1.0, "MODERATE": 0.5, "LOW": 0.0,
              "MODIFIER": 0.0, "not_annotated": 0.0}

    def __init__(self, column: str = "vep_impact"):
        self.column = column

    def fit(self, X, y=None):
        self.classes_ = np.array([0, 1])
        return self

    def _impact(self, X) -> pd.Series:
        if isinstance(X, pd.DataFrame):
            return X[self.column].astype(str)
        raise TypeError("OneRuleImpact needs a DataFrame carrying 'vep_impact'.")

    def predict(self, X):
        return (self._impact(X) == "HIGH").astype(int).to_numpy()

    def predict_proba(self, X):
        s = self._impact(X).map(self.SCORES).fillna(0.0).to_numpy()
        return np.column_stack([1 - s, s])


# --------------------------------------------------------------------------
# Preprocessing and model zoo
# --------------------------------------------------------------------------

def make_preprocessor(categorical: list[str], numeric: list[str]) -> ColumnTransformer:
    """
    One-hot for categoricals, standardised numerics.

    min_frequency folds rare consequence terms into an 'infrequent' bucket so a
    term seen twice cannot become a private channel to the label.
    """
    return ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="infrequent_if_exist",
                                  min_frequency=10, sparse_output=False), categorical),
            ("num", StandardScaler(), numeric),
        ],
        remainder="drop",
    )


def model_zoo(categorical: list[str], numeric: list[str]) -> dict[str, Any]:
    """Candidate models, each wrapped with its own preprocessing."""
    pre = lambda: make_preprocessor(categorical, numeric)  # noqa: E731
    return {
        "logistic_regression": Pipeline([
            ("pre", pre()),
            ("clf", LogisticRegression(max_iter=2000, class_weight="balanced",
                                       random_state=RANDOM_STATE)),
        ]),
        "random_forest": Pipeline([
            ("pre", pre()),
            ("clf", RandomForestClassifier(
                n_estimators=400, min_samples_leaf=2, n_jobs=-1,
                class_weight="balanced_subsample", random_state=RANDOM_STATE)),
        ]),
        "gradient_boosting": Pipeline([
            ("pre", pre()),
            ("clf", GradientBoostingClassifier(random_state=RANDOM_STATE)),
        ]),
        "decision_tree": Pipeline([
            ("pre", pre()),
            ("clf", DecisionTreeClassifier(
                max_depth=6, min_samples_leaf=10, class_weight="balanced",
                random_state=RANDOM_STATE)),
        ]),
        "svm_rbf": Pipeline([
            ("pre", pre()),
            ("clf", SVC(kernel="rbf", probability=True, class_weight="balanced",
                        random_state=RANDOM_STATE)),
        ]),
    }


# XGBoost appears in the brief as a candidate. It is not installed in this
# environment, and installing a new dependency was judged a worse trade than
# using the gradient-boosted model scikit-learn already provides: both are
# gradient-boosted decision-tree ensembles, and on a dataset this size and this
# shape the difference between them is far smaller than the gap between any
# model and the one-rule baseline. This is recorded rather than glossed over.
XGBOOST_NOTE = {
    "requested": "xgboost",
    "available": False,
    "substitute": "sklearn GradientBoostingClassifier",
    "why": ("Both are gradient-boosted decision-tree ensembles. Installing a new "
            "package was not justified for a difference far smaller than the gap "
            "between every model and the one-rule baseline."),
}


MODEL_NOTES = {
    "majority_baseline": {
        "why": "The floor. On a 12:1 imbalance, accuracy alone looks excellent here.",
        "limits": "Finds no pathogenic variant at all; recall is zero by construction.",
        "compute": "instant",
    },
    "one_rule_vep_impact": {
        "why": "A single line of domain logic. The real comparator for every model.",
        "limits": "Applies only where VEP annotated the variant; ignores everything else.",
        "compute": "instant",
    },
    "logistic_regression": {
        "why": "Interpretable coefficients and calibrated probabilities; well suited "
               "to a few thousand rows with one-hot features.",
        "limits": "Linear in the encoded features; cannot capture interactions unaided.",
        "compute": "seconds",
    },
    "random_forest": {
        "why": "Captures interactions between categorical features without tuning, "
               "and supplies permutation-based importances.",
        "limits": "Can overfit a small positive class; probabilities need care.",
        "compute": "under a minute",
    },
    "gradient_boosting": {
        "why": "Usually the strongest family on small tabular data. Stands in for "
               "XGBoost, which is not installed here.",
        "limits": "Least interpretable; most prone to fitting ascertainment artefacts.",
        "compute": "a minute or two",
    },
    "decision_tree": {
        "why": "A single readable tree - the closest a learned model gets to the "
               "hand-written rule it is being compared against.",
        "limits": "High variance; depth is capped at 6 to keep it from memorising.",
        "compute": "seconds",
    },
    "svm_rbf": {
        "why": "A different decision-boundary family entirely, so it checks whether "
               "the ceiling is set by the data rather than by one model type.",
        "limits": "Probabilities come from internal cross-validation and are slow to "
                  "fit; offers no interpretable feature attribution.",
        "compute": "a minute or two",
    },
}


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def evaluate(y_true, y_pred, y_score) -> dict[str, Any]:
    """Every metric the brief asks for, plus the confusion matrix."""
    y_true = np.asarray(y_true)
    y_pred = np.asarray(y_pred)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()

    out = {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "n": int(len(y_true)),
        "positives": int(y_true.sum()),
    }
    # AUCs are undefined when a fold holds only one class.
    if len(np.unique(y_true)) > 1 and y_score is not None:
        out["roc_auc"] = float(roc_auc_score(y_true, y_score))
        out["pr_auc"] = float(average_precision_score(y_true, y_score))
    else:
        out["roc_auc"] = None
        out["pr_auc"] = None
    out["prevalence"] = float(y_true.mean())
    return out


def curves(y_true, y_score, max_points: int = 120) -> dict[str, Any]:
    """ROC and precision-recall curves, thinned for the dashboard."""
    y_true = np.asarray(y_true)
    if len(np.unique(y_true)) < 2 or y_score is None:
        return {}

    def thin(a, b):
        if len(a) <= max_points:
            return list(map(float, a)), list(map(float, b))
        idx = np.linspace(0, len(a) - 1, max_points).astype(int)
        return list(map(float, np.asarray(a)[idx])), list(map(float, np.asarray(b)[idx]))

    fpr, tpr, _ = roc_curve(y_true, y_score)
    prec, rec, _ = precision_recall_curve(y_true, y_score)
    x1, y1 = thin(fpr, tpr)
    x2, y2 = thin(rec, prec)
    return {
        "roc": {"fpr": x1, "tpr": y1},
        "pr": {"recall": x2, "precision": y2},
        "prevalence": float(y_true.mean()),
    }


def best_threshold(y_true, y_score) -> float:
    """
    Threshold maximising F1, chosen on TRAINING predictions only.

    Picking it on the test set would be a quiet form of leakage, so the caller
    must pass cross-validated training scores.
    """
    y_true = np.asarray(y_true)
    if len(np.unique(y_true)) < 2:
        return 0.5
    prec, rec, thr = precision_recall_curve(y_true, y_score)
    f1 = np.divide(2 * prec * rec, prec + rec,
                   out=np.zeros_like(prec), where=(prec + rec) > 0)
    if len(thr) == 0:
        return 0.5
    return float(thr[min(int(np.argmax(f1)), len(thr) - 1)])
