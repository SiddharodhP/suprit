"""
GenomePredict India - Phase 3, step 3: ClinVar clinical-significance lookup.

Looks up every IndiGenomes variant in NCBI ClinVar (GRCh38) by exact
chromosome / position / REF / ALT match, and records what ClinVar reports.

What this is
------------
ClinVar is an archive of *submitted assertions* about the clinical significance
of variants. A ClinVar record is a database-reported classification contributed
by one or more submitters, with a stated level of review. It is evidence of what
has been asserted, not a measurement made in this project and not proof that a
variant causes disease.

What a match means, and what absence means
------------------------------------------
A match means ClinVar holds a record for that exact allele. Most variants in a
population catalogue have no ClinVar record at all, because ClinVar only covers
variants that someone has submitted. **Absence from ClinVar is not evidence that
a variant is harmless.** This is recorded explicitly in the output and shown in
the web interface.

Matching is on exact (CHROM, POS, REF, ALT). Both files are GRCh38 and both use
Ensembl/NCBI chromosome naming without a 'chr' prefix, so coordinates are
directly comparable. Variants whose representation differs between the two files
(for example an indel left-aligned differently) will not match; the number of
positions that matched on coordinate but not on allele is reported so this is
visible rather than hidden.

Usage:
    python -I src/annotation/annotate_clinvar.py
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCES_DIR = os.path.join(PROJECT_ROOT, "dataset", "annotation_sources")
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")

VARIANTS_DB = os.path.join(PROCESSED_DIR, "variants.db")
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")
CLINVAR_VCF = os.path.join(SOURCES_DIR, "clinvar_GRCh38.vcf.gz")
PROVENANCE_PATH = os.path.join(SOURCES_DIR, "sources_provenance.json")

BATCH = 100_000

# ClinVar's own review-status vocabulary, mapped to its published star ratings.
REVIEW_STARS = {
    "practice_guideline": 4,
    "reviewed_by_expert_panel": 3,
    "criteria_provided,_multiple_submitters,_no_conflicts": 2,
    "criteria_provided,_multiple_submitters": 2,
    "criteria_provided,_single_submitter": 1,
    "criteria_provided,_conflicting_classifications": 1,
    "criteria_provided,_conflicting_interpretations": 1,
    "no_assertion_criteria_provided": 0,
    "no_classification_provided": 0,
    "no_classifications_from_unflagged_records": 0,
    "no_classification_for_the_single_variant": 0,
}


def human(n: int) -> str:
    return f"{n:,}"


def info_get(info: str, key: str) -> str | None:
    """Read one key out of a VCF INFO string."""
    token = key + "="
    for field in info.split(";"):
        if field.startswith(token):
            return field[len(token):]
    return None


def clean(value: str | None) -> str | None:
    """ClinVar escapes spaces as underscores and commas as %2C."""
    if value is None:
        return None
    return value.replace("\\x2c", ",").replace("%2C", ",").replace("_", " ").strip() or None


def run(limit: int | None = None) -> dict:
    if not os.path.exists(CLINVAR_VCF):
        raise SystemExit(
            "ERROR: ClinVar VCF not found in dataset/annotation_sources/.\n"
            "Run: python -I src/annotation/fetch_sources.py"
        )
    if not os.path.exists(ANNOT_DB):
        raise SystemExit(
            "ERROR: annotations.db not found.\n"
            "Run: python -I src/annotation/annotate_genes.py"
        )

    provenance = {}
    if os.path.exists(PROVENANCE_PATH):
        with open(PROVENANCE_PATH, encoding="utf-8") as fh:
            provenance = json.load(fh)

    conn = sqlite3.connect(ANNOT_DB)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=OFF")
    cur.execute("PRAGMA synchronous=OFF")
    cur.execute("PRAGMA cache_size=-200000")
    cur.execute("PRAGMA temp_store=MEMORY")

    cur.execute("DROP TABLE IF EXISTS clinvar_raw")
    cur.execute("DROP TABLE IF EXISTS clinvar")
    cur.execute("""
        CREATE TABLE clinvar_raw (
            chrom TEXT, pos INTEGER, ref TEXT, alt TEXT,
            variation_id TEXT, allele_id TEXT,
            clnsig TEXT, clnrevstat TEXT, clndn TEXT,
            clnvc TEXT, mc TEXT, geneinfo TEXT
        )""")

    # ---- read the ClinVar VCF -------------------------------------------
    print("[1/4] Reading ClinVar VCF ...")
    header_meta: dict[str, str] = {}
    n_cv = 0
    skipped_no_alt = 0
    batch: list[tuple] = []
    t0 = time.time()

    with gzip.open(CLINVAR_VCF, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#"):
                if line.startswith("##fileDate="):
                    header_meta["file_date"] = line.strip().split("=", 1)[1]
                elif line.startswith("##source="):
                    header_meta["source"] = line.strip().split("=", 1)[1]
                elif line.startswith("##reference="):
                    header_meta["reference"] = line.strip().split("=", 1)[1]
                continue

            p = line.rstrip("\n").split("\t")
            if len(p) < 8:
                continue
            chrom, pos_s, vid, ref, alt, _q, _f, info = p[:8]

            if alt == "." or not alt or not ref:
                skipped_no_alt += 1
                continue
            try:
                pos = int(pos_s)
            except ValueError:
                continue

            for one_alt in alt.split(","):
                batch.append((
                    chrom, pos, ref.upper(), one_alt.upper(),
                    vid,
                    info_get(info, "ALLELEID"),
                    info_get(info, "CLNSIG"),
                    info_get(info, "CLNREVSTAT"),
                    info_get(info, "CLNDN"),
                    info_get(info, "CLNVC"),
                    info_get(info, "MC"),
                    info_get(info, "GENEINFO"),
                ))
                n_cv += 1

            if len(batch) >= BATCH:
                cur.executemany(
                    "INSERT INTO clinvar_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)
                batch.clear()
                if n_cv % 500_000 < BATCH:
                    print(f"      {human(n_cv)} ClinVar alleles ({time.time() - t0:,.0f}s)")

            if limit and n_cv >= limit:
                break

    if batch:
        cur.executemany("INSERT INTO clinvar_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", batch)
    conn.commit()
    print(f"      {human(n_cv)} ClinVar alleles loaded in {time.time() - t0:,.0f}s")

    print("[2/4] Indexing ClinVar records ...")
    t0 = time.time()
    cur.execute("CREATE INDEX idx_cvraw ON clinvar_raw(chrom, pos, ref, alt)")
    cur.execute("CREATE INDEX idx_cvraw_pos ON clinvar_raw(chrom, pos)")
    conn.commit()
    print(f"      Indexed in {time.time() - t0:,.0f}s")

    # ---- match against the IndiGenomes catalogue -------------------------
    print("[3/4] Matching against the IndiGenomes variant table ...")
    t0 = time.time()
    # Bind the path rather than interpolating a file: URI - the project path
    # contains spaces, and ATTACH does not interpret URIs on this connection.
    cur.execute("ATTACH DATABASE ? AS vdb", (VARIANTS_DB,))

    cur.execute("""
        CREATE TABLE clinvar (
            vid INTEGER PRIMARY KEY,
            variation_id TEXT, allele_id TEXT,
            clnsig TEXT, clnrevstat TEXT, review_stars INTEGER,
            clndn TEXT, clnvc TEXT, mc TEXT, geneinfo TEXT
        )""")

    # Exact allele match. v.rowid is the same variant id used by variant_gene.
    cur.execute("""
        INSERT OR IGNORE INTO clinvar
            (vid, variation_id, allele_id, clnsig, clnrevstat, review_stars,
             clndn, clnvc, mc, geneinfo)
        SELECT v.rowid, c.variation_id, c.allele_id, c.clnsig, c.clnrevstat, NULL,
               c.clndn, c.clnvc, c.mc, c.geneinfo
        FROM clinvar_raw c
        JOIN vdb.variants v
          ON v.chrom = c.chrom AND v.pos = c.pos
         AND v.ref = c.ref AND v.alt = c.alt
    """)
    conn.commit()
    matched = cur.execute("SELECT COUNT(*) FROM clinvar").fetchone()[0]
    print(f"      Exact allele matches: {human(matched)} ({time.time() - t0:,.0f}s)")

    # Coordinate-only matches tell us how much representation differences cost.
    t0 = time.time()
    coord_only = cur.execute("""
        SELECT COUNT(*) FROM (
            SELECT DISTINCT c.chrom, c.pos
            FROM clinvar_raw c
            JOIN vdb.variants v ON v.chrom = c.chrom AND v.pos = c.pos
            WHERE NOT EXISTS (
                SELECT 1 FROM vdb.variants v2
                WHERE v2.chrom = c.chrom AND v2.pos = c.pos
                  AND v2.ref = c.ref AND v2.alt = c.alt
            )
        )
    """).fetchone()[0]
    print(f"      Positions matching on coordinate but not allele: "
          f"{human(coord_only)} ({time.time() - t0:,.0f}s)")

    # ---- review stars ----------------------------------------------------
    print("[4/4] Scoring review status and writing summary ...")
    rows = cur.execute("SELECT vid, clnrevstat FROM clinvar").fetchall()
    updates = [(REVIEW_STARS.get((r[1] or "").strip(), None), r[0]) for r in rows]
    cur.executemany("UPDATE clinvar SET review_stars = ? WHERE vid = ?", updates)
    cur.execute("CREATE INDEX idx_cv_sig ON clinvar(clnsig)")
    conn.commit()

    sig_counts = Counter()
    for (s,) in cur.execute("SELECT clnsig FROM clinvar"):
        sig_counts[clean(s) or "Not provided"] += 1

    star_counts = Counter()
    for (s,) in cur.execute("SELECT review_stars FROM clinvar"):
        star_counts["unmapped" if s is None else f"{s} star"] += 1

    vc_counts = Counter()
    for (s,) in cur.execute("SELECT clnvc FROM clinvar"):
        vc_counts[clean(s) or "unknown"] += 1

    mc_counts: Counter[str] = Counter()
    for (s,) in cur.execute("SELECT mc FROM clinvar WHERE mc IS NOT NULL"):
        for term in s.split(","):
            if "|" in term:
                mc_counts[clean(term.split("|", 1)[1]) or "unknown"] += 1

    total_variants = cur.execute("SELECT COUNT(*) FROM vdb.variants").fetchone()[0]

    # clinvar_raw is a working table; drop it so the shipped database holds only
    # records that actually correspond to IndiGenomes variants.
    cur.execute("DROP INDEX IF EXISTS idx_cvraw")
    cur.execute("DROP INDEX IF EXISTS idx_cvraw_pos")
    cur.execute("DROP TABLE clinvar_raw")
    conn.commit()
    cur.execute("DETACH DATABASE vdb")

    cv_meta = provenance.get("sources", {}).get("clinvar", {})
    cur.executemany(
        "INSERT OR REPLACE INTO meta VALUES (?,?)",
        [
            ("clinvar_file", os.path.basename(CLINVAR_VCF)),
            ("clinvar_file_date", header_meta.get("file_date", "unknown")),
            ("clinvar_reference", header_meta.get("reference", "unknown")),
            ("clinvar_server_last_modified", str(cv_meta.get("server_last_modified"))),
            ("clinvar_matched_variants", str(matched)),
            ("clinvar_annotated_at_utc",
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        ],
    )
    conn.commit()
    # Reclaim the space the dropped working table used. VACUUM needs a rollback
    # journal, so restore one first (the bulk load ran with it switched off).
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("VACUUM")
    conn.close()

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage": "clinvar_annotation",
        "source": {
            "database": "NCBI ClinVar",
            "file": os.path.basename(CLINVAR_VCF),
            "file_date": header_meta.get("file_date"),
            "reference": header_meta.get("reference"),
            "server_last_modified": cv_meta.get("server_last_modified"),
            "assembly": "GRCh38",
            "evidence_type": "database-reported clinical assertions by submitters",
        },
        "matching": {
            "method": "exact match on CHROM, POS, REF and ALT",
            "clinvar_alleles_read": n_cv,
            "clinvar_records_skipped_no_alt": skipped_no_alt,
            "indigenomes_variants_total": total_variants,
            "indigenomes_variants_matched": matched,
            "match_rate_percent": round(matched / total_variants * 100, 4)
            if total_variants else None,
            "indigenomes_variants_unmatched": total_variants - matched,
            "positions_matching_coordinate_but_not_allele": coord_only,
            "note": (
                "Unmatched means ClinVar holds no record for that exact allele. "
                "It is NOT evidence that the variant is benign or harmless."
            ),
        },
        "clinical_significance_distribution": dict(sig_counts.most_common()),
        "review_status_distribution": dict(star_counts.most_common()),
        "review_star_meaning": {
            "4 star": "practice guideline",
            "3 star": "reviewed by expert panel",
            "2 star": "criteria provided, multiple submitters, no conflicts",
            "1 star": "criteria provided, single submitter or conflicting",
            "0 star": "no assertion criteria provided",
        },
        "clinvar_variant_type_distribution": dict(vc_counts.most_common()),
        "molecular_consequence_distribution": dict(mc_counts.most_common(30)),
        "limitations": [
            "ClinVar records are submitted assertions, not experimental proof. A "
            "classification reflects what submitters reported and the review level "
            "it received.",
            "Absence from ClinVar is not evidence of benignity. Most variants in any "
            "population catalogue have never been submitted to ClinVar.",
            "Conflicting classifications exist in ClinVar and are reported as such "
            "rather than resolved here.",
            "Matching requires identical allele representation. Differently "
            "normalised indels will not match; the count of coordinate-only matches "
            "is reported so this gap is visible.",
            "A ClinVar assertion applies to the variant, not to any individual. This "
            "dataset contains no individual genotypes, so nothing here describes a person.",
            "This project makes no clinical diagnosis and no treatment recommendation.",
        ],
    }

    path = os.path.join(PROCESSED_DIR, "annotation_clinvar_summary.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    print()
    print(f"  ClinVar alleles read : {human(n_cv)}")
    print(f"  Exact matches        : {human(matched)} "
          f"({summary['matching']['match_rate_percent']}% of the catalogue)")
    print(f"  Coordinate-only      : {human(coord_only)}")
    print("  Top classifications  :")
    for k, v in sig_counts.most_common(8):
        print(f"      {k:<45} {human(v):>8}")
    print()
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Annotate variants with ClinVar assertions.")
    ap.add_argument("--limit", type=int, default=None, help="read only N ClinVar alleles")
    args = ap.parse_args()
    run(args.limit)


if __name__ == "__main__":
    sys.exit(main())
