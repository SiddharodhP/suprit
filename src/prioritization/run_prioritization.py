"""
GenomePredict India - Phase 4: apply the prioritisation engine to the catalogue.

Reads the Phase 1 variant table and the Phase 3 annotation database, runs every
variant through src/prioritization/engine.py, and writes:

    dataset/processed/prioritization.db          per-variant category, tier, score, rule
    dataset/processed/prioritization_summary.json   statistics and the rule catalogue
    results/prioritized_variants.csv             the evidence-backed variants, exported

Nothing already on disk is modified. variants.db and annotations.db are opened
and only read; the results go into a database of their own.

Method
------
Both input tables are keyed by the same variant id (the rowid of variants.db),
and both are read in that order, so the two cursors are walked together in a
single linear pass rather than looking each variant up individually. The small
evidence tables - ClinVar matches and the VEP subset, a few thousand rows each -
are held in memory.

Usage:
    python -I src/prioritization/run_prioritization.py
    python -I src/prioritization/run_prioritization.py --limit 100000
    python -I src/prioritization/run_prioritization.py --config my_rules.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import (  # noqa: E402
    CATEGORY_HIGH, CATEGORY_INSUFFICIENT, CATEGORY_LABELS, CATEGORY_LOW,
    CATEGORY_MEANINGS, CATEGORY_MODERATE, DEFAULT_CONFIG_PATH, Evidence,
    REGION_LABELS, RULES_BY_ID, RULE_BIT, TIER_LABELS, classify_clinvar,
    describe_rules, evaluate, load_config, missing_evidence, score_components,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")
RESULTS_DIR = os.path.join(PROJECT_ROOT, "results")

VARIANTS_DB = os.path.join(PROCESSED_DIR, "variants.db")
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")
PRIORITY_DB = os.path.join(PROCESSED_DIR, "prioritization.db")
SUMMARY_PATH = os.path.join(PROCESSED_DIR, "prioritization_summary.json")
EXPORT_PATH = os.path.join(RESULTS_DIR, "prioritized_variants.csv")

BATCH = 200_000
VT_LABELS = {1: "SNV", 2: "Insertion", 3: "Deletion", 4: "MNV", 5: "Complex"}


def human(n: int) -> str:
    return f"{n:,}"


def run(config_path: str, limit: int | None) -> dict:
    for path, what in ((VARIANTS_DB, "Phase 1"), (ANNOT_DB, "Phase 3")):
        if not os.path.exists(path):
            raise SystemExit(
                f"ERROR: {os.path.basename(path)} not found. Run the {what} pipeline first."
            )

    cfg = load_config(config_path)
    print(f"[1/6] Configuration: {os.path.relpath(config_path, PROJECT_ROOT)} "
          f"(version {cfg.get('version')})")
    disabled = [k for k, v in cfg.get("rules_enabled", {}).items()
                if v is False and not k.startswith("_")]
    if disabled:
        print(f"      Disabled rules: {', '.join(disabled)}")

    src = sqlite3.connect(VARIANTS_DB)
    src.row_factory = sqlite3.Row
    src.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))

    ann_tables = {r[0] for r in src.execute(
        "SELECT name FROM ann.sqlite_master WHERE type='table'")}
    if "variant_gene" not in ann_tables:
        raise SystemExit("ERROR: gene annotation missing. Run: python run_annotation.py")

    # ---- small evidence tables into memory ------------------------------
    print("[2/6] Loading evidence tables ...")
    t0 = time.time()

    gene_meta: dict[int, tuple] = {}
    for r in src.execute("SELECT gidx, gene_name, biotype FROM ann.genes"):
        gene_meta[r[0]] = (r[1] or None, r[2] or None)
    print(f"      {human(len(gene_meta))} genes")

    clinvar: dict[int, tuple] = {}
    if "clinvar" in ann_tables:
        for r in src.execute("SELECT vid, clnsig, review_stars FROM ann.clinvar"):
            clinvar[r[0]] = (r[1], r[2])
    print(f"      {human(len(clinvar))} ClinVar records")

    vep: dict[int, tuple] = {}
    if "vep" in ann_tables:
        for r in src.execute(
            "SELECT vid, impact, most_severe_consequence, sift_prediction, "
            "polyphen_prediction FROM ann.vep"
        ):
            vep[r[0]] = (r[1], r[2], r[3], r[4])
    print(f"      {human(len(vep))} VEP records  ({time.time() - t0:,.0f}s)")

    # ---- output database -------------------------------------------------
    if os.path.exists(PRIORITY_DB):
        os.remove(PRIORITY_DB)
    out = sqlite3.connect(PRIORITY_DB)
    oc = out.cursor()
    oc.execute("PRAGMA journal_mode=OFF")
    oc.execute("PRAGMA synchronous=OFF")
    oc.execute("PRAGMA cache_size=-200000")
    oc.execute("PRAGMA temp_store=MEMORY")
    oc.execute("""
        CREATE TABLE priority (
            vid      INTEGER PRIMARY KEY,
            category INTEGER NOT NULL,
            tier     INTEGER NOT NULL,
            score    INTEGER,
            rulemask INTEGER NOT NULL
        )""")

    # ---- single linear pass ---------------------------------------------
    print("[3/6] Evaluating variants ...")
    t0 = time.time()

    vcur = src.execute("SELECT rowid FROM variants ORDER BY rowid")
    acur = src.execute(
        "SELECT vid, gidx, region, n_genes FROM ann.variant_gene ORDER BY vid")

    pending = acur.fetchone()
    batch: list[tuple] = []
    total = 0

    cat_counts: Counter[int] = Counter()
    tier_counts: Counter[int] = Counter()
    rule_counts: Counter[str] = Counter()
    region_by_cat: dict[int, Counter] = defaultdict(Counter)
    gene_high: Counter[str] = Counter()
    scores: list[int] = []

    for (vid,) in vcur:
        while pending is not None and pending[0] < vid:
            pending = acur.fetchone()

        if pending is not None and pending[0] == vid:
            _, gidx, region, n_genes = pending
            gname, gbio = gene_meta.get(gidx, (None, None)) if gidx is not None else (None, None)
            pending = acur.fetchone()
        else:
            region, n_genes, gname, gbio = None, 0, None, None

        cv = clinvar.get(vid)
        vp = vep.get(vid)

        e = Evidence(
            vid=vid,
            region=region,
            gene_biotype=gbio,
            gene_name=gname,
            n_genes=n_genes or 0,
            clinvar_present=cv is not None,
            clinvar_class=classify_clinvar(cv[0]) if cv else None,
            clinvar_raw=cv[0] if cv else None,
            review_stars=cv[1] if cv else None,
            vep_impact=vp[0] if vp else None,
            vep_consequence=vp[1] if vp else None,
            sift=vp[2] if vp else None,
            polyphen=vp[3] if vp else None,
        )

        res = evaluate(e, cfg)

        cat_counts[res.category] += 1
        tier_counts[res.tier] += 1
        rule_counts[res.rule_id] += 1
        if region is not None:
            region_by_cat[res.category][REGION_LABELS[region]] += 1
        if res.category == CATEGORY_HIGH and gname:
            gene_high[gname] += 1
        if res.score is not None:
            scores.append(res.score)

        batch.append((vid, res.category, res.tier, res.score, res.rulemask))
        if len(batch) >= BATCH:
            oc.executemany("INSERT INTO priority VALUES (?,?,?,?,?)", batch)
            batch.clear()
            if total % 4_000_000 < BATCH:
                print(f"      {human(total)} variants ({time.time() - t0:,.0f}s)")

        total += 1
        if limit and total >= limit:
            break

    if batch:
        oc.executemany("INSERT INTO priority VALUES (?,?,?,?,?)", batch)
    out.commit()
    print(f"      {human(total)} variants evaluated in {time.time() - t0:,.0f}s")

    # ---- indexes ---------------------------------------------------------
    print("[4/6] Building indexes ...")
    t0 = time.time()
    oc.execute("CREATE INDEX idx_pri_cat ON priority(category, vid)")
    # Only a few thousand variants carry a score, so a partial index stays tiny.
    oc.execute("CREATE INDEX idx_pri_score ON priority(score DESC) WHERE score IS NOT NULL")
    out.commit()
    print(f"      Indexes built in {time.time() - t0:,.0f}s")

    oc.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    oc.executemany("INSERT INTO meta VALUES (?,?)", [
        ("engine", "GenomePredict India prioritisation engine (Phase 4)"),
        ("config_file", os.path.relpath(config_path, PROJECT_ROOT).replace("\\", "/")),
        ("config_version", str(cfg.get("version"))),
        ("variants_evaluated", str(total)),
        ("clinvar_records_used", str(len(clinvar))),
        ("vep_records_used", str(len(vep))),
        ("evaluated_at_utc", datetime.now(timezone.utc).isoformat(timespec="seconds")),
    ])
    out.commit()

    # ---- export the evidence-backed variants ----------------------------
    print("[5/6] Exporting prioritised variants ...")
    os.makedirs(RESULTS_DIR, exist_ok=True)
    t0 = time.time()

    out.execute("ATTACH DATABASE ? AS vdb", (VARIANTS_DB,))
    out.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))

    export_rows = out.execute("""
        SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
               v.chrom, v.pos, v.ref, v.alt, v.vt,
               vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype
        FROM priority p
        JOIN vdb.variants v ON v.rowid = p.vid
        LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid
        LEFT JOIN ann.genes g ON g.gidx = vg.gidx
        WHERE p.tier >= 2
        ORDER BY p.category DESC, p.score DESC, v.chrom, v.pos
    """).fetchall()

    exported = 0
    with open(EXPORT_PATH, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([
            "variant_id", "chrom", "pos", "ref", "alt", "variant_type",
            "gene_name", "gene_id", "gene_biotype", "genomic_region",
            "clinvar_significance", "clinvar_review_stars",
            "vep_consequence", "vep_impact", "sift", "polyphen",
            "evidence_sources", "evidence_tier",
            "priority_category", "priority_score",
            "rule_applied", "explanation", "missing_evidence",
        ])
        for r in export_rows:
            (vid, cat, tier, score, rulemask, chrom, pos, ref, alt, vt,
             region, n_genes, gname, gid, gbio) = r
            cv = clinvar.get(vid)
            vp = vep.get(vid)

            e = Evidence(
                vid=vid, region=region, gene_biotype=gbio, gene_name=gname,
                n_genes=n_genes or 0,
                clinvar_present=cv is not None,
                clinvar_class=classify_clinvar(cv[0]) if cv else None,
                clinvar_raw=cv[0] if cv else None,
                review_stars=cv[1] if cv else None,
                vep_impact=vp[0] if vp else None,
                vep_consequence=vp[1] if vp else None,
                sift=vp[2] if vp else None,
                polyphen=vp[3] if vp else None,
            )
            rule_id = next((rid for bit, rid in
                            ((RULE_BIT[k], k) for k in RULE_BIT) if bit == rulemask), "")
            rule = RULES_BY_ID.get(rule_id)

            sources = []
            if cv:
                sources.append("ClinVar")
            if vp:
                sources.append("Ensembl VEP")
            if region is not None:
                sources.append("Ensembl GTF")

            w.writerow([
                f"chr{chrom}:{pos}:{ref}>{alt}", chrom, pos, ref, alt,
                VT_LABELS.get(vt, ""),
                gname or "", gid or "", gbio or "",
                REGION_LABELS.get(region, "") if region is not None else "",
                (cv[0] if cv else ""), (cv[1] if cv and cv[1] is not None else ""),
                (vp[1] if vp else ""), (vp[0] if vp else ""),
                (vp[2] if vp else ""), (vp[3] if vp else ""),
                "; ".join(sources), TIER_LABELS[tier],
                CATEGORY_LABELS[cat], "" if score is None else score,
                rule_id, rule.explain(e) if rule else "",
                "; ".join(missing_evidence(e)),
            ])
            exported += 1

    out.execute("DETACH DATABASE vdb")
    out.execute("DETACH DATABASE ann")
    db_size = os.path.getsize(PRIORITY_DB)
    out.close()
    src.close()
    print(f"      {human(exported)} rows exported in {time.time() - t0:,.0f}s")

    # ---- summary ---------------------------------------------------------
    print("[6/6] Writing summary ...")

    scores.sort()

    def pctile(p: float):
        if not scores:
            return None
        return scores[min(len(scores) - 1, int(len(scores) * p))]

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage": "variant_prioritisation",
        "engine": {
            "name": "GenomePredict India prioritisation engine",
            "version": "1.0",
            "config_file": os.path.relpath(config_path, PROJECT_ROOT).replace("\\", "/"),
            "config_version": cfg.get("version"),
            "disabled_rules": disabled,
            "approach": (
                "Ordered rule set; the first matching rule assigns the category. An "
                "additive score is computed only where ClinVar or VEP evidence exists, "
                "as an ordering aid within a category."
            ),
        },
        "what_priority_means": {
            "definition": (
                "Research prioritisation: how much a variant merits further study given "
                "the evidence held. It is not pathogenicity, not disease risk and not a "
                "clinical classification."
            ),
            "categories": CATEGORY_MEANINGS,
        },
        "counts": {
            "variants_evaluated": total,
            "by_category": {CATEGORY_LABELS[k]: cat_counts.get(k, 0)
                            for k in (CATEGORY_HIGH, CATEGORY_MODERATE,
                                      CATEGORY_LOW, CATEGORY_INSUFFICIENT)},
            "by_evidence_tier": {TIER_LABELS[k]: v
                                 for k, v in sorted(tier_counts.items(), reverse=True)},
            "by_rule": {k: rule_counts.get(k, 0) for k in RULE_BIT},
            "clinvar_records_available": len(clinvar),
            "vep_records_available": len(vep),
            "variants_with_a_score": len(scores),
        },
        "region_by_category": {CATEGORY_LABELS[k]: dict(v)
                               for k, v in sorted(region_by_cat.items(), reverse=True)},
        "top_genes_high_priority": [
            {"gene_name": g, "high_priority_variants": n}
            for g, n in gene_high.most_common(25)
        ],
        "score_distribution": {
            "count": len(scores),
            "min": scores[0] if scores else None,
            "p25": pctile(0.25), "median": pctile(0.5), "p75": pctile(0.75),
            "max": scores[-1] if scores else None,
            "note": (
                "A relative ordering aid computed from the configured weights. It has no "
                "absolute meaning, is not a probability, and is not comparable to any "
                "published pathogenicity score."
            ),
        },
        "rules": describe_rules(),
        "config_used": cfg,
        "outputs": {
            "database": os.path.relpath(PRIORITY_DB, PROJECT_ROOT).replace("\\", "/"),
            "database_size_bytes": db_size,
            "export_csv": os.path.relpath(EXPORT_PATH, PROJECT_ROOT).replace("\\", "/"),
            "export_rows": exported,
            "export_rule": (
                "Every variant with ClinVar or VEP evidence (evidence tier 2 and above). "
                "Variants with only positional annotation are not exported because there "
                "is nothing to report about them beyond their location."
            ),
        },
        "limitations": [
            "Priority is research prioritisation, not pathogenicity. A High category "
            "means the variant warrants a closer look, nothing more.",
            "Most of the catalogue falls into Insufficient evidence, which is the honest "
            "outcome: no ClinVar record and no VEP result means no basis for a judgement.",
            "The rules depend on evidence that covers a small fraction of the catalogue - "
            "ClinVar matched 17,063 variants and VEP covered a documented subset.",
            "ClinVar classifications are submitted assertions carrying a review level, "
            "not experimental proof.",
            "SIFT and PolyPhen-2 contributions to the score are computational predictions.",
            "A high-impact VEP consequence is not evidence of pathogenicity; many occur "
            "in genes tolerant of loss of function.",
            "The score's weights are a documented, configurable judgement, not a "
            "calibrated or externally validated model.",
            "Nothing here describes any individual: the source dataset holds no genotypes.",
            "This system has not been clinically validated and must not be used for "
            "diagnosis or any clinical decision.",
        ],
    }

    with open(SUMMARY_PATH, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    print()
    print(f"  Variants evaluated : {human(total)}")
    for k in (CATEGORY_HIGH, CATEGORY_MODERATE, CATEGORY_LOW, CATEGORY_INSUFFICIENT):
        n = cat_counts.get(k, 0)
        print(f"  {CATEGORY_LABELS[k]:<28} {human(n):>12}  ({n / total * 100:5.2f}%)")
    print()
    print("  Evidence tiers:")
    for k, v in sorted(tier_counts.items(), reverse=True):
        print(f"    {TIER_LABELS[k]:<46} {human(v):>12}")
    print()
    print("  Rules fired:")
    for rid in RULE_BIT:
        n = rule_counts.get(rid, 0)
        if n:
            print(f"    {rid:<36} {human(n):>12}")
    print()
    print(f"  Scored variants    : {human(len(scores))}"
          + (f"  (min {scores[0]}, median {pctile(0.5)}, max {scores[-1]})" if scores else ""))
    print(f"  Export             : {human(exported)} rows")
    print(f"  Database           : {human(db_size)} bytes")
    print()
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Prioritise annotated variants.")
    ap.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="rules JSON file")
    ap.add_argument("--limit", type=int, default=None, help="evaluate only N variants")
    args = ap.parse_args()
    run(args.config, args.limit)


if __name__ == "__main__":
    sys.exit(main())
