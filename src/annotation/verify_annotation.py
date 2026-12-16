"""
GenomePredict India - Phase 3 verification.

Checks the annotations this project produced against their original sources,
independently of the code that generated them.

Three checks
------------
1. Gene assignment      A deterministic sample of annotated variants is sent to
                        the Ensembl REST overlap endpoint, which reports the
                        genes at that coordinate. Our stored gene is compared
                        with Ensembl's answer.

2. ClinVar records      A sample of matched variants is looked up again in the
                        downloaded ClinVar VCF by reading the file directly, and
                        the stored clinical significance is compared with the
                        line in the source file.

3. Assembly sanity      Confirms both the variant file and both annotation
                        sources state GRCh38, and that chromosome naming matches.

This is a check of the annotation pipeline, not of the biology.

Usage:
    python -I src/annotation/verify_annotation.py
    python -I src/annotation/verify_annotation.py --n 10 --offline
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import sys
import time
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")
SOURCES_DIR = os.path.join(PROJECT_ROOT, "dataset", "annotation_sources")

VARIANTS_DB = os.path.join(PROCESSED_DIR, "variants.db")
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")
CLINVAR_VCF = os.path.join(SOURCES_DIR, "clinvar_GRCh38.vcf.gz")
STATS_PATH = os.path.join(PROCESSED_DIR, "variant_statistics.json")

REST = "https://rest.ensembl.org"
USER_AGENT = "GenomePredictIndia-AcademicProject/1.0"


def rest_get(path: str, timeout: int = 60):
    req = urllib.request.Request(
        REST + path,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(VARIANTS_DB)
    conn.row_factory = sqlite3.Row
    conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    return conn


def check_assembly(conn: sqlite3.Connection) -> dict:
    print("=" * 68)
    print("  CHECK 1  Genome assembly and chromosome naming")
    print("=" * 68)

    with open(STATS_PATH, encoding="utf-8") as fh:
        stats = json.load(fh)
    variant_ref = stats["vcf_header"]["reference"]
    variant_asm = stats["genome_assembly"]["assembly"]

    clinvar_ref = None
    if os.path.exists(CLINVAR_VCF):
        with gzip.open(CLINVAR_VCF, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.startswith("#"):
                    break
                if line.startswith("##reference="):
                    clinvar_ref = line.strip().split("=", 1)[1]

    meta = {k: v for k, v in conn.execute("SELECT key, value FROM ann.meta")}

    # Chromosome naming: do the names in our table look like Ensembl's?
    ours = {r[0] for r in conn.execute(
        "SELECT DISTINCT chrom FROM ann.genes LIMIT 40")}
    sample_variant_chroms = {r[0] for r in conn.execute(
        "SELECT DISTINCT chrom FROM variants WHERE chrom IN "
        "('1','2','X','Y','chr1','chr2')")}

    naming_ok = bool(ours & sample_variant_chroms) and not any(
        c.startswith("chr") for c in sample_variant_chroms)

    print(f"  Variant file reference    : {variant_ref}  ({variant_asm})")
    print(f"  ClinVar reference         : {clinvar_ref}")
    print(f"  GTF file                  : {meta.get('gtf_file')}")
    print(f"  Annotation assembly       : {meta.get('assembly')}")
    print(f"  Ensembl release           : {meta.get('ensembl_release')}")
    print(f"  Chromosome naming matches : {'YES' if naming_ok else 'NO'}")
    print(f"    sample from variants    : {sorted(sample_variant_chroms)}")

    ok = (
        variant_asm.startswith("GRCh38")
        and (clinvar_ref or "").startswith("GRCh38")
        and (meta.get("assembly") or "").startswith("GRCh38")
        and naming_ok
    )
    print(f"  RESULT: {'PASS' if ok else 'FAIL'}")
    return {
        "passed": ok,
        "variant_reference": variant_ref,
        "variant_assembly": variant_asm,
        "clinvar_reference": clinvar_ref,
        "annotation_assembly": meta.get("assembly"),
        "ensembl_release": meta.get("ensembl_release"),
        "chromosome_naming_consistent": naming_ok,
    }


def check_genes(conn: sqlite3.Connection, n: int, offline: bool) -> dict:
    print()
    print("=" * 68)
    print(f"  CHECK 2  Gene assignment vs the Ensembl REST API ({n} variants)")
    print("=" * 68)

    if offline:
        print("  Skipped (--offline).")
        return {"skipped": True}

    # Deterministic sample spread across the table: every (total // n)th genic row.
    total = conn.execute(
        "SELECT COUNT(*) FROM ann.variant_gene WHERE gidx IS NOT NULL").fetchone()[0]
    step = max(1, total // n)

    rows = conn.execute("""
        SELECT v.chrom, v.pos, v.ref, v.alt, g.gene_name, g.gene_id, vg.region
        FROM (SELECT vid, gidx, region,
                     ROW_NUMBER() OVER (ORDER BY vid) AS rn
              FROM ann.variant_gene WHERE gidx IS NOT NULL) vg
        JOIN ann.genes g ON g.gidx = vg.gidx
        JOIN variants v ON v.rowid = vg.vid
        WHERE vg.rn % ? = 0 LIMIT ?
    """, (step, n)).fetchall()

    agree = disagree = failed = 0
    details = []

    for r in rows:
        pos = r["pos"]
        path = (f"/overlap/region/human/{r['chrom']}:{pos}-{pos}"
                f"?feature=gene;content-type=application/json")
        try:
            genes = rest_get(path)
        except Exception as exc:                        # noqa: BLE001
            failed += 1
            print(f"  {r['chrom']}:{pos:<12} REST error: {type(exc).__name__}")
            time.sleep(1)
            continue

        ensembl_ids = {g.get("gene_id") for g in genes}
        ensembl_names = {g.get("external_name") for g in genes if g.get("external_name")}
        match = r["gene_id"] in ensembl_ids

        if match:
            agree += 1
            mark = "OK  "
        else:
            disagree += 1
            mark = "DIFF"

        print(f"  {mark} {r['chrom']}:{pos:<12} ours={r['gene_name'] or r['gene_id']:<18}"
              f" ensembl={','.join(sorted(n for n in ensembl_names)) or '(none)'}")

        details.append({
            "chrom": r["chrom"], "pos": pos,
            "our_gene_id": r["gene_id"], "our_gene_name": r["gene_name"],
            "our_region": r["region"],
            "ensembl_gene_ids": sorted(i for i in ensembl_ids if i),
            "ensembl_gene_names": sorted(ensembl_names),
            "agrees": match,
        })
        time.sleep(0.12)      # stay well inside the REST rate limit

    checked = agree + disagree
    rate = round(agree / checked * 100, 1) if checked else None
    print(f"\n  Agreement: {agree}/{checked}"
          + (f" ({rate}%)" if rate is not None else "")
          + (f", {failed} request failures" if failed else ""))
    print(f"  RESULT: {'PASS' if checked and agree == checked else 'REVIEW'}")

    return {
        "checked": checked, "agree": agree, "disagree": disagree,
        "request_failures": failed, "agreement_percent": rate,
        "details": details,
    }


def check_clinvar(conn: sqlite3.Connection, n: int) -> dict:
    print()
    print("=" * 68)
    print(f"  CHECK 3  ClinVar records vs the source VCF ({n} variants)")
    print("=" * 68)

    has = conn.execute(
        "SELECT COUNT(*) FROM ann.sqlite_master WHERE type='table' AND name='clinvar'"
    ).fetchone()[0]
    if not has:
        print("  Skipped: ClinVar stage has not been run.")
        return {"skipped": True}
    if not os.path.exists(CLINVAR_VCF):
        print("  Skipped: source ClinVar VCF not present.")
        return {"skipped": True}

    total = conn.execute("SELECT COUNT(*) FROM ann.clinvar").fetchone()[0]
    step = max(1, total // n)
    rows = conn.execute("""
        SELECT v.chrom, v.pos, v.ref, v.alt, c.clnsig, c.variation_id
        FROM (SELECT vid, clnsig, variation_id,
                     ROW_NUMBER() OVER (ORDER BY vid) AS rn FROM ann.clinvar) c
        JOIN variants v ON v.rowid = c.vid
        WHERE c.rn % ? = 0 LIMIT ?
    """, (step, n)).fetchall()

    wanted = {(r["chrom"], r["pos"], r["ref"], r["alt"]): r for r in rows}
    found: dict = {}

    print(f"  Scanning the source VCF for {len(wanted)} records ...")
    with gzip.open(CLINVAR_VCF, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 8:
                continue
            for one_alt in p[4].split(","):
                key = (p[0], int(p[1]), p[3].upper(), one_alt.upper())
                if key in wanted and key not in found:
                    sig = None
                    for field in p[7].split(";"):
                        if field.startswith("CLNSIG="):
                            sig = field[7:]
                    found[key] = {"variation_id": p[2], "clnsig": sig}
            if len(found) == len(wanted):
                break

    agree = disagree = missing = 0
    details = []
    for key, r in wanted.items():
        src = found.get(key)
        if src is None:
            missing += 1
            status = "MISSING"
            ok = False
        else:
            ok = (src["clnsig"] == r["clnsig"]
                  and src["variation_id"] == r["variation_id"])
            status = "OK" if ok else "DIFF"
            if ok:
                agree += 1
            else:
                disagree += 1
        details.append({
            "chrom": key[0], "pos": key[1], "ref": key[2], "alt": key[3],
            "stored_clnsig": r["clnsig"], "stored_variation_id": r["variation_id"],
            "source_clnsig": (src or {}).get("clnsig"),
            "source_variation_id": (src or {}).get("variation_id"),
            "agrees": ok,
        })
        print(f"  {status:<8} {key[0]}:{key[1]:<12} {r['clnsig']}")

    print(f"\n  Agreement: {agree}/{len(wanted)}"
          + (f", {disagree} differing, {missing} not found" if disagree or missing else ""))
    print(f"  RESULT: {'PASS' if agree == len(wanted) else 'REVIEW'}")
    return {"checked": len(wanted), "agree": agree, "disagree": disagree,
            "not_found": missing, "details": details}


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify Phase 3 annotations against sources.")
    ap.add_argument("--n", type=int, default=15, help="sample size per check")
    ap.add_argument("--offline", action="store_true", help="skip the REST check")
    args = ap.parse_args()

    if not os.path.exists(ANNOT_DB):
        raise SystemExit("ERROR: annotations.db not found. Run: python run_annotation.py")

    conn = connect()
    try:
        report = {
            "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "assembly_check": check_assembly(conn),
            "gene_check": check_genes(conn, args.n, args.offline),
            "clinvar_check": check_clinvar(conn, args.n),
        }
    finally:
        conn.close()

    out = os.path.join(PROJECT_ROOT, "results", "annotation_verification.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    print()
    print("=" * 68)
    print(f"  Report written to {os.path.relpath(out, PROJECT_ROOT)}")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(main())
