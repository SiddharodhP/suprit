"""
GenomePredict India - Phase 5: extend VEP coverage to every labelled variant.

Phase 3 ran VEP on a documented subset chosen by variant id, which - because
variant id follows genomic order - left coverage concentrated on chromosomes 1
and 2 (100% and 92%, versus under 3% everywhere else). That is fine for an
illustrative annotation layer but useless as a feature set for a genome-wide
machine-learning experiment.

This script annotates the remaining variants that carry a usable binary ClinVar
label (pathogenic-ish or benign-ish), so consequence features exist for the
whole labelled set rather than two chromosomes.

It APPENDS. The existing vep table is never dropped, and variants already
annotated are skipped, so Phase 3's results are preserved exactly.

The REST logic is imported from annotate_vep.py rather than copied, so there
remains one VEP implementation in the project.

Run:
    python -I src/annotation/extend_vep_labelled.py
    python -I src/annotation/extend_vep_labelled.py --limit 400   (short test)
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import annotate_vep as av  # noqa: E402  - the Phase 3 VEP implementation

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")
VARIANTS_DB = os.path.join(PROCESSED_DIR, "variants.db")
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")
COVERAGE_PATH = os.path.join(PROCESSED_DIR, "vep_coverage_report.json")

# A variant counts as binary-labelled when ClinVar asserts pathogenic-ish or
# benign-ish. 'Conflicting classifications of pathogenicity' contains the
# substring 'pathogenic', so it must be excluded explicitly.
BINARY_LABEL_SQL = """
    (   (lower(c.clnsig) LIKE '%pathogenic%' AND lower(c.clnsig) NOT LIKE '%conflict%')
     OR  lower(c.clnsig) LIKE '%benign%' )
"""


def human(n: int) -> str:
    return f"{n:,}"


def coverage_by_chromosome(conn: sqlite3.Connection) -> dict:
    """Labelled-variant VEP coverage per chromosome."""
    rows = conn.execute(f"""
        SELECT v.chrom,
               SUM(CASE WHEN p.vid IS NOT NULL THEN 1 ELSE 0 END) AS covered,
               COUNT(*) AS labelled
        FROM ann.clinvar c
        JOIN variants v      ON v.rowid = c.vid
        LEFT JOIN ann.vep p  ON p.vid = c.vid
        WHERE {BINARY_LABEL_SQL}
        GROUP BY v.chrom
    """).fetchall()
    order = [str(i) for i in range(1, 23)] + ["X", "Y"]
    out = {}
    for chrom, covered, labelled in rows:
        out[str(chrom)] = {
            "covered": int(covered), "labelled": int(labelled),
            "pct": round(covered / labelled * 100, 1) if labelled else 0.0,
        }
    return {k: out[k] for k in order if k in out}


def print_coverage(cov: dict, title: str) -> None:
    print(f"\n      {title}")
    print(f"      {'chrom':<8} {'covered':>9} {'labelled':>10} {'coverage':>10}")
    tc = tl = 0
    for c, r in cov.items():
        tc += r["covered"]
        tl += r["labelled"]
        print(f"      {c:<8} {r['covered']:>9} {r['labelled']:>10} {r['pct']:>9.1f}%")
    print(f"      {'TOTAL':<8} {tc:>9} {tl:>10} "
          f"{(tc / tl * 100 if tl else 0):>9.1f}%")


def run(limit: int | None) -> int:
    if not os.path.exists(ANNOT_DB):
        raise SystemExit("ERROR: annotations.db not found. Run the Phase 3 pipeline first.")

    conn = sqlite3.connect(ANNOT_DB)
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("ATTACH DATABASE ? AS vdb", (VARIANTS_DB,))
    # Make the attached names match the SQL above.
    conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    cur = conn.cursor()

    tables = {r[0] for r in cur.execute(
        "SELECT name FROM ann.sqlite_master WHERE type='table'")}
    if "vep" not in tables:
        raise SystemExit("ERROR: no vep table. Run Phase 3's annotate_vep.py first.")
    if "clinvar" not in tables:
        raise SystemExit("ERROR: no clinvar table. Run Phase 3's annotate_clinvar.py first.")

    before = cur.execute("SELECT COUNT(*) FROM ann.vep").fetchone()[0]
    print(f"[1/4] Existing VEP records (preserved): {human(before)}")

    # Coverage before, using the real variants table alias the helper expects.
    cur.execute("DETACH DATABASE vdb")
    conn2 = sqlite3.connect(f"file:{VARIANTS_DB}?mode=ro", uri=True)
    conn2.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    cov_before = coverage_by_chromosome(conn2)
    print_coverage(cov_before, "Coverage of labelled variants BEFORE extension")
    conn2.close()

    # ---- which variants still need annotating -----------------------------
    print("\n[2/4] Selecting labelled variants that have no VEP record ...")
    conn3 = sqlite3.connect(f"file:{VARIANTS_DB}?mode=ro", uri=True)
    conn3.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    todo = conn3.execute(f"""
        SELECT v.rowid, v.chrom, v.pos, v.ref, v.alt
        FROM ann.clinvar c
        JOIN variants v     ON v.rowid = c.vid
        LEFT JOIN ann.vep p ON p.vid = c.vid
        WHERE {BINARY_LABEL_SQL} AND p.vid IS NULL
        ORDER BY v.rowid
    """).fetchall()
    conn3.close()

    if limit:
        todo = todo[:limit]
    print(f"      {human(len(todo))} variants to annotate")
    if not todo:
        print("      Nothing to do - coverage is already complete.")
        conn.close()
        return 0

    software = av.ensembl_software()
    print(f"      Ensembl REST release {software.get('release')}")

    # ---- query VEP in batches --------------------------------------------
    print("\n[3/4] Querying the Ensembl VEP REST API (appending, never dropping) ...")
    t0 = time.time()
    stored = 0
    failed_chunks = 0
    csq_counts: Counter[str] = Counter()
    rows_out: list[tuple] = []

    lines = [f"{c} {p} . {r} {a} . . ." for _, c, p, r, a in todo]

    for i in range(0, len(lines), av.CHUNK):
        chunk_lines = lines[i:i + av.CHUNK]
        chunk_meta = todo[i:i + av.CHUNK]
        try:
            result = av.post_json(av.ENDPOINT, {"variants": chunk_lines})
        except Exception as exc:                        # noqa: BLE001
            failed_chunks += 1
            print(f"      chunk {i // av.CHUNK + 1}: FAILED "
                  f"({type(exc).__name__}: {exc})")
            continue

        by_input = {(e.get("input") or "").strip(): e for e in result}

        for line, (vid, *_rest) in zip(chunk_lines, chunk_meta):
            entry = by_input.get(line.strip())
            if entry is None:
                continue
            tc = av.pick_consequence(entry)
            msc = entry.get("most_severe_consequence")
            csq_counts[msc or "unknown"] += 1
            rows_out.append((
                vid, msc, ",".join(tc.get("consequence_terms") or []), tc.get("impact"),
                tc.get("gene_id"), tc.get("gene_symbol"),
                tc.get("transcript_id"), tc.get("biotype"),
                1 if tc.get("canonical") else 0,
                tc.get("exon"), tc.get("intron"),
                tc.get("amino_acids"), tc.get("codons"),
                str(tc.get("protein_start")) if tc.get("protein_start") else None,
                tc.get("sift_prediction"), tc.get("sift_score"),
                tc.get("polyphen_prediction"), tc.get("polyphen_score"),
                len(entry.get("transcript_consequences") or []),
            ))
            stored += 1

        if len(rows_out) >= 500:
            cur.executemany(
                "INSERT OR REPLACE INTO ann.vep VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows_out)
            conn.commit()
            rows_out.clear()

        done = min(i + av.CHUNK, len(lines))
        rate = done / max(time.time() - t0, 1)
        eta = (len(lines) - done) / rate if rate else 0
        print(f"      {human(done)} / {human(len(lines))} "
              f"({time.time() - t0:,.0f}s elapsed, ~{eta / 60:,.0f} min left, "
              f"{human(stored)} annotated)")

    if rows_out:
        cur.executemany(
            "INSERT OR REPLACE INTO ann.vep VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows_out)
    conn.commit()

    after = cur.execute("SELECT COUNT(*) FROM ann.vep").fetchone()[0]
    cur.executemany("INSERT OR REPLACE INTO ann.meta VALUES (?,?)", [
        ("vep_extended_for_ml", "true"),
        ("vep_extension_added", str(after - before)),
        ("vep_records_total", str(after)),
        ("vep_extension_at_utc", datetime.now(timezone.utc).isoformat(timespec="seconds")),
        ("vep_extension_release", str(software.get("release"))),
    ])
    conn.commit()
    conn.close()

    # ---- verify coverage --------------------------------------------------
    print("\n[4/4] Verifying coverage ...")
    conn4 = sqlite3.connect(f"file:{VARIANTS_DB}?mode=ro", uri=True)
    conn4.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    cov_after = coverage_by_chromosome(conn4)
    conn4.close()
    print_coverage(cov_after, "Coverage of labelled variants AFTER extension")

    total_cov = sum(r["covered"] for r in cov_after.values())
    total_lab = sum(r["labelled"] for r in cov_after.values())
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "purpose": (
            "Extend VEP consequence coverage to every ClinVar binary-labelled variant "
            "so the Phase 5 experiment can be evaluated genome-wide rather than on "
            "chromosomes 1-2 only."
        ),
        "ensembl_release": software.get("release"),
        "vep_records_before": before,
        "vep_records_after": after,
        "records_added": after - before,
        "variants_submitted": len(lines),
        "variants_annotated": stored,
        "failed_chunks": failed_chunks,
        "labelled_variants": total_lab,
        "labelled_variants_with_vep": total_cov,
        "labelled_coverage_percent": round(total_cov / total_lab * 100, 2) if total_lab else 0,
        "coverage_before_by_chromosome": cov_before,
        "coverage_after_by_chromosome": cov_after,
        "consequence_counts_added": dict(csq_counts.most_common()),
        "note": (
            "Existing VEP records were preserved; this run only inserted variants that "
            "had no record. Phase 3 outputs are unchanged."
        ),
    }
    with open(COVERAGE_PATH, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    print()
    print(f"  VEP records before : {human(before)}")
    print(f"  VEP records after  : {human(after)}  (+{human(after - before)})")
    print(f"  Labelled coverage  : {human(total_cov)} / {human(total_lab)} "
          f"({report['labelled_coverage_percent']}%)")
    print(f"  Failed chunks      : {failed_chunks}")
    print(f"  Report             : {os.path.relpath(COVERAGE_PATH, PROJECT_ROOT)}")
    print()
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="Extend VEP to all labelled variants.")
    ap.add_argument("--limit", type=int, default=None, help="annotate at most N variants")
    args = ap.parse_args()
    run(args.limit)


if __name__ == "__main__":
    sys.exit(main())
