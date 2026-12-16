"""
GenomePredict India - Phase 3, step 2: gene and genomic-region annotation.

Assigns every IndiGenomes variant on the primary assembly to the Ensembl gene(s)
whose span contains it, and classifies the genomic region it falls in.

What this produces, per variant
-------------------------------
    gene_id      Ensembl stable gene identifier (e.g. ENSG00000187634)
    gene_name    HGNC gene symbol where Ensembl records one (e.g. SAMD11)
    biotype      Ensembl gene biotype (protein_coding, lncRNA, ...)
    region       Coding exon / Exonic non-coding or UTR / Intronic / Intergenic
    n_genes      How many annotated genes overlap this position

What this does NOT produce
--------------------------
    No amino-acid change, no transcript-level consequence term, and no
    pathogenicity call. Those require codon-aware transcript analysis and are
    obtained separately for a subset through the Ensembl VEP REST API
    (see annotate_vep.py). Assigning a variant to a gene says where it sits,
    not what it does.

Method
------
Both the variant list and the gene intervals are sorted by position, so the two
are walked together in a single linear pass per chromosome rather than searching
for each variant independently.

Overlapping genes are handled by decomposing each chromosome's gene intervals
into disjoint segments; every segment knows exactly which genes cover it, so a
position maps to its gene set without approximation.

Coordinates: Ensembl GTF is 1-based inclusive; VCF POS is 1-based. For indels
the VCF anchor base position is used as the variant position, which is the
standard convention and is recorded as a limitation.

Usage:
    python -I src/annotation/annotate_genes.py
    python -I src/annotation/annotate_genes.py --chrom 22      (single chromosome)
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCES_DIR = os.path.join(PROJECT_ROOT, "dataset", "annotation_sources")
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")

VARIANTS_DB = os.path.join(PROCESSED_DIR, "variants.db")
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")
PROVENANCE_PATH = os.path.join(SOURCES_DIR, "sources_provenance.json")

PRIMARY_CHROMS = [str(i) for i in range(1, 23)] + ["X", "Y"]

# Region codes stored in the database.
REGION_INTERGENIC = 0
REGION_INTRONIC = 1
REGION_EXON_NONCODING = 2
REGION_CDS = 3

REGION_LABELS = {
    REGION_INTERGENIC: "Intergenic",
    REGION_INTRONIC: "Intronic",
    REGION_EXON_NONCODING: "Exonic (UTR or non-coding)",
    REGION_CDS: "Coding exon (CDS)",
}

REGION_DEFINITIONS = {
    "Coding exon (CDS)":
        "Position falls inside an annotated CDS interval of some transcript.",
    "Exonic (UTR or non-coding)":
        "Position falls inside an annotated exon but outside every CDS - "
        "a UTR of a coding gene, or an exon of a non-coding gene.",
    "Intronic":
        "Position falls within an annotated gene's span but outside all of its exons.",
    "Intergenic":
        "Position falls outside the span of every gene in the Ensembl annotation. "
        "This means no gene is annotated there, not that the position is unimportant.",
}

BATCH = 200_000


def human(n: int) -> str:
    return f"{n:,}"


# --------------------------------------------------------------------------
# GTF parsing
# --------------------------------------------------------------------------

def attr(attrs: str, key: str) -> str | None:
    """Pull one value out of a GTF attribute string without a regex."""
    token = key + ' "'
    i = attrs.find(token)
    if i < 0:
        return None
    i += len(token)
    j = attrs.find('"', i)
    return attrs[i:j] if j > i else None


def parse_gtf(path: str) -> tuple[list, dict, dict]:
    """
    Read the Ensembl GTF once.

    Returns
        genes        list of (chrom, start, end, gene_id, gene_name, biotype, strand)
        exons        {chrom: [(start, end), ...]}  (unmerged)
        cds          {chrom: [(start, end), ...]}  (unmerged)
    """
    genes: list = []
    exons: dict[str, list] = defaultdict(list)
    cds: dict[str, list] = defaultdict(list)

    wanted = {"gene", "exon", "CDS"}
    primary = set(PRIMARY_CHROMS)
    lines = 0
    start = time.time()

    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line[0] == "#":
                continue
            lines += 1
            if lines % 1_000_000 == 0:
                print(f"      {human(lines)} GTF lines ({time.time() - start:,.0f}s)")

            parts = line.split("\t", 9)
            if len(parts) < 9:
                continue
            chrom, _src, feat = parts[0], parts[1], parts[2]
            if feat not in wanted or chrom not in primary:
                continue

            s, e = int(parts[3]), int(parts[4])

            if feat == "exon":
                exons[chrom].append((s, e))
            elif feat == "CDS":
                cds[chrom].append((s, e))
            else:  # gene
                a = parts[8]
                genes.append((
                    chrom, s, e,
                    attr(a, "gene_id") or "",
                    attr(a, "gene_name") or "",
                    attr(a, "gene_biotype") or "",
                    parts[6],
                ))

    print(f"      Parsed {human(lines)} feature lines in {time.time() - start:,.0f}s")
    return genes, exons, cds


def merge_intervals(ivs: list) -> list:
    """Sort and merge overlapping/adjacent intervals into a disjoint list."""
    if not ivs:
        return []
    ivs = sorted(ivs)
    out = [list(ivs[0])]
    for s, e in ivs[1:]:
        if s <= out[-1][1] + 1:
            if e > out[-1][1]:
                out[-1][1] = e
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def segment_genes(gene_rows: list) -> tuple[list, list, list]:
    """
    Decompose possibly-overlapping gene intervals into disjoint segments.

    gene_rows: list of (start, end, gidx, is_coding, span)

    Returns three parallel lists sorted by position:
        seg_start[i]   first position of segment i
        seg_gidx[i]    representative gene index, or -1 where no gene covers it
        seg_count[i]   how many genes cover segment i
    """
    if not gene_rows:
        return [], [], []

    events: list[tuple[int, int, int]] = []
    for s, e, gidx, _coding, _span in gene_rows:
        events.append((s, 1, gidx))
        events.append((e + 1, -1, gidx))
    events.sort()

    meta = {g[2]: (g[3], g[4]) for g in gene_rows}  # gidx -> (is_coding, span)

    seg_start: list[int] = []
    seg_gidx: list[int] = []
    seg_count: list[int] = []

    active: set[int] = set()
    i = 0
    n = len(events)

    while i < n:
        pos = events[i][0]
        while i < n and events[i][0] == pos:
            _, delta, gidx = events[i]
            if delta == 1:
                active.add(gidx)
            else:
                active.discard(gidx)
            i += 1

        if active:
            # Prefer a protein-coding gene; among candidates take the most
            # specific (smallest span) so a variant inside a small gene nested
            # in a large one is reported against the small one.
            best = min(active, key=lambda g: (not meta[g][0], meta[g][1], g))
            seg_start.append(pos)
            seg_gidx.append(best)
            seg_count.append(len(active))
        else:
            seg_start.append(pos)
            seg_gidx.append(-1)
            seg_count.append(0)

    return seg_start, seg_gidx, seg_count


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def run(only_chrom: str | None = None) -> dict:
    if not os.path.exists(VARIANTS_DB):
        raise SystemExit(f"ERROR: {VARIANTS_DB} not found. Run the Phase 1 pipeline first.")

    gtfs = [f for f in os.listdir(SOURCES_DIR)] if os.path.isdir(SOURCES_DIR) else []
    gtfs = [f for f in gtfs if f.endswith(".gtf.gz")]
    if not gtfs:
        raise SystemExit(
            "ERROR: no Ensembl GTF in dataset/annotation_sources/.\n"
            "Run: python -I src/annotation/fetch_sources.py"
        )
    gtf_path = os.path.join(SOURCES_DIR, sorted(gtfs)[-1])

    provenance = {}
    if os.path.exists(PROVENANCE_PATH):
        with open(PROVENANCE_PATH, encoding="utf-8") as fh:
            provenance = json.load(fh)

    # The release is normally read from the provenance file, but fall back to
    # the release number in the GTF filename (Homo_sapiens.GRCh38.<release>.*)
    # so the recorded provenance is never left as "unknown".
    release = provenance.get("sources", {}).get("ensembl_gtf", {}).get("release")
    if not release:
        parts = os.path.basename(gtf_path).split(".")
        for p in parts:
            if p.isdigit():
                release = int(p)
                break

    print(f"[1/4] Reading Ensembl GTF: {os.path.basename(gtf_path)}")
    genes, exons_raw, cds_raw = parse_gtf(gtf_path)
    print(f"      Genes: {human(len(genes))}")

    print("[2/4] Building interval structures ...")
    t0 = time.time()

    exon_merged = {c: merge_intervals(v) for c, v in exons_raw.items()}
    cds_merged = {c: merge_intervals(v) for c, v in cds_raw.items()}
    del exons_raw, cds_raw

    by_chrom: dict[str, list] = defaultdict(list)
    for gidx, (chrom, s, e, gid, gname, biotype, strand) in enumerate(genes):
        by_chrom[chrom].append((s, e, gidx, biotype == "protein_coding", e - s))

    segments = {c: segment_genes(rows) for c, rows in by_chrom.items()}
    print(f"      Built in {time.time() - t0:,.0f}s "
          f"({human(sum(len(v[0]) for v in segments.values()))} gene segments, "
          f"{human(sum(len(v) for v in exon_merged.values()))} merged exons, "
          f"{human(sum(len(v) for v in cds_merged.values()))} merged CDS)")

    # ---- output database -----------------------------------------------
    if os.path.exists(ANNOT_DB):
        os.remove(ANNOT_DB)
    out = sqlite3.connect(ANNOT_DB)
    oc = out.cursor()
    oc.execute("PRAGMA journal_mode=OFF")
    oc.execute("PRAGMA synchronous=OFF")
    oc.execute("PRAGMA cache_size=-200000")
    oc.execute("PRAGMA temp_store=MEMORY")

    oc.execute("""
        CREATE TABLE genes (
            gidx INTEGER PRIMARY KEY,
            gene_id TEXT, gene_name TEXT, biotype TEXT,
            chrom TEXT, start INTEGER, end INTEGER, strand TEXT
        )""")
    oc.executemany(
        "INSERT INTO genes VALUES (?,?,?,?,?,?,?,?)",
        [(i, g[3], g[4], g[5], g[0], g[1], g[2], g[6]) for i, g in enumerate(genes)],
    )

    oc.execute("""
        CREATE TABLE variant_gene (
            vid INTEGER PRIMARY KEY,
            gidx INTEGER,
            region INTEGER NOT NULL,
            n_genes INTEGER NOT NULL
        )""")
    out.commit()

    # ---- walk variants ---------------------------------------------------
    print("[3/4] Annotating variants ...")
    src = sqlite3.connect(f"file:{VARIANTS_DB}?mode=ro", uri=True)

    chrom_list = [only_chrom] if only_chrom else PRIMARY_CHROMS
    region_counts = defaultdict(int)
    gene_hit_counts = defaultdict(int)
    total = 0
    multi_gene = 0
    t0 = time.time()

    for chrom in chrom_list:
        segs_start, segs_gidx, segs_count = segments.get(chrom, ([], [], []))
        exs = exon_merged.get(chrom, [])
        cdss = cds_merged.get(chrom, [])

        si = -1               # index of current gene segment
        ei = 0                # pointer into merged exons
        ci = 0                # pointer into merged CDS
        n_seg, n_ex, n_cds = len(segs_start), len(exs), len(cdss)

        rows = src.execute(
            "SELECT rowid, pos FROM variants WHERE chrom = ? ORDER BY pos", (chrom,)
        )

        batch: list[tuple] = []
        count_here = 0

        for vid, pos in rows:
            # advance the gene-segment pointer
            while si + 1 < n_seg and segs_start[si + 1] <= pos:
                si += 1
            if si >= 0:
                gidx = segs_gidx[si]
                ngenes = segs_count[si]
            else:
                gidx, ngenes = -1, 0

            # advance merged-exon pointer
            while ei < n_ex and exs[ei][1] < pos:
                ei += 1
            in_exon = ei < n_ex and exs[ei][0] <= pos <= exs[ei][1]

            # advance merged-CDS pointer
            while ci < n_cds and cdss[ci][1] < pos:
                ci += 1
            in_cds = ci < n_cds and cdss[ci][0] <= pos <= cdss[ci][1]

            if in_cds:
                region = REGION_CDS
            elif in_exon:
                region = REGION_EXON_NONCODING
            elif gidx >= 0:
                region = REGION_INTRONIC
            else:
                region = REGION_INTERGENIC

            region_counts[region] += 1
            if gidx >= 0:
                gene_hit_counts[gidx] += 1
            if ngenes > 1:
                multi_gene += 1

            batch.append((vid, gidx if gidx >= 0 else None, region, ngenes))
            if len(batch) >= BATCH:
                oc.executemany("INSERT INTO variant_gene VALUES (?,?,?,?)", batch)
                batch.clear()

            count_here += 1

        if batch:
            oc.executemany("INSERT INTO variant_gene VALUES (?,?,?,?)", batch)
            batch.clear()
        out.commit()
        total += count_here
        print(f"      chr{chrom:<3} {human(count_here):>12} variants   "
              f"({time.time() - t0:,.0f}s)")

    src.close()

    # ---- indexes and summary --------------------------------------------
    print("[4/4] Building indexes and writing summary ...")
    t0 = time.time()
    # Partial index: only genic rows need gene lookup, which keeps it smaller.
    oc.execute("CREATE INDEX idx_vg_gene ON variant_gene(gidx) WHERE gidx IS NOT NULL")
    oc.execute("CREATE INDEX idx_vg_region ON variant_gene(region)")
    oc.execute("CREATE INDEX idx_genes_name ON genes(gene_name)")
    out.commit()
    print(f"      Indexes built in {time.time() - t0:,.0f}s")

    genes_with_variants = len(gene_hit_counts)
    top_genes = sorted(gene_hit_counts.items(), key=lambda kv: -kv[1])[:25]

    oc.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    meta_rows = [
        ("annotation_tool", "GenomePredict India gene/region annotator (Phase 3)"),
        ("annotation_method", "Interval overlap against Ensembl GTF gene/exon/CDS features"),
        ("ensembl_release", str(release or "unknown")),
        ("gtf_file", os.path.basename(gtf_path)),
        ("assembly", "GRCh38"),
        ("annotated_at_utc", datetime.now(timezone.utc).isoformat(timespec="seconds")),
        ("variants_annotated", str(total)),
    ]
    oc.executemany("INSERT INTO meta VALUES (?,?)", meta_rows)
    out.commit()

    db_size = os.path.getsize(ANNOT_DB)

    gene_names = {i: (g[3], g[4], g[5]) for i, g in enumerate(genes)}
    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage": "gene_region_annotation",
        "source": {
            "tool": "Ensembl GTF interval overlap (implemented in this project)",
            "gtf_file": os.path.basename(gtf_path),
            "ensembl_release": release,
            "assembly": "GRCh38",
        },
        "scope": {
            "chromosomes_annotated": chrom_list,
            "note": (
                "Only the primary assembly (1-22, X, Y) is annotated. The source VCF "
                "also contains records on alt, random, unplaced and HLA contigs whose "
                "UCSC-style names have no counterpart in the Ensembl GTF, so no gene "
                "annotation is attempted for them."
            ),
        },
        "counts": {
            "variants_annotated": total,
            "genes_in_annotation": len(genes),
            "genes_with_at_least_one_variant": genes_with_variants,
            "variants_overlapping_more_than_one_gene": multi_gene,
        },
        "region_distribution": {
            REGION_LABELS[k]: region_counts.get(k, 0)
            for k in (REGION_CDS, REGION_EXON_NONCODING, REGION_INTRONIC, REGION_INTERGENIC)
        },
        "region_definitions": REGION_DEFINITIONS,
        "top_genes_by_variant_count": [
            {
                "gene_id": gene_names[g][0],
                "gene_name": gene_names[g][1] or None,
                "biotype": gene_names[g][2],
                "variants": n,
            }
            for g, n in top_genes
        ],
        "outputs": {
            "database": os.path.relpath(ANNOT_DB, PROJECT_ROOT).replace("\\", "/"),
            "database_size_bytes": db_size,
        },
        "limitations": [
            "Gene assignment is positional overlap only. It states where a variant "
            "sits, not that the variant affects that gene's function.",
            "No amino-acid change or transcript consequence term is produced at this "
            "stage; those come from the Ensembl VEP REST subset.",
            "Indel positions use the VCF anchor base, so a variant at an exon boundary "
            "may be classified by its anchor rather than by the altered bases.",
            "Region classes are derived from merged exon and CDS intervals across all "
            "transcripts, so a position coding in one transcript and intronic in "
            "another is reported as coding.",
            "Intergenic means no Ensembl gene is annotated at that position. It is not "
            "evidence that the position has no biological role.",
            "Records on non-primary contigs are not annotated at all.",
        ],
    }

    out.close()

    path = os.path.join(PROCESSED_DIR, "annotation_gene_summary.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    print()
    print(f"  Variants annotated : {human(total)}")
    for k in (REGION_CDS, REGION_EXON_NONCODING, REGION_INTRONIC, REGION_INTERGENIC):
        print(f"  {REGION_LABELS[k]:<28} {human(region_counts.get(k, 0)):>12}")
    print(f"  Genes with variants: {human(genes_with_variants)} of {human(len(genes))}")
    print(f"  Database           : {human(db_size)} bytes")
    print()
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Annotate variants with Ensembl genes/regions.")
    ap.add_argument("--chrom", default=None, help="annotate only this chromosome")
    args = ap.parse_args()
    run(args.chrom)


if __name__ == "__main__":
    sys.exit(main())
