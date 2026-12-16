"""
GenomePredict India - Phase 5: dataset construction for the ML experiment.

Builds the labelled feature matrix from data already on disk, read-only.

The design is driven by the pre-training diagnostics
(src/ml/diagnose_features.py, results/ml_feature_diagnostics.json), which found:

  * ClinVar's own MC / CLNVC / review-status fields restate the label and must
    never be used as features.
  * SIFT and PolyPhen-2 are themselves pathogenicity predictors trained on
    curated sets, so predicting ClinVar with them is circular.
  * VEP consequence and impact are computed independently from sequence, but
    are almost collinear with the label because of how variants get submitted
    to ClinVar. They are kept, and the experiment measures how much a model
    adds over a single rule built on them.
  * The features available for every variant regardless of VEP carry almost no
    signal (every category's majority class is benign).

Three feature sets are therefore built and evaluated separately, so the
contribution of each kind of evidence is visible rather than blended.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED = os.path.join(PROJECT_ROOT, "dataset", "processed")
VARIANTS_DB = os.path.join(PROCESSED, "variants.db")
ANNOT_DB = os.path.join(PROCESSED, "annotations.db")

VT = {1: "SNV", 2: "Insertion", 3: "Deletion", 4: "MNV", 5: "Complex"}
REGION = {0: "Intergenic", 1: "Intronic", 2: "Exonic UTR/non-coding", 3: "Coding exon"}

# --------------------------------------------------------------------------
# Feature sets
# --------------------------------------------------------------------------

CONTEXT_CATEGORICAL = ["variant_type", "region_label", "gene_biotype", "indel_frame"]
CONTEXT_NUMERIC = ["abs_length_change", "n_genes"]

CONSEQUENCE_CATEGORICAL = ["vep_consequence", "vep_impact"]

PREDICTOR_CATEGORICAL = ["sift", "polyphen"]

FEATURE_SETS: dict[str, dict[str, Any]] = {
    "context_only": {
        "label": "Context only (no VEP)",
        "categorical": CONTEXT_CATEGORICAL,
        "numeric": CONTEXT_NUMERIC,
        "description": (
            "Variant type, genomic region, gene biotype, indel reading frame, "
            "length change and overlapping-gene count. Available for every "
            "labelled variant. The diagnostics predicted these carry almost no "
            "signal; this set tests that directly."
        ),
        "leakage_risk": "none",
    },
    "context_plus_consequence": {
        "label": "Context + VEP consequence",
        "categorical": CONTEXT_CATEGORICAL + CONSEQUENCE_CATEGORICAL,
        "numeric": CONTEXT_NUMERIC,
        "description": (
            "Adds VEP's predicted consequence term and impact rating, computed "
            "from sequence against Ensembl transcript models. Independent of "
            "ClinVar, but strongly collinear with the label through submission "
            "practice. This is the primary feature set."
        ),
        "leakage_risk": "indirect - collinear with the label via ClinVar submission practice",
    },
    "plus_circular_predictors": {
        "label": "+ SIFT / PolyPhen-2 (circular)",
        "categorical": CONTEXT_CATEGORICAL + CONSEQUENCE_CATEGORICAL + PREDICTOR_CATEGORICAL,
        "numeric": CONTEXT_NUMERIC,
        "description": (
            "Adds SIFT and PolyPhen-2. Reported for comparison only. Both are "
            "pathogenicity predictors trained on curated variant sets, so using "
            "them to predict ClinVar is self-referential. Any gain here must not "
            "be read as the model learning biology."
        ),
        "leakage_risk": "HIGH - circular predictors; comparison only",
    },
}

# Fields deliberately kept out, and why. Surfaced in the dashboard.
EXCLUDED_FEATURES = {
    "CLNSIG": "This is the label itself.",
    "MC (ClinVar molecular consequence)":
        "Shipped inside the ClinVar record alongside the label. Diagnostics measured "
        "0.6435 normalised mutual information and 96.8% single-rule accuracy - it "
        "restates the label.",
    "CLNVC (ClinVar variant type)":
        "Also supplied with the ClinVar record rather than derived independently.",
    "CLNREVSTAT / review stars":
        "A property of the assertion and its reviewers, not of the variant.",
    "CLNDN (reported conditions)":
        "Present only for variants asserted to cause a condition - near-perfect "
        "label leakage.",
    "Gene identity (gene name or Ensembl ID)":
        "Would let the model memorise which genes get sequenced and submitted, which "
        "is the ascertainment bias itself. Gene is used only to GROUP the splits.",
    "ClinVar variation ID / allele ID":
        "Record identifiers carry no biology and correlate with submission era.",
}


def _label_from_clnsig(s: pd.Series) -> pd.Series:
    low = s.fillna("").str.lower()
    return pd.Series(
        np.where(low.str.contains("conflict"), np.nan,
                 np.where(low.str.contains("pathogenic"), 1.0,
                          np.where(low.str.contains("benign"), 0.0, np.nan))),
        index=s.index)


def load_labelled(require_vep: bool = True) -> pd.DataFrame:
    """
    Build the labelled dataset.

    require_vep=True keeps only variants that have a VEP consequence, so every
    feature set is evaluated on exactly the same rows and the comparison between
    them is like-for-like.
    """
    if not os.path.exists(ANNOT_DB):
        raise SystemExit("ERROR: annotations.db missing. Run the Phase 3 pipeline.")

    conn = sqlite3.connect(f"file:{VARIANTS_DB}?mode=ro", uri=True)
    conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    conn.execute("PRAGMA query_only = ON")
    df = pd.read_sql_query("""
        SELECT  c.vid, c.clnsig,
                v.chrom, v.pos, v.ref, v.alt, v.vt,
                vg.region, vg.n_genes, vg.gidx,
                g.gene_name, g.biotype AS gene_biotype,
                p.impact AS vep_impact,
                p.most_severe_consequence AS vep_consequence,
                p.sift_prediction AS sift,
                p.polyphen_prediction AS polyphen
        FROM ann.clinvar c
        JOIN variants v               ON v.rowid = c.vid
        LEFT JOIN ann.variant_gene vg ON vg.vid = c.vid
        LEFT JOIN ann.genes g         ON g.gidx = vg.gidx
        LEFT JOIN ann.vep p           ON p.vid = c.vid
    """, conn)
    conn.close()

    df["label"] = _label_from_clnsig(df["clnsig"])
    df = df[df["label"].notna()].copy()
    df["label"] = df["label"].astype(int)

    df["variant_type"] = df["vt"].map(VT).fillna("Other")
    df["region_label"] = df["region"].map(REGION).fillna("Unannotated")
    df["gene_biotype"] = df["gene_biotype"].fillna("none")
    df["ref_len"] = df["ref"].str.len()
    df["alt_len"] = df["alt"].str.len()
    df["abs_length_change"] = (df["alt_len"] - df["ref_len"]).abs()
    df["n_genes"] = df["n_genes"].fillna(0).astype(int)

    is_indel = df["variant_type"].isin(["Insertion", "Deletion"])
    df["indel_frame"] = np.where(
        ~is_indel, "not_an_indel",
        np.where(df["abs_length_change"] % 3 != 0, "frame_shifting", "in_frame"))

    df["vep_consequence"] = df["vep_consequence"].fillna("not_annotated")
    df["vep_impact"] = df["vep_impact"].fillna("not_annotated")
    df["sift"] = df["sift"].fillna("not_available")
    df["polyphen"] = df["polyphen"].fillna("not_available")

    df["has_vep"] = (df["vep_impact"] != "not_annotated").astype(int)
    if require_vep:
        df = df[df["has_vep"] == 1].copy()

    # Gene is the grouping key for splitting, never a feature. Variants with no
    # gene get their own singleton group so they cannot straddle a split.
    df["group"] = df["gidx"].fillna(-1).astype(int)
    missing_gene = df["group"] < 0
    df.loc[missing_gene, "group"] = -(df.loc[missing_gene, "vid"].astype(int))

    return df.reset_index(drop=True)


def dataset_summary(df: pd.DataFrame) -> dict[str, Any]:
    pos = int(df["label"].sum())
    neg = int((df["label"] == 0).sum())
    chrom_counts = df.groupby("chrom")["label"].agg(["count", "sum"])
    return {
        "n_variants": int(len(df)),
        "pathogenic": pos,
        "benign": neg,
        "prevalence": round(pos / len(df), 6) if len(df) else 0,
        "imbalance_ratio": round(neg / pos, 2) if pos else None,
        "majority_class_accuracy": round(neg / len(df), 6) if len(df) else 0,
        "distinct_genes": int(df["group"].nunique()),
        "genes_with_pathogenic": int(df[df["label"] == 1]["group"].nunique()),
        "chromosomes": int(df["chrom"].nunique()),
        "per_chromosome": {
            str(k): {"n": int(v["count"]), "pathogenic": int(v["sum"])}
            for k, v in chrom_counts.to_dict("index").items()
        },
        "label_source": "NCBI ClinVar CLNSIG (pathogenic-ish vs benign-ish)",
        "excluded_label_classes": {
            "uncertain_significance": "no usable binary label",
            "conflicting": "submitters disagree; excluded rather than forced into a class",
        },
    }
