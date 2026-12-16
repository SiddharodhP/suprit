"""
GenomePredict India - Phase 3, step 4: Ensembl VEP transcript consequences.

Runs the Ensembl Variant Effect Predictor over a **documented subset** of the
IndiGenomes catalogue using the public Ensembl REST API, and records transcript
level consequences, amino-acid changes and the SIFT / PolyPhen-2 computational
predictions.

Why a subset
------------
VEP is the right tool for transcript-level consequence calling, but the public
REST API accepts 200 variants per request under a shared rate limit. Annotating
all 18,016,257 records that way is not reasonable, and installing VEP locally
needs a multi-gigabyte cache that does not fit this project's timeline.

So this stage annotates a subset chosen by an explicit, reproducible rule:
  * every variant that matched a ClinVar record, and
  * an evenly spaced sample of coding-exon variants,
both ordered by variant id so the same subset is produced on every run.

The web interface labels VEP results as covering a subset, and never implies
that an un-annotated variant has no consequence.

Evidence types produced here
----------------------------
  consequence terms, amino acid change, transcript   computational annotation
                                                     against Ensembl transcripts
  SIFT, PolyPhen-2                                   computational PREDICTIONS,
                                                     not experimental findings and
                                                     not clinical evidence

Usage:
    python -I src/annotation/annotate_vep.py
    python -I src/annotation/annotate_vep.py --limit 1000
    python -I src/annotation/annotate_vep.py --clinvar-only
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
from collections import Counter
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")
VARIANTS_DB = os.path.join(PROCESSED_DIR, "variants.db")
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")

REST = "https://rest.ensembl.org"
ENDPOINT = (f"{REST}/vep/human/region"
            "?content-type=application/json&sift=b&polyphen=b&canonical=1&numbers=1")
CHUNK = 200           # Ensembl's documented maximum per POST
USER_AGENT = "GenomePredictIndia-AcademicProject/1.0"

DEFAULT_CLINVAR_CAP = 3000
DEFAULT_CDS_SAMPLE = 2000

REGION_CDS = 3


def human(n: int) -> str:
    return f"{n:,}"


def post_json(url: str, payload: dict, attempts: int = 6) -> list:
    """POST with retry, honouring Ensembl's rate-limit headers."""
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Accept": "application/json",
                     "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                wait = float(exc.headers.get("Retry-After", 2))
                print(f"      rate limited, waiting {wait:.0f}s")
                time.sleep(wait + 0.5)
                continue
            if exc.code >= 500 and attempt < attempts:
                print(f"      server error {exc.code}, retrying")
                time.sleep(2 * attempt)
                continue
            raise
        except Exception as exc:                       # noqa: BLE001
            if attempt < attempts:
                print(f"      {type(exc).__name__}: {exc}; retrying")
                time.sleep(2 * attempt)
                continue
            raise
    raise RuntimeError("VEP request failed after repeated attempts")


def ensembl_software() -> dict:
    req = urllib.request.Request(
        f"{REST}/info/software?content-type=application/json",
        headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def pick_consequence(entry: dict) -> dict:
    """
    Choose which transcript consequence to store.

    Preference: the canonical transcript, else the one whose impact is most
    severe. VEP returns every transcript a variant touches; storing one keeps
    the table readable, and the chosen transcript id is recorded so the choice
    is transparent.
    """
    tcs = entry.get("transcript_consequences") or []
    if not tcs:
        return {}
    order = {"HIGH": 0, "MODERATE": 1, "LOW": 2, "MODIFIER": 3}
    canonical = [t for t in tcs if t.get("canonical")]
    pool = canonical or tcs
    return min(pool, key=lambda t: (order.get(t.get("impact", "MODIFIER"), 4),
                                    t.get("transcript_id") or ""))


def select_subset(conn: sqlite3.Connection, clinvar_cap: int,
                  cds_sample: int, clinvar_only: bool) -> tuple[list, dict]:
    """Choose the variants to send to VEP, by an explicit reproducible rule."""
    cur = conn.cursor()
    chosen: list[int] = []
    rule: dict = {}

    has_clinvar = cur.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='clinvar'"
    ).fetchone()[0]

    n_clinvar = 0
    if has_clinvar:
        rows = cur.execute(
            "SELECT vid FROM clinvar ORDER BY vid LIMIT ?", (clinvar_cap,)
        ).fetchall()
        chosen.extend(r[0] for r in rows)
        n_clinvar = len(rows)
    rule["clinvar_matched_variants"] = n_clinvar
    rule["clinvar_cap"] = clinvar_cap

    n_cds = 0
    if not clinvar_only and cds_sample > 0:
        total_cds = cur.execute(
            "SELECT COUNT(*) FROM variant_gene WHERE region = ?", (REGION_CDS,)
        ).fetchone()[0]
        if total_cds:
            step = max(1, total_cds // cds_sample)
            rows = cur.execute(
                "SELECT vid FROM ("
                "  SELECT vid, ROW_NUMBER() OVER (ORDER BY vid) AS rn"
                "  FROM variant_gene WHERE region = ?"
                ") WHERE rn % ? = 0 LIMIT ?",
                (REGION_CDS, step, cds_sample),
            ).fetchall()
            existing = set(chosen)
            new = [r[0] for r in rows if r[0] not in existing]
            chosen.extend(new)
            n_cds = len(new)
            rule["coding_exon_variants_total"] = total_cds
            rule["coding_exon_sampling_step"] = step
    rule["coding_exon_variants_sampled"] = n_cds

    rule["selection_rule"] = (
        "All ClinVar-matched variants (capped), plus every Nth coding-exon "
        "variant ordered by variant id, where N makes the sample the requested "
        "size. Deterministic: the same subset is selected on every run."
    )
    return sorted(set(chosen)), rule


def run(limit: int | None, clinvar_cap: int, cds_sample: int,
        clinvar_only: bool) -> dict:
    if not os.path.exists(ANNOT_DB):
        raise SystemExit("ERROR: annotations.db not found. Run annotate_genes.py first.")

    conn = sqlite3.connect(ANNOT_DB)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=OFF")
    cur.execute("PRAGMA synchronous=OFF")

    print("[1/4] Selecting the subset to annotate ...")
    vids, rule = select_subset(conn, clinvar_cap, cds_sample, clinvar_only)
    if limit:
        vids = vids[:limit]
    print(f"      {human(len(vids))} variants selected "
          f"({human(rule.get('clinvar_matched_variants', 0))} ClinVar-matched, "
          f"{human(rule.get('coding_exon_variants_sampled', 0))} coding-exon sample)")

    if not vids:
        raise SystemExit("ERROR: no variants selected; run the earlier stages first.")

    print("[2/4] Fetching variant coordinates ...")
    cur.execute("ATTACH DATABASE ? AS vdb", (VARIANTS_DB,))
    cur.execute("DROP TABLE IF EXISTS _vep_sel")
    cur.execute("CREATE TEMP TABLE _vep_sel (vid INTEGER PRIMARY KEY)")
    cur.executemany("INSERT INTO _vep_sel VALUES (?)", [(v,) for v in vids])

    coords = cur.execute("""
        SELECT v.rowid, v.chrom, v.pos, v.ref, v.alt
        FROM vdb.variants v JOIN _vep_sel s ON s.vid = v.rowid
        ORDER BY v.rowid
    """).fetchall()
    print(f"      {human(len(coords))} coordinates resolved")

    print("[3/4] Querying the Ensembl VEP REST API ...")
    software = ensembl_software()
    print(f"      Ensembl REST release {software.get('release')}")

    cur.execute("DROP TABLE IF EXISTS vep")
    cur.execute("""
        CREATE TABLE vep (
            vid INTEGER PRIMARY KEY,
            most_severe_consequence TEXT,
            consequence_terms TEXT,
            impact TEXT,
            gene_id TEXT,
            gene_symbol TEXT,
            transcript_id TEXT,
            transcript_biotype TEXT,
            canonical INTEGER,
            exon TEXT,
            intron TEXT,
            amino_acids TEXT,
            codons TEXT,
            protein_position TEXT,
            sift_prediction TEXT,
            sift_score REAL,
            polyphen_prediction TEXT,
            polyphen_score REAL,
            n_transcripts INTEGER
        )""")
    conn.commit()

    by_key: dict[str, int] = {}
    payload_lines: list[str] = []
    for vid, chrom, pos, ref, alt in coords:
        # VEP region input uses VCF-style columns.
        line = f"{chrom} {pos} . {ref} {alt} . . ."
        payload_lines.append(line)
        by_key[f"{chrom}_{pos}_{ref}/{alt}"] = vid
        by_key[f"{chrom}:{pos}"] = by_key.get(f"{chrom}:{pos}", vid)

    stored = 0
    failed_chunks = 0
    consequence_counts: Counter[str] = Counter()
    impact_counts: Counter[str] = Counter()
    sift_counts: Counter[str] = Counter()
    polyphen_counts: Counter[str] = Counter()

    t0 = time.time()
    rows_out: list[tuple] = []

    for i in range(0, len(payload_lines), CHUNK):
        chunk_lines = payload_lines[i:i + CHUNK]
        chunk_coords = coords[i:i + CHUNK]
        try:
            result = post_json(ENDPOINT, {"variants": chunk_lines})
        except Exception as exc:                        # noqa: BLE001
            failed_chunks += 1
            print(f"      chunk {i // CHUNK + 1}: FAILED ({type(exc).__name__}: {exc})")
            continue

        # Map results back by the input string VEP echoes in 'input'.
        by_input = {}
        for entry in result:
            key = (entry.get("input") or "").strip()
            by_input[key] = entry

        for line, (vid, chrom, pos, ref, alt) in zip(chunk_lines, chunk_coords):
            entry = by_input.get(line.strip())
            if entry is None:
                continue
            tc = pick_consequence(entry)
            msc = entry.get("most_severe_consequence")
            terms = tc.get("consequence_terms") or []

            consequence_counts[msc or "unknown"] += 1
            if tc.get("impact"):
                impact_counts[tc["impact"]] += 1
            if tc.get("sift_prediction"):
                sift_counts[tc["sift_prediction"]] += 1
            if tc.get("polyphen_prediction"):
                polyphen_counts[tc["polyphen_prediction"]] += 1

            rows_out.append((
                vid, msc, ",".join(terms), tc.get("impact"),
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

        if len(rows_out) >= 1000:
            cur.executemany(
                "INSERT OR REPLACE INTO vep VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                rows_out)
            conn.commit()
            rows_out.clear()

        done = min(i + CHUNK, len(payload_lines))
        print(f"      {human(done)} / {human(len(payload_lines))} "
              f"({time.time() - t0:,.0f}s, {human(stored)} annotated)")

    if rows_out:
        cur.executemany(
            "INSERT OR REPLACE INTO vep VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows_out)
    conn.commit()

    print("[4/4] Writing summary ...")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_vep_csq ON vep(most_severe_consequence)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_vep_symbol ON vep(gene_symbol)")
    cur.executemany(
        "INSERT OR REPLACE INTO meta VALUES (?,?)",
        [
            ("vep_tool", "Ensembl VEP via REST API"),
            ("vep_endpoint", ENDPOINT),
            ("vep_ensembl_release", str(software.get("release"))),
            ("vep_variants_annotated", str(stored)),
            ("vep_annotated_at_utc",
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        ],
    )
    conn.commit()
    cur.execute("DETACH DATABASE vdb")
    conn.close()

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage": "vep_annotation",
        "source": {
            "tool": "Ensembl Variant Effect Predictor (VEP)",
            "access": "public Ensembl REST API",
            "endpoint": ENDPOINT,
            "ensembl_rest_release": software.get("release"),
            "assembly": "GRCh38",
            "evidence_type": (
                "computational annotation against Ensembl transcripts; "
                "SIFT and PolyPhen-2 values are computational PREDICTIONS"
            ),
        },
        "subset": {
            **rule,
            "variants_requested": len(payload_lines),
            "variants_annotated": stored,
            "failed_chunks": failed_chunks,
            "coverage_note": (
                "VEP results cover this subset only. A variant without a VEP "
                "record here was simply not submitted; that is not a statement "
                "about its effect."
            ),
        },
        "most_severe_consequence_distribution": dict(consequence_counts.most_common()),
        "impact_distribution": dict(impact_counts.most_common()),
        "sift_prediction_distribution": dict(sift_counts.most_common()),
        "polyphen_prediction_distribution": dict(polyphen_counts.most_common()),
        "limitations": [
            "VEP consequence terms describe the predicted effect on a transcript "
            "model. They are not measurements and not clinical findings.",
            "SIFT and PolyPhen-2 are computational predictors. A 'deleterious' or "
            "'probably damaging' score is a prediction, not evidence of disease.",
            "One transcript consequence is stored per variant (canonical where "
            "Ensembl marks one, otherwise the most severe). The number of "
            "transcripts VEP reported is stored alongside so this is visible.",
            "Only a documented subset was submitted; absence of a VEP record here "
            "means the variant was not submitted, nothing more.",
            "Results reflect the Ensembl release current at the time of the run, "
            "which is recorded in the provenance.",
        ],
    }

    path = os.path.join(PROCESSED_DIR, "annotation_vep_summary.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    print()
    print(f"  Submitted : {human(len(payload_lines))}")
    print(f"  Annotated : {human(stored)}")
    print(f"  Failed chunks: {failed_chunks}")
    print("  Top consequences:")
    for k, v in consequence_counts.most_common(10):
        print(f"      {k:<40} {human(v):>7}")
    print()
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Annotate a subset with Ensembl VEP.")
    ap.add_argument("--limit", type=int, default=None, help="cap total variants sent")
    ap.add_argument("--clinvar-cap", type=int, default=DEFAULT_CLINVAR_CAP)
    ap.add_argument("--cds-sample", type=int, default=DEFAULT_CDS_SAMPLE)
    ap.add_argument("--clinvar-only", action="store_true",
                    help="annotate only ClinVar-matched variants")
    args = ap.parse_args()
    run(args.limit, args.clinvar_cap, args.cds_sample, args.clinvar_only)


if __name__ == "__main__":
    sys.exit(main())
