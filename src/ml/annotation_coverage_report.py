"""
GenomePredict India - Phase 5B: annotation coverage and validation report.

Measures the FINAL state of the annotation on disk rather than trusting what a
run log claimed. If a variant was submitted to VEP and no annotation came back,
it shows up here as missing - it is never silently dropped.

Checks performed
----------------
  * assembly compatibility between the variant file and the annotation sources
  * chromosome / position / REF / ALT validity on every labelled variant
  * duplicate variant detection
  * VEP coverage overall, per chromosome, and per label class
  * records that exist but carry no consequence term
  * genes represented, and how the labels sit across them
  * missing-data pattern for every feature the experiment uses

Everything is read-only.

Run:
    python src/ml/annotation_coverage_report.py
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED = os.path.join(PROJECT_ROOT, "dataset", "processed")
VARIANTS_DB = os.path.join(PROCESSED, "variants.db")
ANNOT_DB = os.path.join(PROCESSED, "annotations.db")
STATS_PATH = os.path.join(PROCESSED, "variant_statistics.json")
OUT_PATH = os.path.join(PROCESSED, "annotation_validation_report.json")

PRIMARY = [str(i) for i in range(1, 23)] + ["X", "Y"]
VALID_ALLELE = re.compile(r"^[ACGTN]+$", re.I)

BINARY = """
    ( (lower(c.clnsig) LIKE '%pathogenic%' AND lower(c.clnsig) NOT LIKE '%conflict%')
      OR lower(c.clnsig) LIKE '%benign%' )
"""
IS_PATH = "(lower(c.clnsig) LIKE '%pathogenic%' AND lower(c.clnsig) NOT LIKE '%conflict%')"


def human(n) -> str:
    return f"{n:,}"


def head(t: str) -> None:
    print()
    print("=" * 76)
    print("  " + t)
    print("=" * 76)


def main() -> int:
    conn = sqlite3.connect(f"file:{VARIANTS_DB}?mode=ro", uri=True)
    conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    conn.execute("PRAGMA query_only = ON")
    q = lambda s, *p: conn.execute(s, p).fetchall()  # noqa: E731

    report: dict = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "purpose": "Validate the final annotation state used by the Phase 5 experiment.",
    }

    # ------------------------------------------------------------ assembly
    head("1. ASSEMBLY AND SOURCE VERSIONS")
    with open(STATS_PATH, encoding="utf-8") as fh:
        vstats = json.load(fh)
    meta = {k: v for k, v in q("SELECT key, value FROM ann.meta")}
    assembly = {
        "variant_file_reference": vstats["vcf_header"]["reference"],
        "variant_file_assembly": vstats["genome_assembly"]["assembly"],
        "annotation_assembly": meta.get("assembly"),
        "ensembl_release": meta.get("ensembl_release"),
        "gtf_file": meta.get("gtf_file"),
        "clinvar_file_date": meta.get("clinvar_file_date"),
        "clinvar_reference": meta.get("clinvar_reference"),
        "vep_release_phase3": meta.get("vep_ensembl_release"),
        "vep_release_extension": meta.get("vep_extension_release"),
        "vep_records_total": meta.get("vep_records_total"),
        "vep_extension_added": meta.get("vep_extension_added"),
    }
    compatible = (
        str(assembly["variant_file_assembly"]).startswith("GRCh38")
        and str(assembly["annotation_assembly"]).startswith("GRCh38")
        and str(assembly["clinvar_reference"]).startswith("GRCh38")
    )
    assembly["all_sources_grch38"] = bool(compatible)
    for k, v in assembly.items():
        print(f"   {k:<32} {v}")
    report["assembly"] = assembly

    # ------------------------------------------------------- label dataset
    head("2. LABELLED DATASET")
    total, n_path, n_ben = q(f"""
        SELECT COUNT(*), SUM({IS_PATH}), SUM(lower(c.clnsig) LIKE '%benign%')
        FROM ann.clinvar c WHERE {BINARY}""")[0]
    print(f"   labelled variants : {human(total)}")
    print(f"   pathogenic        : {human(n_path)}")
    print(f"   benign            : {human(n_ben)}")
    print(f"   majority baseline : {n_ben / total:.4f}")
    report["labels"] = {
        "labelled_variants": int(total), "pathogenic": int(n_path),
        "benign": int(n_ben), "imbalance_ratio": round(n_ben / n_path, 2),
        "majority_class_accuracy": round(n_ben / total, 6),
    }

    # ------------------------------------------------------ record quality
    head("3. RECORD VALIDITY")
    rows = q(f"""SELECT v.chrom, v.pos, v.ref, v.alt FROM ann.clinvar c
                 JOIN variants v ON v.rowid = c.vid WHERE {BINARY}""")
    bad_chrom = [r for r in rows if str(r[0]) not in PRIMARY]
    bad_pos = [r for r in rows if not isinstance(r[1], int) or r[1] <= 0]
    bad_ref = [r for r in rows if not r[2] or not VALID_ALLELE.match(r[2])]
    bad_alt = [r for r in rows if not r[3] or not VALID_ALLELE.match(r[3])]
    dup = q(f"""SELECT COUNT(*) FROM (
                  SELECT v.chrom, v.pos, v.ref, v.alt FROM ann.clinvar c
                  JOIN variants v ON v.rowid = c.vid WHERE {BINARY}
                  GROUP BY 1,2,3,4 HAVING COUNT(*) > 1)""")[0][0]
    dup_vid = q(f"""SELECT COUNT(*) FROM (SELECT c.vid FROM ann.clinvar c
                    WHERE {BINARY} GROUP BY c.vid HAVING COUNT(*) > 1)""")[0][0]
    for label, n in (("non-primary chromosome", len(bad_chrom)),
                     ("invalid position", len(bad_pos)),
                     ("invalid REF allele", len(bad_ref)),
                     ("invalid ALT allele", len(bad_alt)),
                     ("duplicate chrom/pos/ref/alt", dup),
                     ("duplicate variant id", dup_vid)):
        print(f"   {label:<32} {n}" + ("   OK" if n == 0 else "   <- CHECK"))
    report["record_validity"] = {
        "non_primary_chromosome": len(bad_chrom), "invalid_position": len(bad_pos),
        "invalid_ref": len(bad_ref), "invalid_alt": len(bad_alt),
        "duplicate_coordinates": int(dup), "duplicate_variant_ids": int(dup_vid),
        "all_valid": bool(not (bad_chrom or bad_pos or bad_ref or bad_alt
                               or dup or dup_vid)),
    }

    # ---------------------------------------------------------- VEP result
    head("4. VEP ANNOTATION OUTCOME")
    got, missing, no_csq = q(f"""
        SELECT SUM(p.vid IS NOT NULL),
               SUM(p.vid IS NULL),
               SUM(p.vid IS NOT NULL AND p.most_severe_consequence IS NULL)
        FROM ann.clinvar c LEFT JOIN ann.vep p ON p.vid = c.vid WHERE {BINARY}""")[0]
    no_impact = q(f"""SELECT COUNT(*) FROM ann.clinvar c
        JOIN ann.vep p ON p.vid = c.vid WHERE {BINARY} AND p.impact IS NULL""")[0][0]
    print(f"   submitted (labelled variants) : {human(total)}")
    print(f"   successfully annotated        : {human(got)} "
          f"({got / total * 100:.2f}%)")
    print(f"   NOT annotated (failed/missing): {human(missing)}")
    print(f"   annotated but no consequence  : {human(no_csq or 0)}")
    print(f"   annotated but no impact       : {human(no_impact)}")

    # Any still-missing variants are listed explicitly, never dropped quietly.
    missing_rows = q(f"""SELECT v.chrom, v.pos, v.ref, v.alt, c.clnsig
        FROM ann.clinvar c JOIN variants v ON v.rowid = c.vid
        LEFT JOIN ann.vep p ON p.vid = c.vid
        WHERE {BINARY} AND p.vid IS NULL ORDER BY v.chrom, v.pos LIMIT 200""")
    if missing_rows:
        print(f"\n   First {min(len(missing_rows), 20)} unannotated variants:")
        for r in missing_rows[:20]:
            print(f"     chr{r[0]}:{r[1]} {r[2]}>{r[3]}  ({r[4]})")
    report["vep_outcome"] = {
        "submitted": int(total),
        "successfully_annotated": int(got),
        "not_annotated": int(missing),
        "annotated_without_consequence": int(no_csq or 0),
        "annotated_without_impact": int(no_impact),
        "coverage_percent": round(got / total * 100, 2),
        "unannotated_examples": [
            {"chrom": str(r[0]), "pos": int(r[1]), "ref": r[2], "alt": r[3],
             "clnsig": r[4]} for r in missing_rows[:200]],
        "note": ("Variants without a VEP record are excluded from the experiment and "
                 "counted here. They are not discarded silently."),
    }

    # ------------------------------------------------- coverage by chromosome
    head("5. COVERAGE BY CHROMOSOME")
    rows = q(f"""SELECT v.chrom,
                        COUNT(*),
                        SUM(p.vid IS NOT NULL),
                        SUM({IS_PATH}),
                        SUM({IS_PATH} AND p.vid IS NOT NULL)
                 FROM ann.clinvar c JOIN variants v ON v.rowid = c.vid
                 LEFT JOIN ann.vep p ON p.vid = c.vid
                 WHERE {BINARY} GROUP BY v.chrom""")
    by_chrom = {str(r[0]): {"labelled": int(r[1]), "annotated": int(r[2]),
                            "pathogenic": int(r[3]),
                            "pathogenic_annotated": int(r[4]),
                            "pct": round(r[2] / r[1] * 100, 1) if r[1] else 0.0}
                for r in rows}
    by_chrom = {k: by_chrom[k] for k in PRIMARY if k in by_chrom}
    print(f"   {'chrom':<7} {'labelled':>9} {'annotated':>10} {'cover':>8} "
          f"{'path':>6} {'path ann':>9}")
    for c, r in by_chrom.items():
        print(f"   {c:<7} {r['labelled']:>9} {r['annotated']:>10} {r['pct']:>7.1f}% "
              f"{r['pathogenic']:>6} {r['pathogenic_annotated']:>9}")
    report["coverage_by_chromosome"] = by_chrom
    report["chromosomes_with_any_annotation"] = sum(
        1 for r in by_chrom.values() if r["annotated"] > 0)

    # ---------------------------------------------------------------- genes
    head("6. GENES AND USABLE TRAINING EXAMPLES")
    g_all, g_ann, g_path = q(f"""
        SELECT COUNT(DISTINCT vg.gidx),
               COUNT(DISTINCT CASE WHEN p.vid IS NOT NULL THEN vg.gidx END),
               COUNT(DISTINCT CASE WHEN {IS_PATH} AND p.vid IS NOT NULL
                                   THEN vg.gidx END)
        FROM ann.clinvar c
        JOIN ann.variant_gene vg ON vg.vid = c.vid
        LEFT JOIN ann.vep p ON p.vid = c.vid
        WHERE {BINARY}""")[0]
    up, un = q(f"""SELECT SUM({IS_PATH}), SUM(lower(c.clnsig) LIKE '%benign%')
        FROM ann.clinvar c JOIN ann.vep p ON p.vid = c.vid WHERE {BINARY}""")[0]
    print(f"   genes with a labelled variant        : {human(g_all)}")
    print(f"   genes with an ANNOTATED labelled var : {human(g_ann)}")
    print(f"   genes with an annotated POSITIVE     : {human(g_path)}")
    print(f"   usable positives (label + VEP)       : {human(up)}")
    print(f"   usable negatives (label + VEP)       : {human(un)}")
    report["genes"] = {
        "genes_with_labelled_variant": int(g_all),
        "genes_with_annotated_labelled_variant": int(g_ann),
        "genes_with_annotated_positive": int(g_path),
        "usable_positives": int(up), "usable_negatives": int(un),
        "usable_total": int(up + un),
    }

    # -------------------------------------------------------- missing data
    head("7. MISSING-DATA PATTERN ACROSS FEATURES")
    feats = [
        ("gene / region annotation", "vg.vid IS NULL"),
        ("VEP consequence", "p.most_severe_consequence IS NULL"),
        ("VEP impact", "p.impact IS NULL"),
        ("amino acid change", "p.amino_acids IS NULL"),
        ("SIFT prediction", "p.sift_prediction IS NULL"),
        ("PolyPhen-2 prediction", "p.polyphen_prediction IS NULL"),
    ]
    miss = {}
    for name, cond in feats:
        n = q(f"""SELECT SUM(CASE WHEN {cond} THEN 1 ELSE 0 END)
                  FROM ann.clinvar c
                  LEFT JOIN ann.variant_gene vg ON vg.vid = c.vid
                  LEFT JOIN ann.vep p ON p.vid = c.vid
                  WHERE {BINARY} AND p.vid IS NOT NULL""")[0][0] or 0
        miss[name] = {"missing": int(n),
                      "pct_of_annotated": round(n / got * 100, 1) if got else 0.0}
        print(f"   {name:<28} missing for {human(n):>7} of {human(got)} "
              f"({miss[name]['pct_of_annotated']:>5.1f}%)")
    report["missing_data"] = miss
    report["missing_data_note"] = (
        "SIFT and PolyPhen-2 apply only to missense substitutions, so high "
        "missingness there is expected and is one reason they are excluded from "
        "the primary feature set."
    )

    # ------------------------------------------------- consequence spectrum
    head("8. CONSEQUENCE SPECTRUM OF THE USABLE SET")
    rows = q(f"""SELECT p.most_severe_consequence, SUM({IS_PATH}),
                        SUM(lower(c.clnsig) LIKE '%benign%'), COUNT(*)
                 FROM ann.clinvar c JOIN ann.vep p ON p.vid = c.vid
                 WHERE {BINARY} GROUP BY 1 ORDER BY 4 DESC""")
    print(f"   {'consequence':<40} {'path':>6} {'benign':>8} {'total':>7}")
    spectrum = {}
    for r in rows:
        spectrum[str(r[0])] = {"pathogenic": int(r[1]), "benign": int(r[2]),
                               "total": int(r[3])}
        print(f"   {str(r[0]):<40} {int(r[1]):>6} {int(r[2]):>8} {int(r[3]):>7}")
    report["consequence_spectrum"] = spectrum

    conn.close()
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(f"\n\n   Report written to {os.path.relpath(OUT_PATH, PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
