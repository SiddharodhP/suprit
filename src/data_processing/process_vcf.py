"""
GenomePredict India - IndiGenomes VCF processing pipeline.

Streams the IndiGenomes variant VCF once, classifies every variant record,
accumulates statistics, and writes:

    dataset/processed/variants.db                (SQLite, queryable by the web app)
    dataset/processed/variant_statistics.json    (all computed statistics)
    dataset/processed/chromosome_statistics.csv  (per-contig breakdown)
    dataset/processed/variants_sample.csv        (human-readable sample of records)

Design notes
------------
* Constant memory: the file is read line by line and never loaded into RAM.
* Standard library only (gzip, sqlite3, csv, json) - nothing to install.
* The source VCF is read-only; the original archive is never modified.

IMPORTANT SCIENTIFIC NOTE
-------------------------
This VCF has 8 columns (CHROM POS ID REF ALT QUAL FILTER INFO) and no FORMAT or
sample columns. It is a COHORT-LEVEL CATALOGUE OF UNIQUE VARIANT SITES.
There are no per-individual genotypes and no sample identifiers in this file, so
no individual-level analysis is possible from it.

Usage:
    python -I src/data_processing/process_vcf.py [--input PATH] [--limit N]
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DEFAULT_INPUT = os.path.join(PROJECT_ROOT, "dataset", "raw", "IndiGenomes_Variants.vcf.gz")
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")

DB_PATH = os.path.join(PROCESSED_DIR, "variants.db")
STATS_PATH = os.path.join(PROCESSED_DIR, "variant_statistics.json")
CHROM_CSV_PATH = os.path.join(PROCESSED_DIR, "chromosome_statistics.csv")
SAMPLE_CSV_PATH = os.path.join(PROCESSED_DIR, "variants_sample.csv")

# How many rows to write into the readable sample CSV.
SAMPLE_EVERY = 400          # take 1 record in every N
SAMPLE_MAX_ROWS = 50_000    # hard cap on sample file size

BATCH_SIZE = 100_000        # SQLite insert batch

# Variant classes we assign ourselves from REF/ALT (stored as small integers).
VT_SNV = 1
VT_INSERTION = 2
VT_DELETION = 3
VT_MNV = 4
VT_COMPLEX = 5

VT_LABELS = {
    VT_SNV: "SNV",
    VT_INSERTION: "Insertion",
    VT_DELETION: "Deletion",
    VT_MNV: "MNV",
    VT_COMPLEX: "Complex",
}

# dbSNP VRT codes, taken verbatim from the VCF header of this file.
VRT_LABELS = {
    1: "SNV - single nucleotide variation",
    2: "DIV - deletion/insertion variation",
    3: "HETEROZYGOUS - variable, undefined at nucleotide level",
    4: "STR - short tandem repeat",
    5: "NAMED - insertion/deletion of named repetitive element",
    6: "NO VARIATION",
    7: "MIXED",
    8: "MNV - multiple nucleotide variation",
    9: "Exception",
}

PRIMARY_CHROMS = [str(i) for i in range(1, 23)] + ["X", "Y", "MT", "M"]
PRIMARY_SET = set(PRIMARY_CHROMS)

PURINES = {"A", "G"}
PYRIMIDINES = {"C", "T"}
BASES = {"A", "C", "G", "T"}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def contig_class(chrom: str) -> str:
    """Group a CHROM value into an assembly class."""
    if chrom in PRIMARY_SET:
        return "primary"
    if chrom.startswith("HLA-"):
        return "hla"
    if chrom.startswith("Un_"):
        return "unplaced"
    if chrom.endswith("_alt"):
        return "alt"
    if chrom.endswith("_random"):
        return "random"
    return "other"


def classify(ref: str, alt: str) -> int:
    """Classify one REF/ALT allele pair into a variant class."""
    lr, la = len(ref), len(alt)
    if lr == 1 and la == 1:
        if ref in BASES and alt in BASES:
            return VT_SNV
        return VT_COMPLEX
    if lr == la:
        return VT_MNV
    if la > lr:
        return VT_INSERTION if alt.startswith(ref[0]) else VT_COMPLEX
    return VT_DELETION if ref.startswith(alt[0]) else VT_COMPLEX


def substitution_kind(ref: str, alt: str) -> str | None:
    """Return 'transition' or 'transversion' for an SNV, else None."""
    if ref not in BASES or alt not in BASES or ref == alt:
        return None
    if (ref in PURINES and alt in PURINES) or (ref in PYRIMIDINES and alt in PYRIMIDINES):
        return "transition"
    return "transversion"


def indel_bin(length: int) -> str:
    """Bucket an indel length for the length-distribution chart."""
    if length == 1:
        return "1"
    if length == 2:
        return "2"
    if length == 3:
        return "3"
    if length <= 5:
        return "4-5"
    if length <= 10:
        return "6-10"
    if length <= 20:
        return "11-20"
    if length <= 50:
        return "21-50"
    return ">50"


def open_vcf(path: str):
    """Open a VCF whether or not it is gzip compressed."""
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "rt", encoding="utf-8", errors="replace")


def human(n: int) -> str:
    return f"{n:,}"


# --------------------------------------------------------------------------
# Main pipeline
# --------------------------------------------------------------------------

def run(input_path: str, limit: int | None = None) -> dict:
    if not os.path.isfile(input_path):
        raise SystemExit(f"ERROR: input VCF not found: {input_path}")

    os.makedirs(PROCESSED_DIR, exist_ok=True)

    file_size = os.path.getsize(input_path)
    print(f"[1/5] Input : {input_path}")
    print(f"      Size  : {human(file_size)} bytes")

    # ---- fresh database -------------------------------------------------
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=OFF")
    cur.execute("PRAGMA synchronous=OFF")
    cur.execute("PRAGMA cache_size=-200000")
    cur.execute("PRAGMA temp_store=MEMORY")
    cur.execute(
        """
        CREATE TABLE variants (
            chrom TEXT NOT NULL,
            pos   INTEGER NOT NULL,
            ref   TEXT NOT NULL,
            alt   TEXT NOT NULL,
            vt    INTEGER NOT NULL,
            vrt   INTEGER
        )
        """
    )

    # ---- accumulators ---------------------------------------------------
    meta_lines: list[str] = []
    column_header: list[str] = []

    total_records = 0
    multiallelic_records = 0
    malformed_records = 0
    total_alleles = 0

    vt_counts: Counter[int] = Counter()
    vrt_counts: Counter[int] = Counter()
    class_counts: Counter[str] = Counter()          # contig class -> allele count
    sub_counts: Counter[str] = Counter()            # "A>G" -> count
    titv_counts: Counter[str] = Counter()
    indel_len_counts: Counter[str] = Counter()
    ref_base_counts: Counter[str] = Counter()
    alt_base_counts: Counter[str] = Counter()

    # per-contig: [records, snv, ins, del, mnv, complex]
    per_chrom: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0, 0])

    sample_rows: list[tuple] = []
    batch: list[tuple] = []

    start = time.time()
    print("[2/5] Streaming and classifying records ...")

    with open_vcf(input_path) as fh:
        for line in fh:
            if line.startswith("#"):
                if line.startswith("##"):
                    meta_lines.append(line.rstrip("\n"))
                else:
                    column_header = line.lstrip("#").rstrip("\n").split("\t")
                continue

            parts = line.rstrip("\n").split("\t")
            if len(parts) < 8:
                malformed_records += 1
                continue

            chrom, pos_s, _vid, ref, alt_field, _qual, _filt, info = parts[:8]

            try:
                pos = int(pos_s)
            except ValueError:
                malformed_records += 1
                continue

            if not ref or not alt_field or alt_field == ".":
                malformed_records += 1
                continue

            # INFO holds a single key in this file: VRT
            vrt: int | None = None
            if info.startswith("VRT="):
                try:
                    vrt = int(info[4:].split(";", 1)[0])
                except ValueError:
                    vrt = None

            total_records += 1
            cls = contig_class(chrom)
            row = per_chrom[chrom]
            row[0] += 1

            alts = alt_field.split(",")
            if len(alts) > 1:
                multiallelic_records += 1

            if vrt is not None:
                vrt_counts[vrt] += 1

            ref_u = ref.upper()

            for alt in alts:
                alt_u = alt.upper()
                total_alleles += 1
                vt = classify(ref_u, alt_u)
                vt_counts[vt] += 1
                class_counts[cls] += 1
                row[vt] += 1  # vt codes 1..5 map onto row slots 1..5

                if vt == VT_SNV:
                    sub_counts[f"{ref_u}>{alt_u}"] += 1
                    ref_base_counts[ref_u] += 1
                    alt_base_counts[alt_u] += 1
                    kind = substitution_kind(ref_u, alt_u)
                    if kind:
                        titv_counts[kind] += 1
                elif vt in (VT_INSERTION, VT_DELETION):
                    indel_len_counts[indel_bin(abs(len(alt_u) - len(ref_u)))] += 1

                batch.append((chrom, pos, ref_u, alt_u, vt, vrt))

            if len(batch) >= BATCH_SIZE:
                cur.executemany(
                    "INSERT INTO variants (chrom,pos,ref,alt,vt,vrt) VALUES (?,?,?,?,?,?)",
                    batch,
                )
                batch.clear()
                if total_records % 2_000_000 < BATCH_SIZE:
                    el = time.time() - start
                    print(f"      {human(total_records)} records  ({el:,.0f}s)")

            if total_records % SAMPLE_EVERY == 0 and len(sample_rows) < SAMPLE_MAX_ROWS:
                v0 = classify(ref_u, alts[0].upper())
                sample_rows.append(
                    (chrom, pos, ref_u, alts[0].upper(), VT_LABELS[v0],
                     vrt if vrt is not None else "", VRT_LABELS.get(vrt, ""))
                )

            if limit and total_records >= limit:
                break

    if batch:
        cur.executemany(
            "INSERT INTO variants (chrom,pos,ref,alt,vt,vrt) VALUES (?,?,?,?,?,?)",
            batch,
        )
        batch.clear()
    conn.commit()

    parse_seconds = time.time() - start
    print(f"      Parsed {human(total_records)} records in {parse_seconds:,.0f}s")

    # ---- indexes --------------------------------------------------------
    print("[3/5] Building database indexes ...")
    idx_start = time.time()
    cur.execute("CREATE INDEX idx_chrom_pos ON variants (chrom, pos)")
    cur.execute("CREATE INDEX idx_vt ON variants (vt)")
    conn.commit()
    print(f"      Indexes built in {time.time() - idx_start:,.0f}s")

    # Store the per-contig summary inside the DB too, so the API can serve it
    # without re-reading CSV files.
    cur.execute("DROP TABLE IF EXISTS chrom_stats")
    cur.execute(
        """
        CREATE TABLE chrom_stats (
            chrom TEXT PRIMARY KEY,
            contig_class TEXT,
            records INTEGER,
            snv INTEGER,
            insertion INTEGER,
            deletion INTEGER,
            mnv INTEGER,
            complex INTEGER
        )
        """
    )
    cur.executemany(
        "INSERT INTO chrom_stats VALUES (?,?,?,?,?,?,?,?)",
        [
            (c, contig_class(c), v[0], v[1], v[2], v[3], v[4], v[5])
            for c, v in per_chrom.items()
        ],
    )
    conn.commit()
    db_size = os.path.getsize(DB_PATH)
    conn.close()

    # ---- chromosome CSV -------------------------------------------------
    print("[4/5] Writing processed outputs ...")

    def chrom_sort_key(c: str):
        cls = contig_class(c)
        order = {"primary": 0, "random": 1, "alt": 2, "unplaced": 3, "hla": 4, "other": 5}[cls]
        if cls == "primary":
            try:
                return (order, int(c), "")
            except ValueError:
                return (order, 100, c)
        return (order, 0, c)

    ordered = sorted(per_chrom.keys(), key=chrom_sort_key)

    with open(CHROM_CSV_PATH, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["chrom", "contig_class", "records", "snv", "insertion",
                    "deletion", "mnv", "complex", "total_alleles"])
        for c in ordered:
            v = per_chrom[c]
            w.writerow([c, contig_class(c), v[0], v[1], v[2], v[3], v[4], v[5],
                        v[1] + v[2] + v[3] + v[4] + v[5]])

    with open(SAMPLE_CSV_PATH, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["chrom", "pos", "ref", "alt", "variant_type", "vrt_code", "vrt_description"])
        w.writerows(sample_rows)

    # ---- statistics JSON ------------------------------------------------
    primary_records = sum(per_chrom[c][0] for c in per_chrom if contig_class(c) == "primary")

    ti = titv_counts.get("transition", 0)
    tv = titv_counts.get("transversion", 0)

    stats = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pipeline_version": "1.0",
        "source": {
            "file_name": os.path.basename(input_path),
            "file_size_bytes": file_size,
            "resource": "IndiGenomes (IndiGen programme, CSIR-IGIB)",
            "resource_url": "https://clingen.igib.res.in/indigen/",
            "download_url": "https://hgdownload.soe.ucsc.edu/gbdb/hg38/varFreqs/indigenomes/IndiGenomes_Variants.vcf.gz",
            "publication_doi": "10.1093/nar/gkaa923",
        },
        "vcf_header": {
            "meta_lines": meta_lines,
            "column_header": column_header,
            "n_columns": len(column_header),
            "fileformat": next((l.split("=", 1)[1] for l in meta_lines
                                if l.startswith("##fileformat=")), None),
            "file_date": next((l.split("=", 1)[1] for l in meta_lines
                               if l.startswith("##fileDate=")), None),
            "reference": next((l.split("=", 1)[1] for l in meta_lines
                               if l.startswith("##reference=")), None),
            "bioproject_id": next((l.split("=", 1)[1] for l in meta_lines
                                   if l.startswith("##bioproject_id=")), None),
            "biosample_id": next((l.split("=", 1)[1] for l in meta_lines
                                  if l.startswith("##biosample_id=")), None),
            "info_fields": [l.split("ID=", 1)[1].split(",", 1)[0]
                            for l in meta_lines if l.startswith("##INFO=")],
        },
        "data_model": {
            "has_format_column": "FORMAT" in column_header,
            "has_sample_columns": len(column_header) > 8,
            "sample_ids": [],
            "individual_level_genotypes_available": False,
            "allele_frequency_field_present": False,
            "record_level": "cohort-level unique variant sites",
            "note": (
                "This VCF contains 8 columns and no FORMAT or sample columns. "
                "Each row is a unique variant site observed in the IndiGen cohort, "
                "not a genotype belonging to an identified individual. No sample "
                "identifiers, genotypes or allele frequencies are present in this file."
            ),
        },
        "genome_assembly": {
            "reference_accession": next((l.split("=", 1)[1] for l in meta_lines
                                         if l.startswith("##reference=")), None),
            "assembly": "GRCh38 (hg38)",
            "evidence": (
                "##reference=GCF_000001405.39 is the RefSeq accession for GRCh38.p13; "
                "the file was obtained from the UCSC hg38 download area and variant IDs "
                "are written in chr<N>:<pos>:<ref>><alt> hg38 form."
            ),
        },
        "counts": {
            "total_records": total_records,
            "total_alt_alleles": total_alleles,
            "multiallelic_records": multiallelic_records,
            "malformed_or_skipped_records": malformed_records,
            "records_on_primary_chromosomes": primary_records,
            "distinct_contigs": len(per_chrom),
        },
        "variant_types": {
            VT_LABELS[k]: vt_counts.get(k, 0)
            for k in (VT_SNV, VT_INSERTION, VT_DELETION, VT_MNV, VT_COMPLEX)
        },
        "variant_type_definitions": {
            "SNV": "len(REF) == len(ALT) == 1, both single A/C/G/T bases",
            "Insertion": "len(ALT) > len(REF) and ALT begins with the REF anchor base",
            "Deletion": "len(REF) > len(ALT) and REF begins with the ALT anchor base",
            "MNV": "len(REF) == len(ALT) > 1 (multi-nucleotide substitution)",
            "Complex": "any other REF/ALT shape, including non-ACGT symbols",
        },
        "vrt_info_field": {
            "description": "dbSNP variation-type code carried in the INFO column of this VCF",
            "counts": {str(k): v for k, v in sorted(vrt_counts.items())},
            "labels": {str(k): v for k, v in VRT_LABELS.items()},
        },
        "snv_detail": {
            "substitutions": dict(sorted(sub_counts.items(), key=lambda kv: -kv[1])),
            "transitions": ti,
            "transversions": tv,
            "ti_tv_ratio": round(ti / tv, 4) if tv else None,
            "ref_base_counts": dict(sorted(ref_base_counts.items())),
            "alt_base_counts": dict(sorted(alt_base_counts.items())),
        },
        "indel_detail": {
            "length_distribution": {
                k: indel_len_counts.get(k, 0)
                for k in ["1", "2", "3", "4-5", "6-10", "11-20", "21-50", ">50"]
            },
        },
        "contig_classes": {
            "allele_counts": dict(sorted(class_counts.items(), key=lambda kv: -kv[1])),
            "definitions": {
                "primary": "Chromosomes 1-22, X, Y",
                "random": "Unlocalised scaffolds assigned to a chromosome (*_random)",
                "alt": "Alternate haplotype scaffolds (*_alt)",
                "unplaced": "Unplaced scaffolds (Un_*)",
                "hla": "HLA allele reference contigs",
            },
        },
        "outputs": {
            "database": os.path.relpath(DB_PATH, PROJECT_ROOT).replace("\\", "/"),
            "database_size_bytes": db_size,
            "chromosome_csv": os.path.relpath(CHROM_CSV_PATH, PROJECT_ROOT).replace("\\", "/"),
            "sample_csv": os.path.relpath(SAMPLE_CSV_PATH, PROJECT_ROOT).replace("\\", "/"),
            "sample_csv_rows": len(sample_rows),
            "sample_csv_note": (
                "A readable 1-in-%d extract of the records. The complete %s records "
                "live in variants.db, which the web application queries directly; "
                "writing all of them to CSV would produce an unusable multi-gigabyte file."
                % (SAMPLE_EVERY, human(total_alleles))
            ),
        },
        "timing_seconds": {
            "parse": round(parse_seconds, 1),
            "total": round(time.time() - start, 1),
        },
        "limitations": [
            "No individual-level genotypes: the file has no FORMAT or sample columns.",
            "No sample identifiers, so no participant can be linked to any record.",
            "No allele frequencies: the only INFO field in this file is VRT.",
            "No gene, functional, pathogenicity or disease annotation is present.",
            "Variant classification here is derived from REF/ALT string shapes and is "
            "not a substitute for a dedicated variant normalisation tool.",
            "Records on alt, random, unplaced and HLA contigs are reported separately "
            "because they are not part of the primary assembly.",
        ],
    }

    with open(STATS_PATH, "w", encoding="utf-8") as fh:
        json.dump(stats, fh, indent=2)

    # ---- report ---------------------------------------------------------
    print("[5/5] Done.")
    print()
    print(f"  Records           : {human(total_records)}")
    print(f"  ALT alleles       : {human(total_alleles)}")
    print(f"  Multiallelic rows : {human(multiallelic_records)}")
    print(f"  SNV               : {human(vt_counts.get(VT_SNV, 0))}")
    print(f"  Insertion         : {human(vt_counts.get(VT_INSERTION, 0))}")
    print(f"  Deletion          : {human(vt_counts.get(VT_DELETION, 0))}")
    print(f"  MNV               : {human(vt_counts.get(VT_MNV, 0))}")
    print(f"  Complex           : {human(vt_counts.get(VT_COMPLEX, 0))}")
    print(f"  Ti/Tv             : {stats['snv_detail']['ti_tv_ratio']}")
    print(f"  Distinct contigs  : {len(per_chrom)}")
    print(f"  Database          : {human(db_size)} bytes")
    print()
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="Process the IndiGenomes VCF.")
    ap.add_argument("--input", default=DEFAULT_INPUT, help="path to the VCF (.vcf or .vcf.gz)")
    ap.add_argument("--limit", type=int, default=None, help="stop after N records (for testing)")
    args = ap.parse_args()
    run(args.input, args.limit)


if __name__ == "__main__":
    sys.exit(main())
