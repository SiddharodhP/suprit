"""
GenomePredict India - Phase 5, pre-training diagnostics.

Investigates the candidate training data BEFORE any model is built, to answer
one question: would a classifier trained on these labels learn biology, or
would it learn how variants get submitted to ClinVar?

No model is trained here. Everything below is contingency tables, association
measures and conditional breakdowns computed from data already on disk. Nothing
is modified; every database is opened read-only.

Run:
    python src/ml/diagnose_features.py

(Plain `python`, not `python -I`: this uses scikit-learn's mutual-information
metric, which lives in site-packages.)
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sklearn.metrics import mutual_info_score

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED = os.path.join(PROJECT_ROOT, "dataset", "processed")
VARIANTS_DB = os.path.join(PROCESSED, "variants.db")
ANNOT_DB = os.path.join(PROCESSED, "annotations.db")
REPORT = os.path.join(PROJECT_ROOT, "results", "ml_feature_diagnostics.json")

VT = {1: "SNV", 2: "Insertion", 3: "Deletion", 4: "MNV", 5: "Complex"}
REGION = {0: "Intergenic", 1: "Intronic", 2: "Exonic UTR/non-coding", 3: "Coding exon"}

report: dict = {"generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def rule(title: str) -> None:
    print()
    print("=" * 78)
    print("  " + title)
    print("=" * 78)


def load() -> pd.DataFrame:
    """Build the candidate training table. Read-only."""
    conn = sqlite3.connect(f"file:{VARIANTS_DB}?mode=ro", uri=True)
    conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    conn.execute("PRAGMA query_only = ON")

    df = pd.read_sql_query("""
        SELECT
            c.vid, c.clnsig, c.clnrevstat, c.review_stars, c.clnvc, c.mc,
            v.chrom, v.pos, v.ref, v.alt, v.vt,
            vg.region, vg.n_genes, vg.gidx,
            g.gene_name, g.biotype, g.start AS gene_start, g.end AS gene_end,
            p.impact AS vep_impact, p.most_severe_consequence AS vep_csq,
            p.sift_prediction AS sift, p.polyphen_prediction AS polyphen,
            p.amino_acids
        FROM ann.clinvar c
        JOIN variants v         ON v.rowid = c.vid
        LEFT JOIN ann.variant_gene vg ON vg.vid = c.vid
        LEFT JOIN ann.genes g   ON g.gidx = vg.gidx
        LEFT JOIN ann.vep p     ON p.vid = c.vid
    """, conn)
    conn.close()

    s = df["clnsig"].fillna("").str.lower()
    df["label"] = np.where(
        s.str.contains("conflict"), np.nan,
        np.where(s.str.contains("pathogenic"), 1.0,
                 np.where(s.str.contains("benign"), 0.0, np.nan)))
    df["variant_type"] = df["vt"].map(VT)
    df["region_label"] = df["region"].map(REGION)
    df["ref_len"] = df["ref"].str.len()
    df["alt_len"] = df["alt"].str.len()
    df["length_change"] = df["alt_len"] - df["ref_len"]
    df["abs_length_change"] = df["length_change"].abs()
    df["is_indel"] = (df["variant_type"].isin(["Insertion", "Deletion"])).astype(int)
    # An indel whose length is not a multiple of three shifts the reading frame.
    df["frameshift_length"] = np.where(
        df["is_indel"] == 1, (df["abs_length_change"] % 3 != 0).astype(int), -1)
    df["has_vep"] = df["vep_impact"].notna().astype(int)
    return df


def crosstab(df: pd.DataFrame, col: str, title: str, note: str = "") -> dict:
    sub = df[df["label"].notna()]
    ct = pd.crosstab(sub[col].fillna("(none)"), sub["label"])
    for c in (0.0, 1.0):
        if c not in ct.columns:
            ct[c] = 0
    ct = ct[[1.0, 0.0]]
    ct.columns = ["pathogenic", "benign"]
    ct["total"] = ct.sum(axis=1)
    ct["pct_path"] = (ct["pathogenic"] / ct["total"] * 100).round(1)
    ct = ct.sort_values("total", ascending=False)

    print(f"\n  {title}")
    if note:
        print(f"  ({note})")
    print(f"    {'value':<34} {'path':>6} {'benign':>8} {'total':>8} {'%path':>7}  purity")
    for idx, r in ct.iterrows():
        pure = ""
        if r["total"] >= 20:
            if r["pathogenic"] == 0:
                pure = "  <- 100% benign"
            elif r["benign"] == 0:
                pure = "  <- 100% pathogenic"
        print(f"    {str(idx):<34} {int(r['pathogenic']):>6} {int(r['benign']):>8} "
              f"{int(r['total']):>8} {r['pct_path']:>6.1f}%{pure}")
    return {str(k): {kk: (int(vv) if kk != "pct_path" else float(vv))
                     for kk, vv in v.items()} for k, v in ct.to_dict("index").items()}


def association(df: pd.DataFrame, col: str) -> dict:
    """
    How much does one feature tell us about the label?

    Reported as normalised mutual information (0 = nothing, 1 = the feature
    determines the label) plus the accuracy and recall a single best-guess-per-
    category rule would reach. This is arithmetic on a contingency table, not a
    trained model.
    """
    sub = df[df["label"].notna() & df[col].notna()]
    if sub.empty or sub[col].nunique() < 2:
        return {}
    x = sub[col].astype(str)
    y = sub["label"].astype(int)

    mi = mutual_info_score(x, y)
    p = y.mean()
    h_y = -(p * np.log(p) + (1 - p) * np.log(1 - p)) if 0 < p < 1 else 0.0
    nmi = mi / h_y if h_y else 0.0

    # Best achievable by predicting each category's majority class.
    ct = pd.crosstab(x, y)
    correct = ct.max(axis=1).sum()
    acc = correct / len(sub)
    tp = ct[1].where(ct[1] > ct.get(0, 0), 0).sum() if 1 in ct.columns else 0
    recall = tp / y.sum() if y.sum() else 0.0

    return {
        "n": int(len(sub)),
        "normalised_mutual_information": round(float(nmi), 4),
        "single_rule_accuracy": round(float(acc), 4),
        "single_rule_recall_on_pathogenic": round(float(recall), 4),
        "categories": int(x.nunique()),
    }


def main() -> int:
    print("GenomePredict India - Phase 5 pre-training feature diagnostics")
    print("No model is trained. All databases opened read-only.")

    df = load()
    lab = df[df["label"].notna()].copy()

    # ---------------------------------------------------------------- 1
    rule("1. LABEL POOL AND CLASS DISTRIBUTION")
    print(f"\n  ClinVar-matched variants in the catalogue : {len(df):,}")
    print(f"  Usable binary labels (pathogenic/benign)  : {len(lab):,}")
    print(f"    pathogenic : {int(lab['label'].sum()):,}")
    print(f"    benign     : {int((lab['label'] == 0).sum()):,}")
    print(f"    imbalance  : 1 : {int((lab['label'] == 0).sum() / lab['label'].sum())}")
    excluded = df[df["label"].isna()]
    print(f"  Excluded (no usable binary label)         : {len(excluded):,}")
    print(f"    uncertain significance : "
          f"{int(excluded['clnsig'].fillna('').str.lower().str.contains('uncertain').sum()):,}")
    print(f"    conflicting            : "
          f"{int(excluded['clnsig'].fillna('').str.lower().str.contains('conflict').sum()):,}")

    print("\n  Label granularity (the raw assertions behind the two classes):")
    for v, n in lab["clnsig"].value_counts().items():
        print(f"    {v:<46} {n:>6}")

    report["class_distribution"] = {
        "clinvar_matched": int(len(df)),
        "binary_labelled": int(len(lab)),
        "pathogenic": int(lab["label"].sum()),
        "benign": int((lab["label"] == 0).sum()),
        "excluded_uncertain": int(excluded["clnsig"].fillna("").str.lower()
                                  .str.contains("uncertain").sum()),
        "excluded_conflicting": int(excluded["clnsig"].fillna("").str.lower()
                                    .str.contains("conflict").sum()),
        "raw_assertions": {str(k): int(v) for k, v in lab["clnsig"].value_counts().items()},
    }

    # ---------------------------------------------------------------- 2
    rule("2. THE SUSPICIOUS FEATURE")
    vep = lab[lab["has_vep"] == 1]
    print(f"\n  Variants with VEP features: {len(vep):,} of {len(lab):,} "
          f"({len(vep) / len(lab) * 100:.1f}%)")
    report["vep_impact"] = crosstab(vep, "vep_impact", "VEP impact vs ClinVar label")
    report["vep_consequence"] = crosstab(
        vep, "vep_csq", "VEP most severe consequence vs ClinVar label",
        "the term underlying the impact rating")

    # ---------------------------------------------------------------- 3
    rule("3. DOES SIGNAL SURVIVE WHEN THE SUSPICIOUS FEATURE IS HELD CONSTANT?")
    print("\n  If a dataset carries real biological signal, other features should still")
    print("  separate the classes WITHIN a single consequence class. Testing that on")
    print("  missense (MODERATE impact) variants, where the trivial separators do not")
    print("  apply:")
    mod = vep[vep["vep_impact"] == "MODERATE"]
    print(f"\n  Missense subset: {len(mod):,} variants "
          f"({int(mod['label'].sum())} pathogenic, {int((mod['label'] == 0).sum())} benign)")
    within = {}
    for col, title in (("sift", "SIFT within missense"),
                       ("polyphen", "PolyPhen-2 within missense"),
                       ("region_label", "Genomic region within missense"),
                       ("variant_type", "Variant type within missense")):
        if mod[col].notna().sum():
            within[col] = crosstab(mod, col, title)
    report["within_missense"] = within

    # ---------------------------------------------------------------- 4
    rule("4. FEATURES AVAILABLE FOR ALL 5,944 LABELLED VARIANTS")
    report["variant_type"] = crosstab(lab, "variant_type", "Variant type vs label")
    report["region"] = crosstab(lab, "region_label", "Genomic region vs label")
    report["biotype"] = crosstab(lab, "biotype", "Gene biotype vs label")

    snv = lab[lab["variant_type"] == "SNV"]
    print(f"\n  Region vs label WITHIN SNVs only ({len(snv):,} variants) -")
    print("  this removes the indel effect and shows what region alone contributes:")
    report["region_within_snv"] = crosstab(snv, "region_label", "Region within SNVs")

    ind = lab[lab["is_indel"] == 1].copy()
    ind["frame"] = np.where(ind["frameshift_length"] == 1,
                            "frame-shifting length", "in-frame length")
    print(f"\n  Indel reading frame ({len(ind):,} indels) - a genuinely biological feature:")
    report["indel_frame"] = crosstab(ind, "frame", "Indel length vs reading frame")

    # ---------------------------------------------------------------- 5
    rule("5. LABEL-DERIVED FIELDS (CANDIDATE LEAKAGE)")
    report["review_stars"] = crosstab(
        lab, "review_stars", "ClinVar review stars vs label",
        "a property of the assertion, not of the variant")
    report["clnvc"] = crosstab(
        lab, "clnvc", "ClinVar's own variant-type field vs label",
        "supplied by ClinVar alongside the label")
    lab["mc_term"] = lab["mc"].fillna("").str.split("|").str[-1].str.split(",").str[0]
    report["mc"] = crosstab(
        lab, "mc_term", "ClinVar molecular consequence (MC) vs label",
        "ClinVar's own consequence annotation, shipped with the label")

    # ---------------------------------------------------------------- 6
    rule("6. DATASET CONSTRUCTION BIAS")
    print("\n  a) Is the VEP-covered subset representative of the whole labelled set?")
    print("     Phase 3 ran VEP on the first 3,000 ClinVar matches by variant id,")
    print("     and variant id follows genomic order - so coverage may be positional.")
    cov = (lab.groupby("chrom")["has_vep"].agg(["sum", "count"])
           .assign(pct=lambda d: (d["sum"] / d["count"] * 100).round(1)))
    cov.index = cov.index.astype(str)
    order = [str(i) for i in range(1, 23)] + ["X", "Y"]
    cov = cov.reindex([c for c in order if c in cov.index])
    print(f"\n     {'chrom':<8} {'VEP-covered':>12} {'labelled':>10} {'coverage':>10}")
    for c, r in cov.iterrows():
        print(f"     {c:<8} {int(r['sum']):>12} {int(r['count']):>10} {r['pct']:>9.1f}%")
    report["vep_coverage_by_chromosome"] = {
        str(k): {"covered": int(v["sum"]), "labelled": int(v["count"]), "pct": float(v["pct"])}
        for k, v in cov.to_dict("index").items()}

    print("\n  b) Gene-level structure (affects how we must split the data)")
    g = lab.groupby("gene_name")["label"].agg(["sum", "count"])
    both = g[(g["sum"] > 0) & (g["sum"] < g["count"])]
    print(f"     distinct genes                         : {len(g):,}")
    print(f"     genes with at least one pathogenic     : {int((g['sum'] > 0).sum()):,}")
    print(f"     genes holding BOTH labels              : {len(both):,}")
    print(f"     largest gene by labelled variants      : {g['count'].idxmax()} "
          f"({int(g['count'].max())} variants)")
    report["gene_structure"] = {
        "distinct_genes": int(len(g)),
        "genes_with_pathogenic": int((g["sum"] > 0).sum()),
        "genes_with_both_labels": int(len(both)),
        "max_variants_in_one_gene": int(g["count"].max()),
    }

    print("\n  c) What kind of pathogenic variant survives into a healthy-cohort catalogue?")
    print("     IndiGenomes catalogues variation seen in a population sample. A variant")
    print("     labelled pathogenic that also appears here is, by construction, one")
    print("     common enough to be observed in that sample.")

    # ---------------------------------------------------------------- 7
    rule("7. UNIVARIATE ASSOCIATION STRENGTH")
    print("\n  Normalised mutual information with the label (0 = nothing, 1 = determines")
    print("  it), and what a single majority-per-category rule would achieve.")
    print(f"\n  {'feature':<26} {'n':>7} {'NMI':>8} {'rule acc':>10} "
          f"{'rule recall':>12} {'cats':>6}")
    assoc = {}
    for col in ("vep_impact", "vep_csq", "sift", "polyphen", "mc_term", "clnvc",
                "review_stars", "variant_type", "region_label", "biotype",
                "frameshift_length", "n_genes"):
        a = association(lab, col)
        if a:
            assoc[col] = a
            print(f"  {col:<26} {a['n']:>7} {a['normalised_mutual_information']:>8.4f} "
                  f"{a['single_rule_accuracy']:>10.4f} "
                  f"{a['single_rule_recall_on_pathogenic']:>12.4f} {a['categories']:>6}")
    report["univariate_association"] = assoc

    baseline = 1 - lab["label"].mean()
    print(f"\n  Majority-class baseline accuracy: {baseline:.4f} "
          f"(predicting 'benign' for everything)")
    report["majority_baseline_accuracy"] = round(float(baseline), 4)

    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(f"\n\n  Full report written to {os.path.relpath(REPORT, PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
