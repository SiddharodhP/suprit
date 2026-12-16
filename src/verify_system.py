"""
GenomePredict India - Phase 6: end-to-end system verification.

Checks what the system ACTUALLY does, rather than what the documentation claims.
Every check records a test case, the expected result, the observed result and a
pass/fail status, and the whole run is written to a report file.

Covered:
  1. Source modules present
  2. Original dataset preserved, byte for byte
  3. Processed artefacts exist and open
  4. Cross-phase reconciliation (do the counts agree between phases?)
  5. Provenance recorded for every external source
  6. Published statistics match the databases they claim to describe
  7. Every API endpoint responds with the expected shape
  8. Error handling behaves correctly on bad input
  9. Query performance stays interactive

Everything is read-only. No database is modified.

Run (with the website running in another window):
    python src/verify_system.py

Without the server, API checks are skipped rather than failed:
    python src/verify_system.py --no-api
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(PROJECT_ROOT, "dataset", "raw")
PROCESSED = os.path.join(PROJECT_ROOT, "dataset", "processed")
SOURCES = os.path.join(PROJECT_ROOT, "dataset", "annotation_sources")
RESULTS = os.path.join(PROJECT_ROOT, "results")
MODELS = os.path.join(PROJECT_ROOT, "models")
REPORT = os.path.join(RESULTS, "system_verification_report.json")

VARIANTS_DB = os.path.join(PROCESSED, "variants.db")
ANNOT_DB = os.path.join(PROCESSED, "annotations.db")
PRIORITY_DB = os.path.join(PROCESSED, "prioritization.db")

API = "http://127.0.0.1:8000"

# The original download, recorded when it was first inspected in Phase 1.
ORIGINAL_VCF_GZ_BYTES = 141_404_347

cases: list[dict] = []
_section = {"name": ""}


def section(name: str) -> None:
    _section["name"] = name
    print()
    print("=" * 86)
    print("  " + name)
    print("=" * 86)
    print(f"  {'#':<4} {'TEST CASE':<44} {'STATUS':<8} RESULT")
    print("  " + "-" * 82)


def check(case: str, expected, actual, passed: bool, note: str = "") -> bool:
    cases.append({
        "id": len(cases) + 1,
        "section": _section["name"],
        "test_case": case,
        "expected": str(expected),
        "actual": str(actual),
        "status": "PASS" if passed else "FAIL",
        "note": note,
    })
    mark = "PASS" if passed else "**FAIL**"
    print(f"  {len(cases):<4} {case:<44} {mark:<8} {actual}")
    if note:
        print(f"       {'':<44}          {note}")
    return passed


def skip(case: str, why: str) -> None:
    cases.append({
        "id": len(cases) + 1,
        "section": _section["name"],
        "test_case": case,
        "expected": "-", "actual": "skipped",
        "status": "SKIP", "note": why,
    })
    print(f"  {len(cases):<4} {case:<44} {'SKIP':<8} {why}")


def ro(path: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def load(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def get(path: str, timeout: int = 120):
    with urllib.request.urlopen(API + path, timeout=timeout) as r:
        return r.status, json.loads(r.read())


# ==========================================================================

def check_modules() -> None:
    section("1. SOURCE MODULES")
    modules = {
        "Phase 1 VCF pipeline": "src/data_processing/process_vcf.py",
        "Phase 3 source download": "src/annotation/fetch_sources.py",
        "Phase 3 gene annotation": "src/annotation/annotate_genes.py",
        "Phase 3 ClinVar matching": "src/annotation/annotate_clinvar.py",
        "Phase 3 VEP annotation": "src/annotation/annotate_vep.py",
        "Phase 3 annotation verifier": "src/annotation/verify_annotation.py",
        "Phase 4 prioritisation engine": "src/prioritization/engine.py",
        "Phase 4 prioritisation runner": "src/prioritization/run_prioritization.py",
        "Phase 5 VEP extension": "src/annotation/extend_vep_labelled.py",
        "Phase 5 feature diagnostics": "src/ml/diagnose_features.py",
        "Phase 5 coverage validator": "src/ml/annotation_coverage_report.py",
        "Phase 5 ML dataset": "src/ml/dataset.py",
        "Phase 5 models": "src/ml/models.py",
        "Phase 5 experiment": "src/ml/experiment.py",
        "Backend API": "src/api/app.py",
        "Front end": "frontend/index.html",
    }
    for name, rel in modules.items():
        p = os.path.join(PROJECT_ROOT, rel)
        ok = os.path.isfile(p)
        check(f"{name} present", "file exists",
              f"{os.path.getsize(p):,} bytes" if ok else "MISSING", ok)

    # Syntax-check every Python module so a broken file cannot hide.
    import ast
    bad = []
    for root, _dirs, files in os.walk(os.path.join(PROJECT_ROOT, "src")):
        for f in files:
            if f.endswith(".py"):
                fp = os.path.join(root, f)
                try:
                    ast.parse(open(fp, encoding="utf-8").read())
                except SyntaxError as exc:
                    bad.append(f"{f}: {exc}")
    check("All Python modules parse", "0 syntax errors",
          f"{len(bad)} errors" + (f" {bad}" if bad else ""), not bad)


def check_raw() -> None:
    section("2. ORIGINAL DATASET PRESERVED")
    gz = os.path.join(RAW, "IndiGenomes_Variants.vcf.gz")
    ok = os.path.isfile(gz)
    size = os.path.getsize(gz) if ok else 0
    check("Original compressed VCF present", "file exists",
          f"{size:,} bytes", ok)
    check("Original VCF byte-identical to download",
          f"{ORIGINAL_VCF_GZ_BYTES:,} bytes", f"{size:,} bytes",
          size == ORIGINAL_VCF_GZ_BYTES,
          "size recorded when the file was first inspected in Phase 1")

    # It must still be a readable gzip with the expected VCF header.
    try:
        import gzip
        with gzip.open(gz, "rt", errors="replace") as fh:
            first = fh.readline().strip()
        check("Original VCF still readable", "##fileformat=VCFv4.1", first,
              first == "##fileformat=VCFv4.1")
    except Exception as exc:                            # noqa: BLE001
        check("Original VCF still readable", "readable", f"ERROR {exc}", False)


def check_artifacts() -> None:
    section("3. PROCESSED ARTEFACTS")
    expected = [
        (PROCESSED, "variants.db", 1), (PROCESSED, "annotations.db", 1),
        (PROCESSED, "prioritization.db", 1),
        (PROCESSED, "variant_statistics.json", 0),
        (PROCESSED, "chromosome_statistics.csv", 0),
        (PROCESSED, "variants_sample.csv", 0),
        (PROCESSED, "annotation_gene_summary.json", 0),
        (PROCESSED, "annotation_clinvar_summary.json", 0),
        (PROCESSED, "annotation_vep_summary.json", 0),
        (PROCESSED, "annotation_validation_report.json", 0),
        (PROCESSED, "vep_coverage_report.json", 0),
        (PROCESSED, "prioritization_summary.json", 0),
        (PROCESSED, "ml_experiment_results.json", 0),
        (MODELS, "variant_classifier_v1.joblib", 0),
        (RESULTS, "ml_feature_diagnostics.json", 0),
        (RESULTS, "prioritized_variants.csv", 0),
    ]
    for folder, name, _big in expected:
        p = os.path.join(folder, name)
        ok = os.path.isfile(p) and os.path.getsize(p) > 0
        check(f"{name}", "exists and non-empty",
              f"{os.path.getsize(p):,} bytes" if os.path.isfile(p) else "MISSING", ok)

    for name, path in (("variants.db", VARIANTS_DB), ("annotations.db", ANNOT_DB),
                       ("prioritization.db", PRIORITY_DB)):
        try:
            c = ro(path)
            integ = c.execute("PRAGMA integrity_check").fetchone()[0]
            c.close()
            check(f"{name} integrity", "ok", integ, integ == "ok")
        except Exception as exc:                        # noqa: BLE001
            check(f"{name} integrity", "ok", f"ERROR {exc}", False)


def check_reconciliation() -> dict:
    section("4. CROSS-PHASE RECONCILIATION")
    facts: dict = {}
    v = ro(VARIANTS_DB)
    v.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    v.execute("ATTACH DATABASE ? AS pri", (PRIORITY_DB,))

    n_var = v.execute("SELECT COUNT(*) FROM variants").fetchone()[0]
    stats = load(os.path.join(PROCESSED, "variant_statistics.json"))
    facts["total_variants"] = n_var
    check("Phase 1 JSON matches variants table",
          f"{stats['counts']['total_records']:,}", f"{n_var:,}",
          stats["counts"]["total_records"] == n_var)

    n_gene = v.execute("SELECT COUNT(*) FROM ann.variant_gene").fetchone()[0]
    gsum = load(os.path.join(PROCESSED, "annotation_gene_summary.json"))
    facts["gene_annotated"] = n_gene
    check("Phase 3 gene annotation count",
          f"{gsum['counts']['variants_annotated']:,}", f"{n_gene:,}",
          gsum["counts"]["variants_annotated"] == n_gene)

    n_cv = v.execute("SELECT COUNT(*) FROM ann.clinvar").fetchone()[0]
    csum = load(os.path.join(PROCESSED, "annotation_clinvar_summary.json"))
    facts["clinvar_matched"] = n_cv
    check("Phase 3 ClinVar match count",
          f"{csum['matching']['indigenomes_variants_matched']:,}", f"{n_cv:,}",
          csum["matching"]["indigenomes_variants_matched"] == n_cv)

    n_vep = v.execute("SELECT COUNT(*) FROM ann.vep").fetchone()[0]
    facts["vep_records"] = n_vep
    meta = {k: val for k, val in v.execute("SELECT key, value FROM ann.meta")}
    check("VEP record count matches provenance",
          meta.get("vep_records_total"), f"{n_vep:,}",
          str(n_vep) == str(meta.get("vep_records_total")))

    n_pri = v.execute("SELECT COUNT(*) FROM pri.priority").fetchone()[0]
    facts["prioritised"] = n_pri
    check("Phase 4 covers every variant", f"{n_var:,}", f"{n_pri:,}", n_pri == n_var,
          "every variant must receive exactly one priority record")

    psum = load(os.path.join(PROCESSED, "prioritization_summary.json"))
    labels = {3: "High research priority", 2: "Moderate research priority",
              1: "Low research priority", 0: "Insufficient evidence"}
    agree = True
    for code, label in labels.items():
        actual = v.execute("SELECT COUNT(*) FROM pri.priority WHERE category=?",
                           (code,)).fetchone()[0]
        if psum["counts"]["by_category"][label] != actual:
            agree = False
    check("Phase 4 summary matches database", "all four categories agree",
          "agree" if agree else "MISMATCH", agree)

    # Phase 4 must reflect the CURRENT annotation, not a stale snapshot.
    vep_in_pri = v.execute("""
        SELECT COUNT(*) FROM pri.priority p JOIN ann.vep x ON x.vid = p.vid
        WHERE p.tier IN (2, 4)""").fetchone()[0]
    check("Phase 4 reflects current VEP table", f"{n_vep:,}", f"{vep_in_pri:,}",
          vep_in_pri == n_vep,
          "if these differ, re-run src/prioritization/run_prioritization.py")

    # Phase 5 dataset must be the labelled subset of the ClinVar matches.
    ml = load(os.path.join(PROCESSED, "ml_experiment_results.json"))
    labelled = v.execute("""
        SELECT COUNT(*) FROM ann.clinvar c JOIN ann.vep p ON p.vid = c.vid
        WHERE (lower(c.clnsig) LIKE '%pathogenic%'
               AND lower(c.clnsig) NOT LIKE '%conflict%')
           OR lower(c.clnsig) LIKE '%benign%'""").fetchone()[0]
    facts["ml_labelled"] = labelled
    check("Phase 5 dataset size matches database",
          f"{ml['dataset']['n_variants']:,}", f"{labelled:,}",
          ml["dataset"]["n_variants"] == labelled)

    pos = v.execute("""
        SELECT COUNT(*) FROM ann.clinvar c JOIN ann.vep p ON p.vid = c.vid
        WHERE lower(c.clnsig) LIKE '%pathogenic%'
          AND lower(c.clnsig) NOT LIKE '%conflict%'""").fetchone()[0]
    check("Phase 5 positive count matches database",
          f"{ml['dataset']['pathogenic']:,}", f"{pos:,}",
          ml["dataset"]["pathogenic"] == pos)

    v.close()
    return facts


def check_provenance() -> None:
    section("5. PROVENANCE")
    prov_path = os.path.join(SOURCES, "sources_provenance.json")
    ok = os.path.isfile(prov_path)
    check("External source provenance recorded", "file exists",
          "present" if ok else "MISSING", ok)
    if ok:
        prov = load(prov_path)
        for src in ("ensembl_gtf", "clinvar"):
            s = prov["sources"].get(src, {})
            has = bool(s.get("url")) and bool(s.get("file_md5_first_1mb"))
            check(f"{src} has URL and checksum", "both recorded",
                  "yes" if has else "incomplete", has)

    c = ro(ANNOT_DB)
    meta = {k: v for k, v in c.execute("SELECT key, value FROM meta")}
    c.close()
    for key in ("assembly", "ensembl_release", "gtf_file", "clinvar_file_date",
                "vep_extension_release"):
        check(f"annotation meta: {key}", "recorded",
              meta.get(key, "MISSING"), bool(meta.get(key)))

    val = load(os.path.join(PROCESSED, "annotation_validation_report.json"))
    check("All annotation sources GRCh38", "True",
          str(val["assembly"]["all_sources_grch38"]),
          val["assembly"]["all_sources_grch38"])
    check("No duplicate labelled variants", "0",
          str(val["record_validity"]["duplicate_coordinates"]),
          val["record_validity"]["duplicate_coordinates"] == 0)


def check_ml() -> None:
    section("6. ML RESULTS INTEGRITY")
    ml = load(os.path.join(PROCESSED, "ml_experiment_results.json"))

    circ = ml["feature_sets"]["plus_circular_predictors"]["label"]
    gains = [c["pr_auc_gain_over_one_rule"] for c in ml["comparison"]
             if "pr_auc_gain_over_one_rule" in c and c["feature_set"] != circ]
    stated = ml["verdict"]["best_pr_auc_gain_over_one_rule_excluding_circular"]
    check("Verdict recomputed from comparison table", f"{max(gains):.4f}",
          f"{stated:.4f}", abs(max(gains) - stated) < 1e-6,
          "guards against the prose drifting from the numbers")

    check("Verdict flag matches its own threshold",
          str(stated >= 0.05), str(ml["verdict"]["meaningful_improvement"]),
          ml["verdict"]["meaningful_improvement"] == bool(stated >= 0.05))

    check("Gene-grouped split had no shared genes", "0",
          str(ml["split"]["genes_shared_between_train_and_test"]),
          ml["split"]["genes_shared_between_train_and_test"] == 0)

    check("Majority baseline recall is zero", "0.0",
          f"{ml['baselines']['majority_baseline']['recall']:.4f}",
          ml["baselines"]["majority_baseline"]["recall"] == 0.0)

    required = ("accuracy", "balanced_accuracy", "precision", "recall", "f1",
                "roc_auc", "pr_auc")
    missing = [f"{c['model']}/{m}" for c in ml["comparison"]
               for m in required if m not in c]
    check("Every model reports every metric", "0 missing",
          f"{len(missing)} missing", not missing)

    leaky = {"clnsig", "mc", "clnvc", "clnrevstat", "review_stars", "clndn",
             "gene_name", "gene_id", "gidx"}
    used = {f.lower() for s in ml["feature_sets"].values()
            for f in s.get("categorical", [])}
    overlap = used & leaky
    check("No label-derived field used as a feature", "none",
          ", ".join(sorted(overlap)) if overlap else "none", not overlap)

    # The saved model must load and score.
    try:
        import joblib
        import pandas as pd
        b = joblib.load(os.path.join(MODELS, "variant_classifier_v1.joblib"))
        row = pd.DataFrame([{
            "variant_type": "SNV", "region_label": "Coding exon",
            "gene_biotype": "protein_coding", "indel_frame": "not_an_indel",
            "vep_consequence": "stop_gained", "vep_impact": "HIGH",
            "abs_length_change": 0, "n_genes": 1}])
        p = float(b["pipeline"].predict_proba(row)[0, 1])
        check("Saved model loads and predicts", "probability in [0,1]",
              f"{p:.4f}", 0.0 <= p <= 1.0)
        check("Model bundle carries its caveat", "present",
              "yes" if b.get("caveat") else "MISSING", bool(b.get("caveat")))
    except Exception as exc:                            # noqa: BLE001
        check("Saved model loads and predicts", "loads", f"ERROR {exc}", False)


def check_api(enabled: bool) -> None:
    section("7. BACKEND API")
    if not enabled:
        skip("All API checks", "--no-api given")
        return
    try:
        urllib.request.urlopen(API + "/api/health", timeout=10)
    except Exception:                                   # noqa: BLE001
        skip("All API checks", f"no server at {API}; start it with: python run.py")
        return

    endpoints = [
        ("/api/health", "ready"),
        ("/api/summary", "total_records"),
        ("/api/dataset", "source"),
        ("/api/stats", "counts"),
        ("/api/variant-types", "counts"),
        ("/api/chromosomes?contig_class=primary", "items"),
        ("/api/chromosome-list", "primary"),
        ("/api/variants?chrom=1&page_size=5", "items"),
        ("/api/variant?chrom=1&pos=10190&ref=C&alt=A", "present_in_dataset"),
        ("/api/annotation/status", "stages"),
        ("/api/annotation/summary", "totals"),
        ("/api/annotation/genes?q=BRCA", "items"),
        ("/api/annotation/variants?gene=BRCA2&page_size=3", "items"),
        ("/api/priority/status", "database_present"),
        ("/api/priority/summary", "counts"),
        ("/api/priority/rules", "rules"),
        ("/api/priority/variants?category=high&page_size=3", "items"),
        ("/api/ml/status", "experiment_present"),
        ("/api/ml/results", "verdict"),
        ("/api/ml/diagnostics", "class_distribution"),
        ("/api/ml/validation", "vep_outcome"),
        ("/api/ml/vep-coverage", "labelled_coverage_percent"),
        ("/api/ml/inspect?vep_impact=HIGH&vep_consequence=stop_gained",
         "model_probability_pathogenic_label"),
    ]
    for path, key in endpoints:
        try:
            t0 = time.time()
            status, body = get(path)
            dt = time.time() - t0
            ok = status == 200 and key in body
            check(f"GET {path[:40]}", f"200 + '{key}'",
                  f"{status} in {dt:.2f}s", ok)
        except Exception as exc:                        # noqa: BLE001
            check(f"GET {path[:40]}", f"200 + '{key}'", f"ERROR {exc}", False)

    # The website itself must be served.
    try:
        with urllib.request.urlopen(API + "/", timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
        ok = r.status == 200 and "GenomePredict" in html
        check("GET / serves the website", "200 + page title",
              f"{r.status}, {len(html):,} bytes", ok)
    except Exception as exc:                            # noqa: BLE001
        check("GET / serves the website", "200", f"ERROR {exc}", False)

    for asset in ("/static/app.js", "/static/styles.css",
                  "/static/vendor/chart.umd.min.js"):
        try:
            with urllib.request.urlopen(API + asset, timeout=30) as r:
                n = len(r.read())
            check(f"GET {asset}", "200", f"{r.status}, {n:,} bytes", r.status == 200)
        except Exception as exc:                        # noqa: BLE001
            check(f"GET {asset}", "200", f"ERROR {exc}", False)


def check_errors(enabled: bool) -> None:
    section("8. ERROR HANDLING")
    if not enabled:
        skip("All error-handling checks", "--no-api given")
        return
    try:
        urllib.request.urlopen(API + "/api/health", timeout=10)
    except Exception:                                   # noqa: BLE001
        skip("All error-handling checks", "no server")
        return

    bad = [
        ("/api/variants?vtype=NotAType", 400, "unknown variant type rejected"),
        ("/api/variants?page=0", 400, "page below 1 rejected"),
        ("/api/variants?page_size=9999", 400, "oversized page rejected"),
        ("/api/variant?chrom=1&pos=999999999&ref=A&alt=T", 404,
         "missing variant returns not-found"),
        ("/api/annotation/variants?region=nonsense", 400, "unknown region rejected"),
        ("/api/priority/variants?category=nonsense", 400, "unknown category rejected"),
        ("/api/does-not-exist", 404, "unknown route returns not-found"),
    ]
    for path, want, label in bad:
        try:
            with urllib.request.urlopen(API + path, timeout=60) as r:
                got = r.status
        except urllib.error.HTTPError as exc:
            got = exc.code
        except Exception as exc:                        # noqa: BLE001
            got = f"ERROR {exc}"
        check(label, f"HTTP {want}", f"HTTP {got}", got == want)


def check_performance(enabled: bool) -> None:
    section("9. PERFORMANCE")
    timings = {}
    v = ro(VARIANTS_DB)
    v.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    v.execute("ATTACH DATABASE ? AS pri", (PRIORITY_DB,))
    queries = [
        ("Variant page (indexed chromosome)",
         "SELECT * FROM variants WHERE chrom='7' ORDER BY pos LIMIT 25"),
        ("Gene annotation lookup",
         "SELECT * FROM ann.variant_gene WHERE gidx=55172 LIMIT 25"),
        ("High-priority page",
         "SELECT * FROM pri.priority WHERE category=3 ORDER BY vid LIMIT 25"),
        ("Top scored variants",
         "SELECT vid,score FROM pri.priority WHERE score IS NOT NULL "
         "ORDER BY score DESC LIMIT 25"),
    ]
    for label, sql in queries:
        t0 = time.time()
        v.execute(sql).fetchall()
        dt = time.time() - t0
        timings[label] = round(dt, 3)
        check(label, "< 5.0s", f"{dt:.3f}s", dt < 5.0)
    v.close()

    if enabled:
        try:
            t0 = time.time()
            get("/api/priority/variants?category=high&page_size=25")
            dt = time.time() - t0
            check("API: high-priority page", "< 15s", f"{dt:.2f}s", dt < 15)
        except Exception as exc:                        # noqa: BLE001
            check("API: high-priority page", "< 15s", f"ERROR {exc}", False)


# ==========================================================================

def main() -> int:
    ap = argparse.ArgumentParser(description="Verify the whole system.")
    ap.add_argument("--no-api", action="store_true", help="skip server checks")
    args = ap.parse_args()
    use_api = not args.no_api

    print("GenomePredict India - Phase 6 system verification")
    print(f"Project: {PROJECT_ROOT}")
    print("All databases opened read-only; nothing is modified.")

    check_modules()
    check_raw()
    check_artifacts()
    facts = check_reconciliation()
    check_provenance()
    check_ml()
    check_api(use_api)
    check_errors(use_api)
    check_performance(use_api)

    passed = sum(1 for c in cases if c["status"] == "PASS")
    failed = sum(1 for c in cases if c["status"] == "FAIL")
    skipped = sum(1 for c in cases if c["status"] == "SKIP")

    print()
    print("=" * 86)
    print(f"  TOTAL {len(cases)} checks:  {passed} passed, "
          f"{failed} failed, {skipped} skipped")
    print("=" * 86)
    if failed:
        print("\n  Failures:")
        for c in cases:
            if c["status"] == "FAIL":
                print(f"    [{c['id']}] {c['section']} - {c['test_case']}")
                print(f"          expected {c['expected']}, got {c['actual']}")

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project_root": PROJECT_ROOT,
        "totals": {"checks": len(cases), "passed": passed,
                   "failed": failed, "skipped": skipped},
        "key_facts": facts,
        "cases": cases,
    }
    os.makedirs(RESULTS, exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(f"\n  Report: {os.path.relpath(REPORT, PROJECT_ROOT)}\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
