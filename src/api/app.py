"""
GenomePredict India - backend API (Flask).

Serves the processed IndiGenomes outputs (SQLite + statistics JSON) to the
front end, and hosts the static site itself.

Every number returned here is read from dataset/processed/.
Nothing is hardcoded, simulated or estimated.

Run:
    python run.py
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import json
import os
import re
import sqlite3
import sys
from typing import Any, Optional

from flask import Flask, Response, jsonify, request, send_from_directory

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")
DB_PATH = os.path.join(PROCESSED_DIR, "variants.db")
STATS_PATH = os.path.join(PROCESSED_DIR, "variant_statistics.json")
FRONTEND_DIR = os.path.join(PROJECT_ROOT, "frontend")

# ---- Phase 3: annotation -------------------------------------------------
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")
SOURCES_DIR = os.path.join(PROJECT_ROOT, "dataset", "annotation_sources")
PROVENANCE_PATH = os.path.join(SOURCES_DIR, "sources_provenance.json")

# ---- Phase 4: prioritisation ---------------------------------------------
PRIORITY_DB = os.path.join(PROCESSED_DIR, "prioritization.db")
PRIORITY_SUMMARY_PATH = os.path.join(PROCESSED_DIR, "prioritization_summary.json")
PRIORITY_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "prioritization.json")

sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "prioritization"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "annotation"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

CATEGORY_LABELS_P = {
    3: "High research priority",
    2: "Moderate research priority",
    1: "Low research priority",
    0: "Insufficient evidence",
}
CATEGORY_BY_NAME = {
    "high": 3, "moderate": 2, "low": 1, "insufficient": 0,
    "high research priority": 3, "moderate research priority": 2,
    "low research priority": 1, "insufficient evidence": 0,
}
TIER_LABELS_P = {
    4: "ClinVar assertion + VEP consequence",
    3: "ClinVar assertion only",
    2: "VEP consequence only",
    1: "Positional annotation only (gene / region)",
    0: "No annotation (not on the primary assembly)",
}

# ---- Phase 5: machine learning -------------------------------------------
ML_RESULTS_PATH = os.path.join(PROCESSED_DIR, "ml_experiment_results.json")
ML_DIAGNOSTICS_PATH = os.path.join(PROJECT_ROOT, "results", "ml_feature_diagnostics.json")
VEP_COVERAGE_PATH = os.path.join(PROCESSED_DIR, "vep_coverage_report.json")
ML_MODEL_PATH = os.path.join(PROJECT_ROOT, "models", "variant_classifier_v1.joblib")

sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "ml"))

GENE_SUMMARY_PATH = os.path.join(PROCESSED_DIR, "annotation_gene_summary.json")
CLINVAR_SUMMARY_PATH = os.path.join(PROCESSED_DIR, "annotation_clinvar_summary.json")
VEP_SUMMARY_PATH = os.path.join(PROCESSED_DIR, "annotation_vep_summary.json")

REGION_LABELS = {
    0: "Intergenic",
    1: "Intronic",
    2: "Exonic (UTR or non-coding)",
    3: "Coding exon (CDS)",
}
REGION_BY_NAME = {v.lower(): k for k, v in REGION_LABELS.items()}
# Short aliases so URLs and the UI stay readable.
REGION_BY_NAME.update({
    "intergenic": 0, "intronic": 1, "exonic": 2, "utr": 2, "cds": 3, "coding": 3,
})

VT_LABELS = {1: "SNV", 2: "Insertion", 3: "Deletion", 4: "MNV", 5: "Complex"}
VT_BY_NAME = {v.lower(): k for k, v in VT_LABELS.items()}

MAX_PAGE_SIZE = 200
# Safety cap on counting. Measured worst case on this dataset is ~2.6 s for the
# slowest two-column filter, so in practice every count returned is exact; the
# cap only exists so a pathological query cannot hang the page.
COUNT_LIMIT = 20_000_000

PRIMARY_SET = {str(i) for i in range(1, 23)} | {"X", "Y", "MT", "M"}

app = Flask(__name__, static_folder=None)
# Always serve the current front-end files; stale caches during a live
# demonstration are far more trouble than the tiny cost of re-sending them.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

_stats_cache: Optional[dict[str, Any]] = None
_json_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_annot_meta_cache: Optional[dict[str, str]] = None
_priority_cfg_cache: Optional[tuple[float, dict[str, Any]]] = None
_live_vep_cache: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
LIVE_VEP_CACHE_MAX = 500


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


@app.errorhandler(ApiError)
def handle_api_error(err: ApiError):
    return jsonify({"detail": err.message}), err.status


@app.errorhandler(404)
def handle_404(_err):
    return jsonify({"detail": "Not found"}), 404


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def db(with_annotations: bool = False) -> sqlite3.Connection:
    if not os.path.exists(DB_PATH):
        raise ApiError(
            "variants.db not found. Run: python -I src/data_processing/process_vcf.py", 503
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    if with_annotations:
        if not os.path.exists(ANNOT_DB):
            conn.close()
            raise ApiError(
                "annotations.db not found. Run the Phase 3 annotation pipeline: "
                "python -I src/annotation/fetch_sources.py && "
                "python -I src/annotation/annotate_genes.py", 503
            )
        # Pass the path as a parameter: a Windows path contains spaces and
        # backslashes, and ATTACH only interprets file: URIs when the connection
        # itself was opened in URI mode, so a plain bound path is the safe form.
        conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    # The API never writes to either database; make that explicit.
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA cache_size = -65536")
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


def annotation_tables(conn: sqlite3.Connection) -> set[str]:
    """Which annotation tables exist, so the API degrades stage by stage."""
    return {
        r[0] for r in conn.execute(
            "SELECT name FROM ann.sqlite_master WHERE type='table'"
        )
    }


def load_json(path: str) -> Optional[dict[str, Any]]:
    if not os.path.exists(path):
        return None
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0.0
    cached = _json_cache.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    _json_cache[path] = (mtime, data)
    return data


def annotation_meta() -> dict[str, str]:
    """The key/value provenance rows the annotation pipeline wrote."""
    global _annot_meta_cache
    if _annot_meta_cache is not None:
        return _annot_meta_cache
    if not os.path.exists(ANNOT_DB):
        return {}
    conn = sqlite3.connect(f"file:{ANNOT_DB}?mode=ro", uri=True)
    try:
        has_meta = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()[0]
        if not has_meta:
            return {}
        _annot_meta_cache = {k: v for k, v in conn.execute("SELECT key, value FROM meta")}
        return _annot_meta_cache
    finally:
        conn.close()


def cached_priority_config(eng) -> dict[str, Any]:
    """Load prioritization.json with mtime caching."""
    global _priority_cfg_cache
    try:
        mtime = os.path.getmtime(PRIORITY_CONFIG_PATH) if os.path.exists(PRIORITY_CONFIG_PATH) else -1.0
    except OSError:
        mtime = -1.0
    if _priority_cfg_cache is not None and _priority_cfg_cache[0] == mtime:
        return _priority_cfg_cache[1]
    cfg = eng.load_config(PRIORITY_CONFIG_PATH)
    _priority_cfg_cache = (mtime, cfg)
    return cfg


def load_stats() -> dict[str, Any]:
    global _stats_cache
    if _stats_cache is None:
        if not os.path.exists(STATS_PATH):
            raise ApiError(
                "variant_statistics.json not found. Run the processing pipeline first.", 503
            )
        with open(STATS_PATH, "r", encoding="utf-8") as fh:
            _stats_cache = json.load(fh)
    return _stats_cache


def variant_id(chrom: str, pos: int, ref: str, alt: str) -> str:
    """Rebuild the ID the source VCF uses, e.g. chr1:10190:C>A."""
    prefix = "chr" if not chrom.startswith(("chr", "HLA-")) else ""
    return f"{prefix}{chrom}:{pos}:{ref}>{alt}"


def contig_class_of(chrom: str) -> str:
    """Same grouping the pipeline uses, so the detail view stays consistent."""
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


def norm_chrom(c: str) -> str:
    return c[3:] if c.lower().startswith("chr") else c


def arg_int(name: str) -> Optional[int]:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except ValueError:
        raise ApiError(f"'{name}' must be an integer.")


# --------------------------------------------------------------------------
# Status and metadata
# --------------------------------------------------------------------------

@app.get("/api/health")
def health():
    ok = os.path.exists(DB_PATH) and os.path.exists(STATS_PATH)
    out: dict[str, Any] = {
        "ready": ok,
        "database_present": os.path.exists(DB_PATH),
        "statistics_present": os.path.exists(STATS_PATH),
    }
    if os.path.exists(DB_PATH):
        out["database_size_bytes"] = os.path.getsize(DB_PATH)
    if not ok:
        out["action"] = "Run: python -I src/data_processing/process_vcf.py"
    return jsonify(out)


@app.get("/api/stats")
def stats():
    """The complete statistics document produced by the pipeline."""
    return jsonify(load_stats())


@app.get("/api/dataset")
def dataset():
    """Dataset overview: provenance, assembly, data model and limitations."""
    s = load_stats()
    return jsonify({
        "source": s["source"],
        "vcf_header": s["vcf_header"],
        "genome_assembly": s["genome_assembly"],
        "data_model": s["data_model"],
        "counts": s["counts"],
        "outputs": s["outputs"],
        "limitations": s["limitations"],
        "generated_at_utc": s["generated_at_utc"],
    })


@app.get("/api/summary")
def summary():
    """Headline numbers for the dashboard cards."""
    s = load_stats()
    c, vt = s["counts"], s["variant_types"]
    return jsonify({
        "total_records": c["total_records"],
        "total_alt_alleles": c["total_alt_alleles"],
        "multiallelic_records": c["multiallelic_records"],
        "records_on_primary_chromosomes": c["records_on_primary_chromosomes"],
        "distinct_contigs": c["distinct_contigs"],
        "snv": vt["SNV"],
        "insertion": vt["Insertion"],
        "deletion": vt["Deletion"],
        "mnv": vt["MNV"],
        "complex": vt["Complex"],
        "ti_tv_ratio": s["snv_detail"]["ti_tv_ratio"],
        "assembly": s["genome_assembly"]["assembly"],
        "file_name": s["source"]["file_name"],
        "individual_level_genotypes_available":
            s["data_model"]["individual_level_genotypes_available"],
    })


@app.get("/api/chromosomes")
def chromosomes():
    """Per-contig variant counts, broken down by variant class."""
    cls = request.args.get("contig_class", "primary")
    allowed = {"primary", "all", "random", "alt", "unplaced", "hla", "other"}
    if cls not in allowed:
        raise ApiError(f"contig_class must be one of: {', '.join(sorted(allowed))}")

    conn = db()
    try:
        if cls == "all":
            rows = conn.execute("SELECT * FROM chrom_stats").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM chrom_stats WHERE contig_class = ?", (cls,)
            ).fetchall()
    finally:
        conn.close()

    order = {str(i): i for i in range(1, 23)}
    order.update({"X": 23, "Y": 24, "MT": 25, "M": 25})

    items = [dict(r) for r in rows]
    items.sort(key=lambda r: (order.get(r["chrom"], 999), -r["records"], r["chrom"]))
    return jsonify({"contig_class": cls, "count": len(items), "items": items})


@app.get("/api/variant-types")
def variant_types():
    s = load_stats()
    return jsonify({
        "counts": s["variant_types"],
        "definitions": s["variant_type_definitions"],
        "vrt_info_field": s["vrt_info_field"],
        "snv_detail": s["snv_detail"],
        "indel_detail": s["indel_detail"],
        "contig_classes": s["contig_classes"],
    })


@app.get("/api/chromosome-list")
def chromosome_list():
    """Contig names available for the explorer's dropdown."""
    conn = db()
    try:
        rows = conn.execute(
            "SELECT chrom, contig_class, records FROM chrom_stats ORDER BY records DESC"
        ).fetchall()
    finally:
        conn.close()
    order = {str(i): i for i in range(1, 23)}
    order.update({"X": 23, "Y": 24})
    primary = sorted(
        [dict(r) for r in rows if r["contig_class"] == "primary"],
        key=lambda r: order.get(r["chrom"], 999),
    )
    others = [dict(r) for r in rows if r["contig_class"] != "primary"]
    return jsonify({"primary": primary, "other": others})


# --------------------------------------------------------------------------
# Variant explorer
# --------------------------------------------------------------------------

@app.get("/api/variants")
def variants():
    """Paginated, filterable view over the processed variant records."""
    chrom = request.args.get("chrom") or None
    vtype = request.args.get("vtype") or None
    ref = request.args.get("ref") or None
    alt = request.args.get("alt") or None
    pos_min = arg_int("pos_min")
    pos_max = arg_int("pos_max")

    sort = request.args.get("sort", "file")
    order = request.args.get("order", "asc")
    if sort not in ("pos", "chrom", "file"):
        raise ApiError("sort must be 'pos', 'chrom' or 'file'.")
    if order not in ("asc", "desc"):
        raise ApiError("order must be 'asc' or 'desc'.")

    # `or` would turn an explicit 0 into the default and skip validation below,
    # so absent and zero are distinguished here.
    page = arg_int("page")
    page = 1 if page is None else page
    page_size = arg_int("page_size")
    page_size = 25 if page_size is None else page_size
    if page < 1:
        raise ApiError("page must be 1 or greater.")
    if not (1 <= page_size <= MAX_PAGE_SIZE):
        raise ApiError(f"page_size must be between 1 and {MAX_PAGE_SIZE}.")

    where: list[str] = []
    params: list[Any] = []

    if chrom:
        where.append("chrom = ?")
        params.append(norm_chrom(chrom))
    if pos_min is not None:
        where.append("pos >= ?")
        params.append(pos_min)
    if pos_max is not None:
        where.append("pos <= ?")
        params.append(pos_max)
    if vtype:
        code = VT_BY_NAME.get(vtype.lower())
        if code is None:
            raise ApiError(f"Unknown variant type '{vtype}'. "
                           f"Use one of: {', '.join(VT_LABELS.values())}")
        # When chrom is already constrained, disable idx_vt via +vt so SQLite
        # keeps using idx_chrom_pos rather than scanning all 16M SNVs.
        where.append("+vt = ?" if chrom else "vt = ?")
        params.append(code)
    if ref:
        where.append("ref = ?")
        params.append(ref.upper())
    if alt:
        where.append("alt = ?")
        params.append(alt.upper())

    clause = (" WHERE " + " AND ".join(where)) if where else ""

    conn = db()
    try:
        if not where:
            total = load_stats()["counts"]["total_alt_alleles"]
            exact = True
        elif pos_min is None and pos_max is None and not ref and not alt:
            # Exact per-chromosome and per-variant-type totals already live in
            # chrom_stats and variant_statistics.json (<1 ms vs 5.5s index scan).
            if chrom and not vtype:
                cs_row = conn.execute(
                    "SELECT (snv + insertion + deletion + mnv + complex) AS n "
                    "FROM chrom_stats WHERE chrom = ?",
                    (norm_chrom(chrom),),
                ).fetchone()
                total = cs_row["n"] if cs_row else 0
                exact = True
            elif chrom and vtype:
                col = vtype.lower()
                cs_row = conn.execute(
                    f"SELECT {col} AS n FROM chrom_stats WHERE chrom = ?",
                    (norm_chrom(chrom),),
                ).fetchone()
                total = cs_row["n"] if cs_row else 0
                exact = True
            elif vtype and not chrom:
                total = load_stats()["variant_types"].get(VT_LABELS[VT_BY_NAME[vtype.lower()]], 0)
                exact = True
            else:
                row = conn.execute(
                    f"SELECT COUNT(*) AS n FROM "
                    f"(SELECT 1 FROM variants{clause} LIMIT {COUNT_LIMIT})",
                    params,
                ).fetchone()
                total = row["n"]
                exact = total < COUNT_LIMIT
        else:
            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM "
                f"(SELECT 1 FROM variants{clause} LIMIT {COUNT_LIMIT})",
                params,
            ).fetchone()
            total = row["n"]
            exact = total < COUNT_LIMIT

        # 'file' means "the order the records appear in the VCF".
        # Inside one chromosome that is position order, which the
        # (chrom, pos) index serves without a sort step; across the whole
        # table rowid order is the natural order and is equally cheap.
        # Sorting 18 million rows by an unindexed column would be slow,
        # so the cheap path is the default.
        if sort == "file":
            order_by = "pos" if chrom else "rowid"
        elif sort == "chrom":
            order_by = "chrom, pos"
        else:
            order_by = "pos"

        offset = (page - 1) * page_size
        rows = conn.execute(
            f"SELECT chrom,pos,ref,alt,vt,vrt FROM variants{clause} "
            f"ORDER BY {order_by} {order.upper()} "
            f"LIMIT ? OFFSET ?",
            (*params, page_size, offset),
        ).fetchall()
    finally:
        conn.close()

    items = [
        {
            "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
            "chrom": r["chrom"],
            "pos": r["pos"],
            "ref": r["ref"],
            "alt": r["alt"],
            "variant_type": VT_LABELS.get(r["vt"], "Unknown"),
            "vrt_code": r["vrt"],
            "ref_length": len(r["ref"]),
            "alt_length": len(r["alt"]),
            "length_change": len(r["alt"]) - len(r["ref"]),
        }
        for r in rows
    ]

    return jsonify({
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_is_exact": exact,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "returned": len(items),
        "filters": {"chrom": chrom, "pos_min": pos_min, "pos_max": pos_max,
                    "vtype": vtype, "ref": ref, "alt": alt},
        "items": items,
    })


@app.get("/api/variant")
def variant_detail():
    """Everything the source dataset holds about one variant, and nothing else."""
    chrom = request.args.get("chrom")
    ref = request.args.get("ref")
    alt = request.args.get("alt")
    pos = arg_int("pos")
    if not chrom or pos is None or not ref or not alt:
        raise ApiError("chrom, pos, ref and alt are all required.")

    c = norm_chrom(chrom)
    have_annotations = os.path.exists(ANNOT_DB)
    conn = db(with_annotations=have_annotations)
    annotation = None
    try:
        row = conn.execute(
            "SELECT rowid,chrom,pos,ref,alt,vt,vrt FROM variants "
            "WHERE chrom=? AND pos=? AND ref=? AND alt=? LIMIT 1",
            (c, pos, ref.upper(), alt.upper()),
        ).fetchone()
        if row is not None and have_annotations:
            annotation = annotation_for(conn, row["rowid"])
        neighbours = conn.execute(
            "SELECT chrom,pos,ref,alt,vt FROM variants "
            "WHERE chrom=? AND pos BETWEEN ? AND ? AND pos != ? ORDER BY pos LIMIT 10",
            (c, pos - 1000, pos + 1000, pos),
        ).fetchall()
    finally:
        conn.close()

    if row is None:
        raise ApiError("Variant not found in the processed dataset.", 404)

    vrt_labels = load_stats()["vrt_info_field"]["labels"]

    return jsonify({
        "present_in_dataset": {
            "id": variant_id(row["chrom"], row["pos"], row["ref"], row["alt"]),
            "chrom": row["chrom"],
            "pos": row["pos"],
            "ref": row["ref"],
            "alt": row["alt"],
            "qual": None,
            "filter": None,
            "info_VRT": row["vrt"],
            "info_VRT_description": vrt_labels.get(str(row["vrt"])),
        },
        "derived_in_this_pipeline": {
            "variant_type": VT_LABELS.get(row["vt"], "Unknown"),
            "ref_length": len(row["ref"]),
            "alt_length": len(row["alt"]),
            "length_change": len(row["alt"]) - len(row["ref"]),
            "substitution": f"{row['ref']}>{row['alt']}" if row["vt"] == 1 else None,
            "contig_class": contig_class_of(row["chrom"]),
        },
        # Phase 3 adds annotation from EXTERNAL databases. It is reported in its
        # own block so it is never confused with what the Indian cohort file holds.
        "annotation_from_external_databases": annotation,
        "not_available_in_this_dataset": [
            "Individual genotype (no FORMAT or sample columns in the source VCF)",
            "Sample or participant identifier",
            "Allele frequency or allele count",
            "Quality score and filter status (both '.' in the source file)",
        ] + ([] if have_annotations else [
            "Gene name or transcript consequence",
            "Pathogenicity or clinical significance classification",
            "Disease association",
        ]),
        "nearby_variants": [
            {
                "id": variant_id(n["chrom"], n["pos"], n["ref"], n["alt"]),
                "pos": n["pos"],
                "ref": n["ref"],
                "alt": n["alt"],
                "variant_type": VT_LABELS.get(n["vt"], "Unknown"),
                "distance": n["pos"] - pos,
            }
            for n in neighbours
        ],
    })


# --------------------------------------------------------------------------
# Phase 3: annotation
# --------------------------------------------------------------------------

@app.get("/api/annotation/status")
def annotation_status():
    """Which annotation stages have been run. Lets the UI degrade gracefully."""
    out: dict[str, Any] = {
        "database_present": os.path.exists(ANNOT_DB),
        "stages": {"genes": False, "clinvar": False, "vep": False},
    }
    if not out["database_present"]:
        out["action"] = (
            "Run: python -I src/annotation/fetch_sources.py "
            "then python -I src/annotation/annotate_genes.py"
        )
        return jsonify(out)

    out["database_size_bytes"] = os.path.getsize(ANNOT_DB)
    conn = db(with_annotations=True)
    try:
        tables = annotation_tables(conn)
    finally:
        conn.close()
    out["stages"] = {
        "genes": "variant_gene" in tables,
        "clinvar": "clinvar" in tables,
        "vep": "vep" in tables,
    }
    out["meta"] = annotation_meta()
    return jsonify(out)


@app.get("/api/annotation/summary")
def annotation_summary():
    """Everything the Annotation Overview page needs, from the stage summaries."""
    gene = load_json(GENE_SUMMARY_PATH)
    clinvar = load_json(CLINVAR_SUMMARY_PATH)
    vep = load_json(VEP_SUMMARY_PATH)
    provenance = load_json(PROVENANCE_PATH)

    if gene is None:
        raise ApiError(
            "No annotation summary found. Run: "
            "python -I src/annotation/annotate_genes.py", 503
        )

    stats = load_stats()
    total_records = stats["counts"]["total_records"]
    annotated = gene["counts"]["variants_annotated"]

    return jsonify({
        "totals": {
            "variants_in_catalogue": total_records,
            "variants_gene_annotated": annotated,
            "variants_not_gene_annotated": total_records - annotated,
            "not_annotated_reason": (
                "Records on alt, random, unplaced and HLA contigs. Their UCSC-style "
                "contig names have no counterpart in the Ensembl GTF, so no gene "
                "annotation is attempted for them."
            ),
            "variants_in_a_gene": annotated - gene["region_distribution"].get("Intergenic", 0),
            "variants_intergenic": gene["region_distribution"].get("Intergenic", 0),
            "clinvar_matched": (clinvar or {}).get("matching", {}).get(
                "indigenomes_variants_matched"),
            "vep_annotated": (vep or {}).get("subset", {}).get("variants_annotated"),
        },
        "gene_stage": gene,
        "clinvar_stage": clinvar,
        "vep_stage": vep,
        "provenance": provenance,
        "evidence_types": {
            "Gene and region assignment": {
                "kind": "positional annotation",
                "source": "Ensembl GTF interval overlap",
                "means": "Where the variant sits in the genome annotation.",
                "does_not_mean": "That the variant affects that gene's function.",
            },
            "ClinVar classification": {
                "kind": "database-reported assertion",
                "source": "NCBI ClinVar submissions",
                "means": "What submitters have asserted, at a stated review level.",
                "does_not_mean": "Proof that the variant causes disease. Absence from "
                                 "ClinVar does not mean a variant is harmless.",
            },
            "VEP consequence and amino-acid change": {
                "kind": "computational annotation",
                "source": "Ensembl VEP against transcript models",
                "means": "The predicted effect on a transcript.",
                "does_not_mean": "A measured biological effect.",
            },
            "SIFT and PolyPhen-2": {
                "kind": "computational prediction",
                "source": "Ensembl VEP",
                "means": "An algorithm's score for a missense substitution.",
                "does_not_mean": "Clinical evidence of any kind.",
            },
        },
    })


@app.get("/api/annotation/genes")
def annotation_genes():
    """Gene search for the annotation explorer."""
    q = (request.args.get("q") or "").strip()
    limit = arg_int("limit")
    limit = 50 if limit is None else limit
    limit = max(1, min(limit, 200))

    conn = db(with_annotations=True)
    try:
        if "variant_gene" not in annotation_tables(conn):
            raise ApiError("Gene annotation has not been run yet.", 503)

        if q:
            q_upper = q.upper()
            # Split ENSG vs symbol lookup so SQLite uses idx_genes_name instead
            # of scanning all 78,696 genes due to an OR predicate.
            if q_upper.startswith("ENSG"):
                rows = conn.execute("""
                    SELECT g.gidx, g.gene_id, g.gene_name, g.biotype,
                           g.chrom, g.start, g.end, g.strand,
                           (SELECT COUNT(*) FROM ann.variant_gene vg
                             WHERE vg.gidx = g.gidx) AS variants
                    FROM ann.genes g
                    WHERE g.gene_id LIKE ?
                    ORDER BY g.gene_id
                    LIMIT ?
                """, (q_upper + "%", limit)).fetchall()
            else:
                rows = conn.execute("""
                    SELECT g.gidx, g.gene_id, g.gene_name, g.biotype,
                           g.chrom, g.start, g.end, g.strand,
                           (SELECT COUNT(*) FROM ann.variant_gene vg
                             WHERE vg.gidx = g.gidx) AS variants
                    FROM ann.genes g
                    WHERE g.gene_name LIKE ?
                    ORDER BY (g.gene_name = ?) DESC, LENGTH(g.gene_name), g.gene_name
                    LIMIT ?
                """, (q_upper + "%", q_upper, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT g.gidx, g.gene_id, g.gene_name, g.biotype,
                       g.chrom, g.start, g.end, g.strand, NULL AS variants
                FROM ann.genes g
                WHERE g.biotype = 'protein_coding' AND g.gene_name <> ''
                ORDER BY g.gene_name LIMIT ?
            """, (limit,)).fetchall()
    finally:
        conn.close()

    return jsonify({"query": q, "count": len(rows), "items": [dict(r) for r in rows]})


@app.get("/api/annotation/variants")
def annotation_variants():
    """Paginated annotated-variant view: the Variant Annotation Explorer."""
    chrom = request.args.get("chrom") or None
    gene = (request.args.get("gene") or "").strip() or None
    region = request.args.get("region") or None
    clinsig = (request.args.get("clinsig") or "").strip() or None
    has_clinvar = request.args.get("has_clinvar") in ("1", "true", "yes")
    has_vep = request.args.get("has_vep") in ("1", "true", "yes")
    pos_min = arg_int("pos_min")
    pos_max = arg_int("pos_max")

    # `or` would turn an explicit 0 into the default and skip validation below,
    # so absent and zero are distinguished here.
    page = arg_int("page")
    page = 1 if page is None else page
    page_size = arg_int("page_size")
    page_size = 25 if page_size is None else page_size
    if page < 1:
        raise ApiError("page must be 1 or greater.")
    if not (1 <= page_size <= MAX_PAGE_SIZE):
        raise ApiError(f"page_size must be between 1 and {MAX_PAGE_SIZE}.")

    conn = db(with_annotations=True)
    try:
        tables = annotation_tables(conn)
        if "variant_gene" not in tables:
            raise ApiError("Gene annotation has not been run yet.", 503)
        have_clinvar = "clinvar" in tables
        have_vep = "vep" in tables

        where: list[str] = []
        params: list[Any] = []

        if chrom:
            where.append("v.chrom = ?")
            params.append(norm_chrom(chrom))
        if pos_min is not None:
            where.append("v.pos >= ?")
            params.append(pos_min)
        if pos_max is not None:
            where.append("v.pos <= ?")
            params.append(pos_max)
        if region:
            code = REGION_BY_NAME.get(region.lower())
            if code is None:
                raise ApiError(
                    f"Unknown region '{region}'. Use one of: "
                    f"{', '.join(REGION_LABELS.values())}"
                )
            where.append("vg.region = ?")
            params.append(code)
        if gene:
            # Filtering on the joined gene table makes SQLite scan all 17 M
            # annotation rows. Resolving the symbol to its index first lets the
            # partial index on variant_gene(gidx) do the work instead.
            grow = conn.execute(
                "SELECT gidx FROM ann.genes WHERE gene_name = ? OR gene_id = ? "
                "LIMIT 1", (gene.upper(), gene)).fetchone()
            if grow is None:
                where.append("1 = 0")          # no such gene: return no rows
            else:
                where.append("vg.gidx = ?")
                params.append(grow["gidx"])
        if has_clinvar:
            if not have_clinvar:
                raise ApiError("ClinVar annotation has not been run yet.", 503)
            where.append("cv.vid IS NOT NULL")
        if clinsig:
            if not have_clinvar:
                raise ApiError("ClinVar annotation has not been run yet.", 503)
            where.append("cv.clnsig LIKE ?")
            params.append("%" + clinsig.replace(" ", "_") + "%")
        if has_vep:
            if not have_vep:
                raise ApiError("VEP annotation has not been run yet.", 503)
            where.append("vp.vid IS NOT NULL")

        # Choose the smallest selective driving table so ClinVar/VEP filters
        # scan ~10k-17k rows instead of all 17.1M variant_gene rows.
        drive_from_clinvar = bool(has_clinvar or clinsig)
        drive_from_vep = bool(has_vep and not drive_from_clinvar)

        if drive_from_clinvar:
            from_sql = "FROM ann.clinvar cv"
            joins = [
                "JOIN main.variants v ON v.rowid = cv.vid",
                "LEFT JOIN ann.variant_gene vg ON vg.vid = cv.vid",
                "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            ]
            if have_vep:
                joins.append(("JOIN" if has_vep else "LEFT JOIN") + " ann.vep vp ON vp.vid = cv.vid")
        elif drive_from_vep:
            from_sql = "FROM ann.vep vp"
            joins = [
                "JOIN main.variants v ON v.rowid = vp.vid",
                "LEFT JOIN ann.variant_gene vg ON vg.vid = vp.vid",
                "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            ]
            if have_clinvar:
                joins.append("LEFT JOIN ann.clinvar cv ON cv.vid = vp.vid")
        else:
            from_sql = "FROM ann.variant_gene vg"
            joins = [
                "JOIN main.variants v ON v.rowid = vg.vid",
                "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            ]
            if have_clinvar:
                joins.append("LEFT JOIN ann.clinvar cv ON cv.vid = vg.vid")
            if have_vep:
                joins.append("LEFT JOIN ann.vep vp ON vp.vid = vg.vid")

        clause = (" WHERE " + " AND ".join(where)) if where else ""
        join_sql = "\n".join(joins)

        # Skip unneeded joins during COUNT(*) for speed.
        count_joins: list[str] = []
        if drive_from_clinvar:
            if chrom or pos_min is not None or pos_max is not None:
                count_joins.append("JOIN main.variants v ON v.rowid = cv.vid")
            if region is not None or gene:
                count_joins.append("LEFT JOIN ann.variant_gene vg ON vg.vid = cv.vid")
            if has_vep:
                count_joins.append("JOIN ann.vep vp ON vp.vid = cv.vid")
        elif drive_from_vep:
            if chrom or pos_min is not None or pos_max is not None:
                count_joins.append("JOIN main.variants v ON v.rowid = vp.vid")
            if region is not None or gene:
                count_joins.append("LEFT JOIN ann.variant_gene vg ON vg.vid = vp.vid")
        else:
            if chrom or pos_min is not None or pos_max is not None:
                count_joins.append("JOIN main.variants v ON v.rowid = vg.vid")

        count_sql = (f"SELECT COUNT(*) AS n FROM (SELECT 1 {from_sql} "
                     f"{' '.join(count_joins)}{clause} LIMIT {COUNT_LIMIT})")
        total = conn.execute(count_sql, params).fetchone()["n"]

        sel_cv = (", cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn"
                  if have_clinvar else
                  ", NULL AS clnsig, NULL AS clnrevstat, NULL AS review_stars,"
                  " NULL AS variation_id, NULL AS clndn")
        sel_vep = (", vp.most_severe_consequence, vp.impact, vp.amino_acids,"
                   " vp.transcript_id, vp.sift_prediction, vp.polyphen_prediction"
                   if have_vep else
                   ", NULL AS most_severe_consequence, NULL AS impact,"
                   " NULL AS amino_acids, NULL AS transcript_id,"
                   " NULL AS sift_prediction, NULL AS polyphen_prediction")

        vid_col = "cv.vid" if drive_from_clinvar else ("vp.vid" if drive_from_vep else "vg.vid")
        rows = conn.execute(f"""
            SELECT {vid_col} AS vid, vg.region, vg.n_genes,
                   v.chrom, v.pos, v.ref, v.alt, v.vt,
                   g.gene_id, g.gene_name, g.biotype
                   {sel_cv}{sel_vep}
            {from_sql}
            {join_sql}{clause}
            ORDER BY v.chrom, v.pos
            LIMIT ? OFFSET ?
        """, (*params, page_size, (page - 1) * page_size)).fetchall()
    finally:
        conn.close()

    items = []
    for r in rows:
        items.append({
            "vid": r["vid"],
            "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
            "chrom": r["chrom"], "pos": r["pos"],
            "ref": r["ref"], "alt": r["alt"],
            "variant_type": VT_LABELS.get(r["vt"], "Unknown"),
            "region": REGION_LABELS.get(r["region"], "Unknown"),
            "gene_id": r["gene_id"], "gene_name": r["gene_name"] or None,
            "biotype": r["biotype"], "n_genes": r["n_genes"],
            "clinvar": ({
                "clnsig": clean_clinvar(r["clnsig"]),
                "review_status": clean_clinvar(r["clnrevstat"]),
                "review_stars": r["review_stars"],
                "variation_id": r["variation_id"],
                "conditions": clean_clinvar(r["clndn"]),
            } if r["clnsig"] is not None else None),
            "vep": ({
                "most_severe_consequence": r["most_severe_consequence"],
                "impact": r["impact"],
                "amino_acids": r["amino_acids"],
                "transcript_id": r["transcript_id"],
                "sift_prediction": r["sift_prediction"],
                "polyphen_prediction": r["polyphen_prediction"],
            } if r["most_severe_consequence"] is not None else None),
        })

    return jsonify({
        "page": page, "page_size": page_size, "total": total,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "returned": len(items),
        "filters": {"chrom": chrom, "gene": gene, "region": region,
                    "clinsig": clinsig, "has_clinvar": has_clinvar,
                    "has_vep": has_vep, "pos_min": pos_min, "pos_max": pos_max},
        "items": items,
    })


def clean_clinvar(value):
    """ClinVar escapes spaces as underscores and commas as %2C."""
    if value is None:
        return None
    out = str(value).replace("%2C", ",").replace("_", " ").strip()
    return out or None


def annotation_for(conn: sqlite3.Connection, vid: int) -> dict[str, Any]:
    """Assemble the full annotation record for one variant id."""
    tables = annotation_tables(conn)
    out: dict[str, Any] = {"variant_id_internal": vid}

    gene_row = conn.execute("""
        SELECT vg.region, vg.n_genes, g.gene_id, g.gene_name, g.biotype,
               g.chrom, g.start, g.end, g.strand
        FROM ann.variant_gene vg
        LEFT JOIN ann.genes g ON g.gidx = vg.gidx
        WHERE vg.vid = ?
    """, (vid,)).fetchone() if "variant_gene" in tables else None

    if gene_row is None:
        out["gene"] = None
        out["region"] = None
        out["gene_annotation_available"] = False
        out["gene_annotation_note"] = (
            "This record is not on the primary assembly, so no Ensembl gene "
            "annotation was attempted for it."
        )
    else:
        out["gene_annotation_available"] = True
        out["region"] = REGION_LABELS.get(gene_row["region"])
        out["n_overlapping_genes"] = gene_row["n_genes"]
        out["gene"] = ({
            "gene_id": gene_row["gene_id"],
            "gene_name": gene_row["gene_name"] or None,
            "biotype": gene_row["biotype"],
            "chrom": gene_row["chrom"],
            "start": gene_row["start"],
            "end": gene_row["end"],
            "strand": gene_row["strand"],
        } if gene_row["gene_id"] else None)
        if out["gene"] is None:
            out["gene_note"] = (
                "No Ensembl gene spans this position. That means no gene is "
                "annotated here, not that the position is unimportant."
            )

    if "clinvar" in tables:
        cv = conn.execute("SELECT * FROM ann.clinvar WHERE vid = ?", (vid,)).fetchone()
        if cv is None:
            out["clinvar"] = None
            out["clinvar_note"] = (
                "No ClinVar record exists for this exact allele. Absence from "
                "ClinVar is NOT evidence that the variant is harmless."
            )
        else:
            out["clinvar"] = {
                "variation_id": cv["variation_id"],
                "url": (f"https://www.ncbi.nlm.nih.gov/clinvar/variation/"
                        f"{cv['variation_id']}/" if cv["variation_id"] else None),
                "allele_id": cv["allele_id"],
                "clinical_significance": clean_clinvar(cv["clnsig"]),
                "review_status": clean_clinvar(cv["clnrevstat"]),
                "review_stars": cv["review_stars"],
                "conditions": clean_clinvar(cv["clndn"]),
                "clinvar_variant_type": clean_clinvar(cv["clnvc"]),
                "molecular_consequence": clean_clinvar(cv["mc"]),
                "gene_info": cv["geneinfo"],
                "evidence_type": "database-reported assertion by submitters",
            }
    else:
        out["clinvar"] = None
        out["clinvar_note"] = "ClinVar annotation has not been run."

    if "vep" in tables:
        vp = conn.execute("SELECT * FROM ann.vep WHERE vid = ?", (vid,)).fetchone()
        if vp is None:
            out["vep"] = None
            out["vep_note"] = (
                "This variant was not in the VEP subset. That says nothing about "
                "its consequence; it was simply not submitted."
            )
        else:
            out["vep"] = {
                "most_severe_consequence": vp["most_severe_consequence"],
                "consequence_terms": (vp["consequence_terms"] or "").split(",")
                                     if vp["consequence_terms"] else [],
                "impact": vp["impact"],
                "gene_id": vp["gene_id"],
                "gene_symbol": vp["gene_symbol"],
                "transcript_id": vp["transcript_id"],
                "transcript_biotype": vp["transcript_biotype"],
                "canonical_transcript": bool(vp["canonical"]),
                "exon": vp["exon"], "intron": vp["intron"],
                "amino_acids": vp["amino_acids"],
                "codons": vp["codons"],
                "protein_position": vp["protein_position"],
                "transcripts_reported": vp["n_transcripts"],
                "predictions": {
                    "sift": {"prediction": vp["sift_prediction"],
                             "score": vp["sift_score"],
                             "evidence_type": "computational prediction"},
                    "polyphen": {"prediction": vp["polyphen_prediction"],
                                 "score": vp["polyphen_score"],
                                 "evidence_type": "computational prediction"},
                },
                "evidence_type": "computational annotation against transcript models",
            }
    else:
        out["vep"] = None
        out["vep_note"] = "VEP annotation has not been run."

    out["sources"] = annotation_meta()
    return out


@app.get("/api/annotation/variant")
def annotation_variant():
    """Full annotation for one variant, addressed the same way as /api/variant."""
    chrom = request.args.get("chrom")
    ref = request.args.get("ref")
    alt = request.args.get("alt")
    pos = arg_int("pos")
    vid = arg_int("vid")

    conn = db(with_annotations=True)
    try:
        if vid is None:
            if not chrom or pos is None or not ref or not alt:
                raise ApiError("Pass vid, or chrom, pos, ref and alt.")
            row = conn.execute(
                "SELECT rowid FROM variants WHERE chrom=? AND pos=? AND ref=? AND alt=?",
                (norm_chrom(chrom), pos, ref.upper(), alt.upper()),
            ).fetchone()
            if row is None:
                raise ApiError("Variant not found in the processed dataset.", 404)
            vid = row["rowid"]
        return jsonify(annotation_for(conn, vid))
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Phase 4: prioritisation
# --------------------------------------------------------------------------

def priority_engine():
    """
    Import the engine lazily.

    The API reuses the very same module the pipeline ran, so explanations shown
    on the site are generated by the same code that assigned the categories -
    they cannot drift apart.
    """
    try:
        import engine  # type: ignore
        return engine
    except ImportError as exc:                       # pragma: no cover
        raise ApiError(f"Prioritisation engine not importable: {exc}", 503)


def db_priority(extra_annotations: bool = True) -> sqlite3.Connection:
    if not os.path.exists(PRIORITY_DB):
        raise ApiError(
            "prioritization.db not found. Run: "
            "python -I src/prioritization/run_prioritization.py", 503
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("ATTACH DATABASE ? AS pri", (PRIORITY_DB,))
    if extra_annotations and os.path.exists(ANNOT_DB):
        conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA cache_size = -65536")
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


def rule_from_mask(mask: int) -> Optional[dict[str, Any]]:
    eng = priority_engine()
    rid = eng.BIT_RULE.get(mask)
    if rid is None:
        return None
    r = eng.RULES_BY_ID[rid]
    return {
        "id": rid,
        "summary": r.summary,
        "rationale": r.rationale,
        "limitation": r.limitation,
        "category": eng.CATEGORY_LABELS[r.category],
    }


def build_evidence(eng, row) -> Any:
    """Rebuild an Evidence object from a joined row."""
    return eng.Evidence(
        vid=row["vid"],
        region=row["region"],
        gene_biotype=row["biotype"],
        gene_name=row["gene_name"],
        n_genes=row["n_genes"] or 0,
        clinvar_present=row["variation_id"] is not None,
        clinvar_class=eng.classify_clinvar(row["clnsig"]),
        clinvar_raw=row["clnsig"],
        review_stars=row["review_stars"],
        vep_impact=row["impact"],
        vep_consequence=row["most_severe_consequence"],
        sift=row["sift_prediction"],
        polyphen=row["polyphen_prediction"],
    )


@app.get("/api/priority/status")
def priority_status():
    out: dict[str, Any] = {"database_present": os.path.exists(PRIORITY_DB)}
    if not out["database_present"]:
        out["action"] = "Run: python -I src/prioritization/run_prioritization.py"
        return jsonify(out)
    out["database_size_bytes"] = os.path.getsize(PRIORITY_DB)
    conn = sqlite3.connect(f"file:{PRIORITY_DB}?mode=ro", uri=True)
    try:
        out["meta"] = {k: v for k, v in conn.execute("SELECT key, value FROM meta")}
    finally:
        conn.close()
    return jsonify(out)


@app.get("/api/priority/summary")
def priority_summary():
    """Everything the Prioritisation Overview page needs."""
    summary = load_json(PRIORITY_SUMMARY_PATH)
    if summary is None:
        raise ApiError(
            "No prioritisation summary. Run: "
            "python -I src/prioritization/run_prioritization.py", 503
        )
    return jsonify(summary)


@app.get("/api/priority/rules")
def priority_rules():
    """The rule catalogue and the active configuration."""
    eng = priority_engine()
    return jsonify({
        "rules": eng.describe_rules(),
        "category_meanings": eng.CATEGORY_MEANINGS,
        "tier_labels": eng.TIER_LABELS,
        "config": load_json(PRIORITY_CONFIG_PATH),
        "note": (
            "Rules are evaluated in this order and the first match assigns the "
            "category. Every assignment records which rule fired."
        ),
    })


@app.get("/api/priority/variants")
def priority_variants():
    """The Prioritised Variant Explorer."""
    eng = priority_engine()

    chrom = request.args.get("chrom") or None
    gene = (request.args.get("gene") or "").strip() or None
    category = request.args.get("category") or None
    consequence = (request.args.get("consequence") or "").strip() or None
    region = request.args.get("region") or None
    pos_min = arg_int("pos_min")
    pos_max = arg_int("pos_max")
    sort = request.args.get("sort", "score")
    order = request.args.get("order", "desc")
    # `or` would turn an explicit 0 into the default and skip validation below,
    # so absent and zero are distinguished here.
    page = arg_int("page")
    page = 1 if page is None else page
    page_size = arg_int("page_size")
    page_size = 25 if page_size is None else page_size

    if sort not in ("score", "position", "category"):
        raise ApiError("sort must be 'score', 'position' or 'category'.")
    if order not in ("asc", "desc"):
        raise ApiError("order must be 'asc' or 'desc'.")
    if page < 1:
        raise ApiError("page must be 1 or greater.")
    if not (1 <= page_size <= MAX_PAGE_SIZE):
        raise ApiError(f"page_size must be between 1 and {MAX_PAGE_SIZE}.")

    where: list[str] = []
    params: list[Any] = []

    # Opened here because resolving a gene symbol to its index needs a query.
    conn = db_priority()

    if category:
        code = CATEGORY_BY_NAME.get(category.lower())
        if code is None:
            conn.close()
            raise ApiError("category must be high, moderate, low or insufficient.")
        where.append("p.category = ?")
        params.append(code)
    if chrom:
        where.append("v.chrom = ?")
        params.append(norm_chrom(chrom))
    if pos_min is not None:
        where.append("v.pos >= ?")
        params.append(pos_min)
    if pos_max is not None:
        where.append("v.pos <= ?")
        params.append(pos_max)
    if gene:
        grow = conn.execute(
            "SELECT gidx FROM ann.genes WHERE gene_name = ? OR gene_id = ? LIMIT 1",
            (gene.upper(), gene)).fetchone()
        if grow is None:
            where.append("1 = 0")
        else:
            where.append("vg.gidx = ?")
            params.append(grow["gidx"])
    if region:
        code = REGION_BY_NAME.get(region.lower())
        if code is None:
            conn.close()
            raise ApiError("Unknown region.")
        where.append("vg.region = ?")
        params.append(code)
    if consequence:
        where.append("vp.most_severe_consequence LIKE ?")
        params.append("%" + consequence.replace(" ", "_") + "%")

    clause = (" WHERE " + " AND ".join(where)) if where else ""
    order_sql = {
        # NULL scores sort last so scored variants lead the list.
        "score": f"p.score IS NULL, p.score {order.upper()}, p.vid",
        "position": f"v.chrom, v.pos {order.upper()}",
        "category": f"p.category {order.upper()}, p.score IS NULL, p.score DESC",
    }[sort]

    try:
        # Fast exact counts from prioritization_summary.json when only category
        # (or no filter) is set.
        psum = load_json(PRIORITY_SUMMARY_PATH)
        if psum and not (chrom or pos_min is not None or pos_max is not None
                         or gene or region or consequence):
            if not category:
                total = psum["counts"]["variants_evaluated"]
            else:
                total = psum["counts"]["by_category"].get(CATEGORY_LABELS_P[CATEGORY_BY_NAME[category.lower()]], 0)
        else:
            count_joins = []
            if chrom or pos_min is not None or pos_max is not None:
                count_joins.append("JOIN variants v ON v.rowid = p.vid")
            if gene or region:
                count_joins.append("LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid")
            if consequence:
                count_joins.append("JOIN ann.vep vp ON vp.vid = p.vid")
            total = conn.execute(f"""
                SELECT COUNT(*) AS n FROM (
                  SELECT 1 FROM pri.priority p
                  {' '.join(count_joins)}
                  {clause} LIMIT {COUNT_LIMIT})
            """, params).fetchone()["n"]

        drive_from_vep = bool(consequence)
        if drive_from_vep:
            from_sql = "FROM ann.vep vp JOIN pri.priority p ON p.vid = vp.vid"
            vp_join = ""
        else:
            from_sql = "FROM pri.priority p"
            vp_join = "LEFT JOIN ann.vep vp ON vp.vid = p.vid"

        offset = (page - 1) * page_size
        # Fast path for default unfiltered score=desc: use idx_pri_score on the
        # 18,890 scored variants first instead of temp-sorting 18M rows.
        if (not where and sort == "score" and order == "desc" and psum
                and offset + page_size <= psum["counts"]["variants_with_a_score"]):
            rows = conn.execute("""
                SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                       v.chrom, v.pos, v.ref, v.alt, v.vt,
                       vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                       cv.clnsig, cv.review_stars, cv.variation_id,
                       vp.impact, vp.most_severe_consequence,
                       vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                FROM pri.priority p
                JOIN variants v ON v.rowid = p.vid
                LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid
                LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                LEFT JOIN ann.clinvar cv ON cv.vid = p.vid
                LEFT JOIN ann.vep vp ON vp.vid = p.vid
                WHERE p.score IS NOT NULL
                ORDER BY p.score DESC, p.vid
                LIMIT ? OFFSET ?
            """, (page_size, offset)).fetchall()
        else:
            rows = conn.execute(f"""
                SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                       v.chrom, v.pos, v.ref, v.alt, v.vt,
                       vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                       cv.clnsig, cv.review_stars, cv.variation_id,
                       vp.impact, vp.most_severe_consequence,
                       vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                {from_sql}
                JOIN variants v ON v.rowid = p.vid
                LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid
                LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                LEFT JOIN ann.clinvar cv ON cv.vid = p.vid
                {vp_join}
                {clause}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
            """, (*params, page_size, offset)).fetchall()
    finally:
        conn.close()

    items = []
    for r in rows:
        e = build_evidence(eng, r)
        rule = rule_from_mask(r["rulemask"])
        sources = []
        if r["clnsig"]:
            sources.append("ClinVar")
        if r["impact"]:
            sources.append("Ensembl VEP")
        if r["region"] is not None:
            sources.append("Ensembl GTF")

        items.append({
            "vid": r["vid"],
            "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
            "chrom": r["chrom"], "pos": r["pos"], "ref": r["ref"], "alt": r["alt"],
            "variant_type": VT_LABELS.get(r["vt"], "Unknown"),
            "gene_name": r["gene_name"], "gene_id": r["gene_id"],
            "biotype": r["biotype"],
            "region": REGION_LABELS.get(r["region"]) if r["region"] is not None else None,
            "priority_category": CATEGORY_LABELS_P[r["category"]],
            "priority_category_code": r["category"],
            "priority_score": r["score"],
            "evidence_tier": TIER_LABELS_P[r["tier"]],
            "evidence_sources": sources,
            "rule_id": rule["id"] if rule else None,
            "explanation": eng.RULES_BY_ID[rule["id"]].explain(e) if rule else None,
            "clinvar_significance": clean_clinvar(r["clnsig"]),
            "clinvar_review_stars": r["review_stars"],
            "vep_consequence": r["most_severe_consequence"],
            "vep_impact": r["impact"],
            "sift": r["sift_prediction"],
            "polyphen": r["polyphen_prediction"],
            "amino_acids": r["amino_acids"],
        })

    return jsonify({
        "page": page, "page_size": page_size, "total": total,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "returned": len(items), "sort": sort, "order": order,
        "filters": {"chrom": chrom, "gene": gene, "category": category,
                    "consequence": consequence, "region": region,
                    "pos_min": pos_min, "pos_max": pos_max},
        "items": items,
    })


@app.get("/api/priority/variant")
def priority_variant():
    """Full evidence and reasoning behind one variant's priority."""
    eng = priority_engine()
    chrom = request.args.get("chrom")
    ref = request.args.get("ref")
    alt = request.args.get("alt")
    pos = arg_int("pos")
    vid = arg_int("vid")

    conn = db_priority()
    try:
        if vid is None:
            if not chrom or pos is None or not ref or not alt:
                raise ApiError("Pass vid, or chrom, pos, ref and alt.")
            row = conn.execute(
                "SELECT rowid FROM variants WHERE chrom=? AND pos=? AND ref=? AND alt=?",
                (norm_chrom(chrom), pos, ref.upper(), alt.upper())).fetchone()
            if row is None:
                raise ApiError("Variant not found.", 404)
            vid = row["rowid"]

        r = conn.execute("""
            SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                   v.chrom, v.pos, v.ref, v.alt, v.vt,
                   vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                   cv.clnsig, cv.review_stars, cv.variation_id, cv.clndn,
                   vp.impact, vp.most_severe_consequence, vp.transcript_id,
                   vp.sift_prediction, vp.sift_score,
                   vp.polyphen_prediction, vp.polyphen_score, vp.amino_acids
            FROM pri.priority p
            JOIN variants v ON v.rowid = p.vid
            LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid
            LEFT JOIN ann.genes g ON g.gidx = vg.gidx
            LEFT JOIN ann.clinvar cv ON cv.vid = p.vid
            LEFT JOIN ann.vep vp ON vp.vid = p.vid
            WHERE p.vid = ?
        """, (vid,)).fetchone()
    finally:
        conn.close()

    if r is None:
        raise ApiError("Variant has no prioritisation record.", 404)

    e = build_evidence(eng, r)
    cfg = cached_priority_config(eng)
    result = eng.evaluate(e, cfg)
    rule = rule_from_mask(r["rulemask"])
    components = eng.score_components(e, cfg)

    return jsonify({
        "variant": {
            "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
            "chrom": r["chrom"], "pos": r["pos"], "ref": r["ref"], "alt": r["alt"],
            "variant_type": VT_LABELS.get(r["vt"], "Unknown"),
        },
        "priority": {
            "category": CATEGORY_LABELS_P[r["category"]],
            "category_code": r["category"],
            "meaning": eng.CATEGORY_MEANINGS[CATEGORY_LABELS_P[r["category"]]],
            "score": r["score"],
            "score_components": [{"factor": f, "contribution": w}
                                 for f, w in (components or [])],
            "score_note": (
                "A relative ordering aid inside a category, computed from the "
                "configured weights. Not a probability, not a pathogenicity estimate."
                if r["score"] is not None else
                "No score: this variant carries no ClinVar or VEP evidence, so scoring "
                "it would invent a distinction the data does not support."
            ),
            "evidence_tier": TIER_LABELS_P[r["tier"]],
        },
        "rule": rule,
        "explanation": eng.RULES_BY_ID[rule["id"]].explain(e) if rule else None,
        "reproduced_live": {
            "category": CATEGORY_LABELS_P[result.category],
            "rule_id": result.rule_id,
            "score": result.score,
            "matches_stored": (result.category == r["category"]
                               and result.rulemask == r["rulemask"]
                               and result.score == r["score"]),
            "note": (
                "The stored result was re-derived from the same evidence just now. "
                "If this does not match, the database is stale and the engine should "
                "be re-run."
            ),
        },
        "evidence_used": {
            "gene": {"gene_name": r["gene_name"], "gene_id": r["gene_id"],
                     "biotype": r["biotype"],
                     "region": REGION_LABELS.get(r["region"])
                               if r["region"] is not None else None,
                     "overlapping_genes": r["n_genes"],
                     "source": "Ensembl GTF (positional annotation)"},
            "clinvar": ({"significance": clean_clinvar(r["clnsig"]),
                         "review_stars": r["review_stars"],
                         "conditions": clean_clinvar(r["clndn"]),
                         "variation_id": r["variation_id"],
                         "url": (f"https://www.ncbi.nlm.nih.gov/clinvar/variation/"
                                 f"{r['variation_id']}/") if r["variation_id"] else None,
                         "source": "NCBI ClinVar (database-reported assertion)"}
                        if r["clnsig"] else None),
            "vep": ({"consequence": r["most_severe_consequence"],
                     "impact": r["impact"],
                     "transcript_id": r["transcript_id"],
                     "amino_acids": r["amino_acids"],
                     "sift": {"prediction": r["sift_prediction"], "score": r["sift_score"]},
                     "polyphen": {"prediction": r["polyphen_prediction"],
                                  "score": r["polyphen_score"]},
                     "source": "Ensembl VEP (computational annotation and predictions)"}
                    if r["impact"] else None),
        },
        "missing_evidence": eng.missing_evidence(e),
        "caveat": (
            "Research prioritisation only. This is not a pathogenicity call, not a "
            "disease prediction and not a clinical classification. The source dataset "
            "holds no genotypes, so nothing here describes any individual."
        ),
    })


# --------------------------------------------------------------------------
# Phase 5: machine learning
# --------------------------------------------------------------------------

_ml_model_cache: dict[str, Any] = {}


@app.get("/api/ml/status")
def ml_status():
    """Which Phase 5 artefacts exist, so the page can degrade gracefully."""
    out = {
        "experiment_present": os.path.exists(ML_RESULTS_PATH),
        "diagnostics_present": os.path.exists(ML_DIAGNOSTICS_PATH),
        "model_present": os.path.exists(ML_MODEL_PATH),
        "vep_coverage_present": os.path.exists(VEP_COVERAGE_PATH),
    }
    if not out["experiment_present"]:
        out["action"] = "Run: python src/ml/experiment.py"
    if out["model_present"]:
        out["model_size_bytes"] = os.path.getsize(ML_MODEL_PATH)
    return jsonify(out)


@app.get("/api/ml/results")
def ml_results():
    """The full experiment record: dataset, splits, baselines, models, verdict."""
    r = load_json(ML_RESULTS_PATH)
    if r is None:
        raise ApiError("No ML experiment results. Run: python src/ml/experiment.py", 503)
    return jsonify(r)


@app.get("/api/ml/diagnostics")
def ml_diagnostics():
    """The pre-training leakage and bias analysis."""
    d = load_json(ML_DIAGNOSTICS_PATH)
    if d is None:
        raise ApiError("No diagnostics. Run: python src/ml/diagnose_features.py", 503)
    return jsonify(d)


@app.get("/api/ml/vep-coverage")
def ml_vep_coverage():
    c = load_json(VEP_COVERAGE_PATH)
    if c is None:
        raise ApiError("No VEP coverage report.", 503)
    return jsonify(c)


@app.get("/api/ml/validation")
def ml_validation():
    """
    Final-state annotation validation: assembly checks, record validity,
    coverage per chromosome, usable example counts and missing-data patterns.
    """
    v = load_json(os.path.join(PROCESSED_DIR, "annotation_validation_report.json"))
    if v is None:
        raise ApiError(
            "No validation report. Run: python src/ml/annotation_coverage_report.py", 503)
    return jsonify(v)


@app.get("/api/ml/inspect")
def ml_inspect():
    """
    Model inspector, not a diagnostic tool.

    Returns what the saved model outputs for a chosen combination of feature
    values, next to what the one-rule baseline says. Its purpose is to let
    anyone see for themselves that the model tracks VEP impact and essentially
    ignores the rest - the central finding of the experiment.
    """
    if not os.path.exists(ML_MODEL_PATH):
        raise ApiError("No trained model. Run: python src/ml/experiment.py", 503)

    try:
        import joblib
        import pandas as pd
    except ImportError as exc:                       # pragma: no cover
        raise ApiError(f"ML libraries unavailable: {exc}", 503)

    if "bundle" not in _ml_model_cache:
        _ml_model_cache["bundle"] = joblib.load(ML_MODEL_PATH)
    bundle = _ml_model_cache["bundle"]

    row = {
        "variant_type": request.args.get("variant_type", "SNV"),
        "region_label": request.args.get("region_label", "Coding exon"),
        "gene_biotype": request.args.get("gene_biotype", "protein_coding"),
        "indel_frame": request.args.get("indel_frame", "not_an_indel"),
        "vep_consequence": request.args.get("vep_consequence", "missense_variant"),
        "vep_impact": request.args.get("vep_impact", "MODERATE"),
        "abs_length_change": arg_int("abs_length_change") or 0,
        "n_genes": arg_int("n_genes") or 1,
    }
    df = pd.DataFrame([row])

    try:
        proba = float(bundle["pipeline"].predict_proba(df)[0, 1])
    except Exception as exc:                          # noqa: BLE001
        raise ApiError(f"Could not score these inputs: {exc}")

    results = load_json(ML_RESULTS_PATH) or {}
    verdict = results.get("verdict", {})

    return jsonify({
        "inputs": row,
        "model_probability_pathogenic_label": round(proba, 4),
        "one_rule_says": ("pathogenic" if row["vep_impact"] == "HIGH" else "benign"),
        "model_says_at_0.5": ("pathogenic" if proba >= 0.5 else "benign"),
        "agrees_with_one_rule": (proba >= 0.5) == (row["vep_impact"] == "HIGH"),
        "model": bundle.get("serialized_model", "logistic_regression"),
        "trained_at_utc": bundle.get("trained_at_utc"),
        "label_definition": bundle.get("label_definition"),
        "experiment_verdict": verdict.get("interpretation"),
        "what_this_is": (
            "The probability that ClinVar would LABEL this combination of features "
            "pathogenic, learned from ClinVar submissions."
        ),
        "what_this_is_not": [
            "Not a prediction that a variant causes disease.",
            "Not a pathogenicity assessment.",
            "Not a clinical or diagnostic result.",
            "Not applicable to any individual - the source dataset holds no genotypes.",
            "Not validated against anything beyond ClinVar's own submissions.",
        ],
        "caveat": (
            "Try changing only 'vep_impact' and then only the other fields. The output "
            "moves with impact and barely responds to anything else. That is the "
            "experiment's finding, made visible."
        ),
    })


# --------------------------------------------------------------------------
# Real-time variant investigation, evidence analysis & research reporting
# --------------------------------------------------------------------------

_RE_VAR_ALLELE = re.compile(
    r"^(?:chr)?([0-9]{1,2}|[XYM]|MT)[:\s_-]+(\d+)[:\s_/-]+([ACGTNacgtn]+)\s*[>:/\s]\s*([ACGTNacgtn]+)$"
)
_RE_LOCUS_RANGE = re.compile(
    r"^(?:chr)?([0-9]{1,2}|[XYM]|MT):(\d[\d,]*)-(\d[\d,]*)$", re.I
)
_RE_LOCUS_POS = re.compile(
    r"^(?:chr)?([0-9]{1,2}|[XYM]|MT):(\d[\d,]*)$", re.I
)

# Verified GRCh38 primary chromosome lengths (from Ensembl GRCh38 assembly info)
GRCH38_CHROM_LENGTHS: dict[str, int] = {
    "1": 248956422, "2": 242193529, "3": 198295559, "4": 190214555,
    "5": 181538259, "6": 170805979, "7": 159345973, "8": 145138636,
    "9": 138394717, "10": 133797422, "11": 135086622, "12": 133275309,
    "13": 114364328, "14": 107043718, "15": 101991189, "16": 90338345,
    "17": 83257441, "18": 80373285, "19": 58617616, "20": 64444167,
    "21": 46709983, "22": 50818468, "X": 156040895, "Y": 57227415,
    "MT": 16569,
}

POPULATION_DEFINITIONS: dict[str, tuple[str, str]] = {
    "gnomade": ("gnomAD Exomes (v4)", "Global exome-sequenced aggregation across all ancestries"),
    "gnomade_sas": ("gnomAD Exomes (v4)", "South Asian (SAS) exome ancestry subset"),
    "gnomade_nfe": ("gnomAD Exomes (v4)", "Non-Finnish European (NFE) exome ancestry subset"),
    "gnomade_afr": ("gnomAD Exomes (v4)", "African / African American (AFR) exome ancestry subset"),
    "gnomade_eas": ("gnomAD Exomes (v4)", "East Asian (EAS) exome ancestry subset"),
    "gnomade_amr": ("gnomAD Exomes (v4)", "Admixed American (AMR) exome ancestry subset"),
    "gnomadg": ("gnomAD Genomes (v4)", "Global whole-genome aggregation across all ancestries"),
    "gnomadg_sas": ("gnomAD Genomes (v4)", "South Asian (SAS) whole-genome ancestry subset"),
    "gnomadg_nfe": ("gnomAD Genomes (v4)", "Non-Finnish European (NFE) whole-genome ancestry subset"),
    "gnomadg_afr": ("gnomAD Genomes (v4)", "African / African American (AFR) whole-genome ancestry subset"),
    "gnomadg_eas": ("gnomAD Genomes (v4)", "East Asian (EAS) whole-genome ancestry subset"),
    "gnomadg_amr": ("gnomAD Genomes (v4)", "Admixed American (AMR) whole-genome ancestry subset"),
    "af": ("1000 Genomes Phase 3", "Global 1000 Genomes cohort (2,504 individuals)"),
    "sas": ("1000 Genomes Phase 3", "South Asian (SAS) super-population (BEB, GIH, ITU, PJL, STU)"),
    "eur": ("1000 Genomes Phase 3", "European (EUR) super-population"),
    "eas": ("1000 Genomes Phase 3", "East Asian (EAS) super-population"),
    "afr": ("1000 Genomes Phase 3", "African (AFR) super-population"),
    "amr": ("1000 Genomes Phase 3", "American (AMR) super-population"),
}

_live_investigate_cache: "OrderedDict[str, dict[str, Any]]" = OrderedDict()


def _classify_ref_alt(ref: str, alt: str) -> str:
    """Same classification logic as src/data_processing/process_vcf.py."""
    bases = {"A", "C", "G", "T"}
    lr, la = len(ref), len(alt)
    if lr == 1 and la == 1:
        return "SNV" if (ref in bases and alt in bases) else "Complex"
    if lr == la:
        return "MNV"
    if la > lr:
        return "Insertion" if alt.startswith(ref[0]) else "Complex"
    return "Deletion" if ref.startswith(alt[0]) else "Complex"


def _validate_variant_input(chrom_raw: Any, pos_raw: Any, ref_raw: Any,
                            alt_raw: Any, assembly_raw: Any) -> dict[str, Any]:
    """Steps 1-3: validate all input fields, coordinates, and nucleotide alleles."""
    from external.normalize import VariantValidationError, validate_variant_input

    try:
        return validate_variant_input(
            chrom_raw, pos_raw, ref_raw, alt_raw, assembly_raw, variants_db_path=DB_PATH
        )
    except VariantValidationError as exc:
        raise ApiError(str(exc), 400)


def _merge_external_frequencies(gn_res: dict[str, Any],
                                vep_res: dict[str, Any]) -> list[dict[str, Any]]:
    """Combine verified gnomAD v4 GraphQL frequencies with Ensembl 1000G / fallback entries."""
    out: list[dict[str, Any]] = []
    gn_ok = gn_res.get("status") == "ok" and bool(gn_res.get("frequencies"))
    if gn_ok:
        for item in gn_res.get("frequencies") or []:
            out.append({
                "code": item.get("code"),
                "source": item.get("database_source"),
                "database_source": item.get("database_source"),
                "population_definition": item.get("population_definition"),
                "ac": item.get("ac"),
                "an": item.get("an"),
                "frequency": float(item.get("frequency", 0.0)),
                "provider": "gnomAD v4 GraphQL",
            })

    fallback = vep_res.get("fallback_frequencies") or {}
    if isinstance(fallback, dict):
        for pop_key, (db_src, pop_def) in POPULATION_DEFINITIONS.items():
            if pop_key not in fallback or fallback[pop_key] is None:
                continue
            # Avoid duplicating gnomAD rows when gnomAD v4 GraphQL already responded
            if gn_ok and pop_key.startswith("gnomad"):
                continue
            out.append({
                "code": pop_key,
                "source": db_src,
                "database_source": db_src,
                "population_definition": pop_def,
                "ac": None,
                "an": None,
                "frequency": float(fallback[pop_key]),
                "provider": "Ensembl VEP colocated",
            })
    return out


@app.get("/api/external/status")
def external_status():
    """Return SQLite external API cache statistics and configured live database connectors."""
    from concurrent.futures import ThreadPoolExecutor
    import time
    import urllib.request
    from external.cache import cache_stats, utc_now_iso

    do_probe = str(request.args.get("probe", "0")).lower() in ("1", "true", "yes")
    stats = cache_stats()
    by_svc = stats.get("by_service") or {}

    resources = [
        {
            "id": "ensembl_vep",
            "name": "Ensembl VEP REST API",
            "endpoint": "https://rest.ensembl.org/vep/human/region",
            "purpose": "Gene, transcript, functional consequence, SIFT, PolyPhen-2, and rsIDs",
            "probe_url": "https://rest.ensembl.org/info/ping?content-type=application/json",
        },
        {
            "id": "ncbi_clinvar",
            "name": "NCBI ClinVar E-utilities",
            "endpoint": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/",
            "purpose": "Clinical variant assertions, review status, conditions, and canonical SPDI verification",
            "probe_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/einfo.fcgi?db=clinvar&retmode=json",
        },
        {
            "id": "gnomad_v4",
            "name": "gnomAD v4 GraphQL API",
            "endpoint": "https://gnomad.broadinstitute.org/api",
            "purpose": "Exome and genome global and ancestry-stratified allele frequencies (GRCh38)",
            "probe_url": "https://gnomad.broadinstitute.org/api",
            "probe_body": b'{"query":"{ __typename }"}',
        },
        {
            "id": "ncbi_pubmed",
            "name": "NCBI PubMed E-utilities",
            "endpoint": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/",
            "purpose": "Variant- and gene-relevant peer-reviewed scientific publications",
            "probe_url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/einfo.fcgi?db=pubmed&retmode=json",
            "delay": 0.4,
        },
    ]

    def _probe_one(res: dict[str, Any]) -> dict[str, Any]:
        if res.get("delay"):
            time.sleep(float(res["delay"]))
        t0 = time.perf_counter()
        try:
            body = res.get("probe_body")
            headers = {"User-Agent": "GenomePredictIndia/1.0"}
            if body:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(res["probe_url"], data=body, method="POST" if body else "GET", headers=headers)
            with urllib.request.urlopen(req, timeout=6) as resp:
                resp.read(256)
                code = getattr(resp, "status", 200)
            return {
                "reachable": True,
                "http_status": code,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "checked_at_utc": utc_now_iso(),
                "error": None,
            }
        except Exception as exc:                      # noqa: BLE001
            return {
                "reachable": False,
                "http_status": None,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                "checked_at_utc": utc_now_iso(),
                "error": f"{type(exc).__name__}: {exc}",
            }

    probe_results: dict[str, dict[str, Any]] = {}
    if do_probe:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {res["id"]: pool.submit(_probe_one, res) for res in resources}
            for rid, fut in futs.items():
                probe_results[rid] = fut.result(timeout=10)

    clean_resources = []
    for res in resources:
        rid = res["id"]
        c_info = by_svc.get(rid) or {}
        clean_resources.append({
            "id": rid,
            "name": res["name"],
            "endpoint": res["endpoint"],
            "purpose": res["purpose"],
            "cached_entries": c_info.get("total", 0),
            "cached_by_status": c_info.get("by_status") or {},
            "latest_cached_utc": c_info.get("latest_utc"),
            "live_probe": probe_results.get(rid),
        })

    return jsonify({
        "assembly": "GRCh38",
        "probe_performed": do_probe,
        "cache": stats,
        "resources": clean_resources,
    })


def _run_investigation_dict(payload: dict[str, Any], args: Any = None) -> dict[str, Any]:
    """
    Execute the 9-step Variant Investigation Pipeline and return the structured JSON dict.
    """
    from external.normalize import normalize_variant
    from external.orchestrator import gather_external_evidence

    args_map = args if args is not None else {}

    def param(name: str, default: Any = None) -> Any:
        val = payload.get(name)
        if val is None or val == "":
            val = args_map.get(name, default) if hasattr(args_map, "get") else default
        return val

    v = _validate_variant_input(
        param("chrom"), param("pos"), param("ref"), param("alt"), param("assembly", "GRCh38")
    )
    fetch_ext_raw = param("fetch_external", True)
    fetch_external = str(fetch_ext_raw).lower() not in ("0", "false", "no")
    force_refresh_raw = param("force_refresh", False)
    force_refresh = str(force_refresh_raw).lower() in ("1", "true", "yes")

    norm = normalize_variant(
        v["chrom"], v["pos"], v["ref"], v["alt"],
        assembly=v["assembly"],
        use_ref_left_align=fetch_external,
    )
    chrom, pos, ref, alt, assembly = norm.chrom, norm.pos, norm.ref, norm.alt, norm.assembly

    eng = priority_engine()
    cfg = cached_priority_config(eng)
    derived_vtype = norm.variant_type
    len_change = len(alt) - len(ref)
    substitution = f"{ref}>{alt}" if derived_vtype == "SNV" else None
    c_class = contig_class_of(chrom)
    vid_str = variant_id(chrom, pos, ref, alt)

    # ---- Steps 4 & 5: Check IndiGenomes SQLite & retrieve local annotations ----
    conn = db_priority(extra_annotations=True)
    tables = annotation_tables(conn) if os.path.exists(ANNOT_DB) else set()
    matched_via_normalization = False
    try:
        row = conn.execute(
            "SELECT rowid AS vid, chrom, pos, ref, alt, vt, vrt FROM variants "
            "WHERE chrom=? AND pos=? AND ref=? AND alt=? LIMIT 1",
            (v["chrom"], v["pos"], v["ref"], v["alt"]),
        ).fetchone()
        if row is None and norm.was_normalized:
            row = conn.execute(
                "SELECT rowid AS vid, chrom, pos, ref, alt, vt, vrt FROM variants "
                "WHERE chrom=? AND pos=? AND ref=? AND alt=? LIMIT 1",
                (chrom, pos, ref, alt),
            ).fetchone()
            matched_via_normalization = row is not None

        same_pos_rows = conn.execute(
            "SELECT chrom, pos, ref, alt, vt FROM variants WHERE chrom=? AND pos=? LIMIT 10",
            (chrom, pos),
        ).fetchall()

        neighbours = conn.execute(
            "SELECT chrom, pos, ref, alt, vt FROM variants "
            "WHERE chrom=? AND pos BETWEEN ? AND ? AND pos != ? ORDER BY pos LIMIT 10",
            (chrom, max(1, pos - 1000), pos + 1000, pos),
        ).fetchall()

        ann_row = None
        pri_row = None
        if row is not None:
            vid = row["vid"]
            pri_row = conn.execute(
                "SELECT vid, category, tier, score, rulemask FROM pri.priority WHERE vid=?",
                (vid,),
            ).fetchone()
            if "variant_gene" in tables:
                sel_cv = (", cv.variation_id, cv.allele_id, cv.clnsig, cv.clnrevstat, "
                          "cv.review_stars, cv.clndn, cv.clnvc, cv.mc, cv.geneinfo"
                          if "clinvar" in tables else
                          ", NULL AS variation_id, NULL AS allele_id, NULL AS clnsig, "
                          "NULL AS clnrevstat, NULL AS review_stars, NULL AS clndn, "
                          "NULL AS clnvc, NULL AS mc, NULL AS geneinfo")
                sel_vp = (", vp.most_severe_consequence, vp.consequence_terms, vp.impact, "
                          "vp.gene_id AS vep_gene_id, vp.gene_symbol, vp.transcript_id, "
                          "vp.transcript_biotype, vp.canonical, vp.exon, vp.intron, "
                          "vp.amino_acids, vp.codons, vp.protein_position, "
                          "vp.sift_prediction, vp.sift_score, vp.polyphen_prediction, "
                          "vp.polyphen_score, vp.n_transcripts"
                          if "vep" in tables else
                          ", NULL AS most_severe_consequence, NULL AS consequence_terms, "
                          "NULL AS impact, NULL AS vep_gene_id, NULL AS gene_symbol, "
                          "NULL AS transcript_id, NULL AS transcript_biotype, NULL AS canonical, "
                          "NULL AS exon, NULL AS intron, NULL AS amino_acids, NULL AS codons, "
                          "NULL AS protein_position, NULL AS sift_prediction, NULL AS sift_score, "
                          "NULL AS polyphen_prediction, NULL AS polyphen_score, NULL AS n_transcripts")
                ann_row = conn.execute(f"""
                    SELECT vg.region, vg.n_genes, g.gene_id, g.gene_name, g.biotype,
                           g.chrom AS gene_chrom, g.start AS gene_start, g.end AS gene_end, g.strand
                           {sel_cv}{sel_vp}
                    FROM ann.variant_gene vg
                    LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                    {"LEFT JOIN ann.clinvar cv ON cv.vid = vg.vid" if "clinvar" in tables else ""}
                    {"LEFT JOIN ann.vep vp ON vp.vid = vg.vid" if "vep" in tables else ""}
                    WHERE vg.vid = ?
                """, (vid,)).fetchone()
    finally:
        conn.close()

    in_indigenomes = row is not None
    same_pos_other = [
        {
            "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
            "chrom": r["chrom"], "pos": r["pos"], "ref": r["ref"], "alt": r["alt"],
            "variant_type": VT_LABELS.get(r["vt"], "Unknown"),
        }
        for r in same_pos_rows if not (r["ref"] == ref and r["alt"] == alt)
    ]

    have_local_gene = bool(ann_row and ann_row["region"] is not None)
    have_local_clinvar = bool(ann_row and (ann_row["clnsig"] is not None or ann_row["variation_id"] is not None))
    have_local_vep = bool(ann_row and ann_row["most_severe_consequence"] is not None)

    # ---- Step 6: External real-time annotation & evidence collection ----
    if fetch_external:
        ext_bundle = gather_external_evidence(
            norm,
            need_gene_overlap=(not have_local_gene),
            known_clinvar_id=str(ann_row["variation_id"]) if (have_local_clinvar and ann_row["variation_id"]) else None,
            known_gene_symbol=(ann_row["gene_name"] if ann_row else None),
            force_refresh=force_refresh,
        )
        vep_res = ext_bundle["ensembl_vep"]
        cv_res = ext_bundle["ncbi_clinvar"]
        gn_res = ext_bundle["gnomad_v4"]
        pm_res = ext_bundle["ncbi_pubmed"]
        ext_rsids = ext_bundle.get("rsids") or []
    else:
        skipped = {
            "status": "skipped", "cached": False, "source_version": None,
            "retrieved_at_utc": None, "error": None,
        }
        vep_res = {**skipped, "vep": None, "transcripts": [], "colocated": [], "overlap_genes": [], "fallback_frequencies": {}, "rsids": []}
        cv_res = {**skipped, "matched": False, "record": None, "same_coordinate_other_alleles": []}
        gn_res = {**skipped, "matched": False, "frequencies": [], "exome_summary": None, "genome_summary": None, "rsids": []}
        pm_res = {**skipped, "articles": [], "query_used": None, "note": "External API queries were disabled."}
        ext_rsids = []

    meta = annotation_meta()
    vrt_labels = load_stats()["vrt_info_field"]["labels"]

    # ---- Assemble Gene / Functional / Clinical / Population from verified sources ----
    ext_vep = vep_res.get("vep") or {}
    ext_genes = vep_res.get("overlap_genes") or []
    gene_symbol = (
        (ann_row["gene_name"] if ann_row else None)
        or ext_vep.get("gene_symbol")
        or (ext_genes[0]["gene_name"] if ext_genes else None)
    )
    gene_id = (
        (ann_row["gene_id"] if ann_row else None)
        or ext_vep.get("gene_id")
        or (ext_genes[0]["gene_id"] if ext_genes else None)
    )
    gene_biotype = (
        (ann_row["biotype"] if ann_row else None)
        or ext_vep.get("transcript_biotype")
        or (ext_genes[0]["biotype"] if ext_genes else None)
    )
    genomic_region = (
        REGION_LABELS.get(ann_row["region"]) if (ann_row and ann_row["region"] is not None)
        else ("Genic (external Ensembl overlap)" if (ext_genes or ext_vep.get("gene_id")) else None)
    )

    if have_local_gene:
        gene_source = "external_database"
        gene_source_label = f"Local Ensembl GTF release {meta.get('ensembl_release', '116')}"
    elif ext_vep.get("gene_id") or ext_genes:
        gene_source = "external_live_api"
        gene_source_label = vep_res.get("source_version") or "Live Ensembl REST API"
    else:
        gene_source = "unavailable"
        gene_source_label = "No overlapping Ensembl gene recorded"

    tx_source = "external_database" if have_local_vep else ("external_live_api" if ext_vep else "unavailable")
    vep_used = {
        "consequence": ann_row["most_severe_consequence"] if have_local_vep else ext_vep.get("most_severe_consequence"),
        "consequence_terms": (
            (ann_row["consequence_terms"] or "").split(",") if (have_local_vep and ann_row["consequence_terms"])
            else (ext_vep.get("consequence_terms") or [])
        ),
        "impact": ann_row["impact"] if have_local_vep else ext_vep.get("impact"),
        "transcript_id": ann_row["transcript_id"] if have_local_vep else ext_vep.get("transcript_id"),
        "transcript_biotype": ann_row["transcript_biotype"] if have_local_vep else ext_vep.get("transcript_biotype"),
        "canonical": bool(ann_row["canonical"]) if have_local_vep else bool(ext_vep.get("canonical_transcript")),
        "exon": ann_row["exon"] if have_local_vep else ext_vep.get("exon"),
        "intron": ann_row["intron"] if have_local_vep else ext_vep.get("intron"),
        "amino_acids": ann_row["amino_acids"] if have_local_vep else ext_vep.get("amino_acids"),
        "codons": ann_row["codons"] if have_local_vep else ext_vep.get("codons"),
        "protein_position": ann_row["protein_position"] if have_local_vep else ext_vep.get("protein_position"),
        "sift_prediction": ann_row["sift_prediction"] if have_local_vep else ext_vep.get("sift_prediction"),
        "sift_score": ann_row["sift_score"] if have_local_vep else ext_vep.get("sift_score"),
        "polyphen_prediction": ann_row["polyphen_prediction"] if have_local_vep else ext_vep.get("polyphen_prediction"),
        "polyphen_score": ann_row["polyphen_score"] if have_local_vep else ext_vep.get("polyphen_score"),
        "n_transcripts": ann_row["n_transcripts"] if have_local_vep else ext_vep.get("n_transcripts"),
    }

    # C. Clinical Evidence: Local ClinVar DB + live NCBI ClinVar E-utilities (SPDI verified)
    cv_live_rec = cv_res.get("record") if cv_res.get("status") == "ok" else None
    ext_coloc_clin = [c for c in (vep_res.get("colocated") or []) if c.get("clin_sig") or c.get("clinvar_synonyms")]
    for c_item in (vep_res.get("colocated") or []):
        cid_s = str(c_item.get("id", ""))
        if cid_s.startswith("rs") and cid_s not in ext_rsids:
            ext_rsids.append(cid_s)

    eff_cv_present = have_local_clinvar or bool(cv_live_rec)
    eff_clnsig = ann_row["clnsig"] if have_local_clinvar else (cv_live_rec["clinical_significance"] if cv_live_rec else None)
    eff_stars = ann_row["review_stars"] if have_local_clinvar else (cv_live_rec["review_stars"] if cv_live_rec else None)

    ev_obj = eng.Evidence(
        vid=row["vid"] if row else 0,
        region=ann_row["region"] if ann_row else None,
        gene_biotype=gene_biotype,
        gene_name=gene_symbol,
        n_genes=(ann_row["n_genes"] or 0) if ann_row else len(ext_genes),
        clinvar_present=eff_cv_present,
        clinvar_class=eng.classify_clinvar(eff_clnsig) if eff_cv_present else None,
        clinvar_raw=eff_clnsig,
        review_stars=eff_stars,
        vep_impact=vep_used["impact"],
        vep_consequence=vep_used["consequence"],
        sift=vep_used["sift_prediction"],
        polyphen=vep_used["polyphen_prediction"],
    )
    eval_res = eng.evaluate(ev_obj, cfg)
    eval_rule = eng.RULES_BY_ID[eval_res.rule_id]
    stored_rule = rule_from_mask(pri_row["rulemask"]) if pri_row else None

    ext_freqs = _merge_external_frequencies(gn_res, vep_res)

    clinvar_local_dict = ({
        "variation_id": ann_row["variation_id"],
        "allele_id": ann_row["allele_id"],
        "clinical_significance": clean_clinvar(ann_row["clnsig"]),
        "review_status": clean_clinvar(ann_row["clnrevstat"]),
        "review_stars": ann_row["review_stars"],
        "conditions": clean_clinvar(ann_row["clndn"]),
        "molecular_consequence": clean_clinvar(ann_row["mc"]),
        "source_link": f"https://www.ncbi.nlm.nih.gov/clinvar/variation/{ann_row['variation_id']}/",
        "source": "external_database",
        "source_label": f"Local NCBI ClinVar GRCh38 ({meta.get('clinvar_file_date', '2026-11-08')})",
    } if have_local_clinvar else None)

    # ---- Step 8 & 9: Missing Evidence Discovery & Research Recommendation Engine ----
    from recommendation_engine import evaluate_variant_completeness

    rec_bundle = evaluate_variant_completeness({
        "chrom": chrom,
        "pos": pos,
        "ref": ref,
        "alt": alt,
        "fetch_external": fetch_external,
        "in_indigenomes": in_indigenomes,
        "was_normalized": norm.was_normalized,
        "input_id": norm.input_id,
        "normalized_id": norm.normalized_id,
        "gene_symbol": gene_symbol,
        "gene_id": gene_id,
        "genomic_region": genomic_region,
        "have_local_gene": have_local_gene,
        "vep_status": vep_res.get("status"),
        "vep_error": vep_res.get("error"),
        "transcript_id": vep_used["transcript_id"],
        "n_transcripts": vep_used["n_transcripts"],
        "have_local_vep": have_local_vep,
        "vep_consequence": vep_used["consequence"],
        "vep_impact": vep_used["impact"],
        "sift_prediction": vep_used["sift_prediction"],
        "polyphen_prediction": vep_used["polyphen_prediction"],
        "have_local_clinvar": have_local_clinvar,
        "clinvar_local": clinvar_local_dict,
        "clinvar_live": cv_live_rec,
        "clinvar_live_status": cv_res.get("status"),
        "clinvar_live_error": cv_res.get("error"),
        "ext_coloc_clin": ext_coloc_clin,
        "same_coordinate_other_alleles": cv_res.get("same_coordinate_other_alleles") or [],
        "same_pos_other": same_pos_other,
        "external_frequencies": ext_freqs,
        "gnomad_status": gn_res.get("status"),
        "gnomad_error": gn_res.get("error"),
        "pubmed_status": pm_res.get("status"),
        "pubmed_articles": pm_res.get("articles") or [],
        "pubmed_query": pm_res.get("query_used") or "",
        "pubmed_error": pm_res.get("error"),
        "rsids": ext_rsids,
    })
    completeness_report = rec_bundle["evidence_completeness_report"]
    research_recommendations = rec_bundle["research_recommendations"]

    gaps: list[dict[str, Any]] = []
    if not in_indigenomes:
        gaps.append({
            "category": "Catalogue Match",
            "availability_state": "unavailable",
            "availability_label": "Unavailable",
            "item": "Not observed in IndiGenomes catalogue",
            "reason": "This exact normalized (CHROM, POS, REF, ALT) allele does not appear in IndiGenomes_Variants.vcf.gz.",
            "why_useful": "Catalogue presence indicates whether the variant was observed across sequenced Indian individuals.",
            "suggested_method": "Check IndiGen web portal or GenomeAsia 100K for additional Indian cohort coverage.",
            "source_link": None,
        })
    gaps.append({
        "category": "Cohort Genotype & Frequency",
        "availability_state": "unsupported",
        "availability_label": "Unsupported",
        "item": "Individual genotypes, sample IDs, and IndiGenomes cohort allele frequency",
        "reason": "The source IndiGenomes VCF carries 8 columns (VRT only) and no FORMAT, sample, or cohort AF fields.",
        "why_useful": "Cohort allele frequency and zygosity distinguish common polymorphism from ultra-rare carrier events in Indian samples.",
        "suggested_method": "Consult IndiGen web portal summary releases or ancestry-matched datasets (gnomAD v4 SAS, GenomeAsia 100K).",
        "source_link": f"https://gnomad.broadinstitute.org/variant/{chrom}-{pos}-{ref}-{alt}?dataset=gnomad_r4",
    })
    for m_dim in completeness_report["missing_evidence_categories"]:
        gaps.append({
            "category": m_dim["category"],
            "availability_state": m_dim["availability_state"],
            "availability_label": m_dim["availability_label"],
            "item": m_dim["what_is_missing"],
            "reason": m_dim["summary"],
            "why_useful": m_dim["why_useful"],
            "suggested_method": m_dim["suggested_method"],
            "target_database": m_dim["target_database"],
            "source_link": m_dim["source_link"],
        })

    suggestions = [r["title"] + (f" ({r['method_or_database']})" if r.get("method_or_database") else "") for r in research_recommendations]
    suggestions.append("Pin this variant to Research Reports to document findings with full database provenance.")

    cv_id = (ann_row["variation_id"] if have_local_clinvar else None) or (cv_live_rec["variation_id"] if cv_live_rec else None)
    ext_links = _external_links(chrom, pos, ref, alt, gene_id=gene_id, variation_id=cv_id)

    external_services_status = {
        "ensembl_vep": {
            "label": "Ensembl VEP REST",
            "status": vep_res.get("status"),
            "source_version": vep_res.get("source_version"),
            "ensembl_release": vep_res.get("ensembl_release"),
            "retrieved_at_utc": vep_res.get("retrieved_at_utc"),
            "cached": bool(vep_res.get("cached")),
            "error": vep_res.get("error"),
        },
        "ncbi_clinvar": {
            "label": "NCBI ClinVar E-utilities",
            "status": cv_res.get("status"),
            "source_version": cv_res.get("source_version"),
            "retrieved_at_utc": cv_res.get("retrieved_at_utc"),
            "cached": bool(cv_res.get("cached")),
            "matched": bool(cv_res.get("matched")),
            "error": cv_res.get("error"),
        },
        "gnomad_v4": {
            "label": "gnomAD v4 (GRCh38)",
            "status": gn_res.get("status"),
            "source_version": gn_res.get("source_version"),
            "retrieved_at_utc": gn_res.get("retrieved_at_utc"),
            "cached": bool(gn_res.get("cached")),
            "matched": bool(gn_res.get("matched")),
            "error": gn_res.get("error"),
        },
        "ncbi_pubmed": {
            "label": "NCBI PubMed E-utilities",
            "status": pm_res.get("status"),
            "source_version": pm_res.get("source_version"),
            "retrieved_at_utc": pm_res.get("retrieved_at_utc"),
            "cached": bool(pm_res.get("cached")),
            "query_used": pm_res.get("query_used"),
            "article_count": len(pm_res.get("articles") or []),
            "error": pm_res.get("error"),
        },
    }

    return {
        "validation": {
            "valid": True,
            "steps_completed": [
                "Input fields present",
                f"Assembly {assembly} and GRCh38 coordinate {chrom}:{pos:,} validated",
                f"Nucleotide alleles {ref}>{alt} validated ({derived_vtype})",
                (f"Normalized {norm.input_id} -> {norm.normalized_id}" if norm.was_normalized else "Allele already minimal/left-aligned"),
            ],
        },
        "normalization": {
            "input_id": norm.input_id,
            "normalized_id": norm.normalized_id,
            "was_normalized": norm.was_normalized,
            "left_aligned_with_ref": norm.left_aligned_with_ref,
            "matched_via_normalization": matched_via_normalization,
            "source": "pipeline_derived",
        },
        "external_services_status": external_services_status,
        "A_variant_identification": {
            "variant_id": {"value": vid_str, "source": "pipeline_derived"},
            "chromosome": {"value": chrom, "source": "original_dataset" if in_indigenomes else "user_input"},
            "position": {"value": pos, "source": "original_dataset" if in_indigenomes else "user_input"},
            "ref": {"value": ref, "source": "original_dataset" if in_indigenomes else "user_input"},
            "alt": {"value": alt, "source": "original_dataset" if in_indigenomes else "user_input"},
            "genome_assembly": {"value": "GRCh38 (hg38)", "source": "pipeline_derived"},
            "variant_type": {"value": derived_vtype, "length_change": len_change, "substitution": substitution, "source": "pipeline_derived"},
            "contig_class": {"value": c_class, "source": "pipeline_derived"},
            "indigenomes_match": {
                "matched": in_indigenomes,
                "matched_via_normalization": matched_via_normalization,
                "vid": row["vid"] if row else None,
                "info_VRT": row["vrt"] if row else None,
                "info_VRT_description": vrt_labels.get(str(row["vrt"])) if (row and row["vrt"] is not None) else None,
                "rsids_external": ext_rsids,
                "source": "original_dataset" if in_indigenomes else "unavailable",
                "note": (
                    "Exact normalized (CHROM, POS, REF, ALT) site observed in the IndiGenomes cohort catalogue."
                    if in_indigenomes else
                    "This exact normalized allele is not present in the IndiGenomes cohort catalogue."
                ),
            },
        },
        "B_gene_information": {
            "gene_symbol": {"value": gene_symbol, "source": gene_source},
            "gene_id": {"value": gene_id, "source": gene_source},
            "gene_biotype": {"value": gene_biotype, "source": gene_source},
            "genomic_region": {"value": genomic_region, "source": gene_source},
            "gene_span": (
                f"chr{ann_row['gene_chrom']}:{ann_row['gene_start']:,}-{ann_row['gene_end']:,} ({ann_row['strand']})"
                if (ann_row and ann_row["gene_start"]) else None
            ),
            "overlapping_genes": ann_row["n_genes"] if ann_row else len(ext_genes),
            "transcript": {
                "transcript_id": vep_used["transcript_id"],
                "transcript_biotype": vep_used["transcript_biotype"],
                "canonical": vep_used["canonical"],
                "exon": vep_used["exon"],
                "intron": vep_used["intron"],
                "n_transcripts": vep_used["n_transcripts"],
                "all_transcripts_preview": vep_res.get("transcripts") or [],
                "source": tx_source,
            },
            "functional_consequence": {
                "value": vep_used["consequence"],
                "terms": vep_used["consequence_terms"],
                "source": tx_source,
            },
            "source_label": gene_source_label,
        },
        "C_clinical_evidence": {
            "clinvar_local": clinvar_local_dict,
            "clinvar_live": cv_live_rec,
            "clinvar_live_status": cv_res.get("status"),
            "clinvar_live_version": cv_res.get("source_version"),
            "clinvar_live_retrieved_at": cv_res.get("retrieved_at_utc"),
            "clinvar_live_cached": bool(cv_res.get("cached")),
            "clinvar_live_error": cv_res.get("error"),
            "same_coordinate_other_alleles": cv_res.get("same_coordinate_other_alleles") or [],
            "clinvar_external_live": (ext_coloc_clin if (not have_local_clinvar and not cv_live_rec and ext_coloc_clin) else []),
            "source": "external_database" if have_local_clinvar else ("external_live_api" if (cv_live_rec or ext_coloc_clin) else "unavailable"),
            "note": (
                "ClinVar entries are database-reported submitter assertions at the stated review level, not clinical proof."
                if (have_local_clinvar or cv_live_rec or ext_coloc_clin) else
                (cv_res.get("note") or "No ClinVar record matched this exact allele. Absence from ClinVar is NOT evidence of benignity.")
            ),
        },
        "D_functional_evidence": {
            "vep_consequence": vep_used["consequence"],
            "consequence_terms": vep_used["consequence_terms"],
            "impact_category": vep_used["impact"],
            "amino_acids": vep_used["amino_acids"],
            "codons": vep_used["codons"],
            "protein_position": vep_used["protein_position"],
            "predictions": {
                "sift": {"prediction": vep_used["sift_prediction"], "score": vep_used["sift_score"]},
                "polyphen": {"prediction": vep_used["polyphen_prediction"], "score": vep_used["polyphen_score"]},
            },
            "source": tx_source,
            "source_label": (
                f"Local precomputed VEP subset (Ensembl {meta.get('vep_ensembl_release', '116')})"
                if have_local_vep else
                (vep_res.get("source_version") or "Live Ensembl VEP REST API" if ext_vep else "Unavailable")
            ),
            "note": (
                "VEP consequences and SIFT/PolyPhen-2 scores are computational predictions against transcript models, not experimental proof."
                if vep_used["consequence"] else
                (vep_res.get("error") or "No computational consequence available.")
            ),
        },
        "E_population_evidence": {
            "indigenomes_cohort": {
                "observed_in_indigenomes": in_indigenomes,
                "allele_frequency_available": False,
                "database_source": "IndiGenomes (CSIR-IGIB, GRCh38)",
                "population_definition": "Whole-genome sequencing cohort of Indian individuals (unique variant site catalogue; no AF/FORMAT/sample columns in source VCF).",
                "source": "original_dataset" if in_indigenomes else "unavailable",
            },
            "external_frequencies": ext_freqs,
            "gnomad_summary": {
                "status": gn_res.get("status"),
                "matched": bool(gn_res.get("matched")),
                "variant_id": gn_res.get("variant_id"),
                "exome": gn_res.get("exome_summary"),
                "genome": gn_res.get("genome_summary"),
                "source_version": gn_res.get("source_version"),
                "retrieved_at_utc": gn_res.get("retrieved_at_utc"),
                "cached": bool(gn_res.get("cached")),
                "error": gn_res.get("error"),
            },
            "external_status": (
                "available" if ext_freqs
                else ("error" if (gn_res.get("status") == "unavailable" and vep_res.get("status") == "unavailable") else "none_reported")
            ),
            "external_error": gn_res.get("error") or (vep_res.get("error") if not ext_freqs else None),
            "source": "external_live_api" if ext_freqs else "unavailable",
        },
        "F_evidence_gaps": gaps,
        "evidence_completeness_report": completeness_report,
        "research_recommendations": research_recommendations,
        "G_research_summary": {
            "stored_priority": ({
                "category": CATEGORY_LABELS_P[pri_row["category"]],
                "category_code": pri_row["category"],
                "score": pri_row["score"],
                "tier": TIER_LABELS_P[pri_row["tier"]],
                "rule_id": stored_rule["id"] if stored_rule else None,
                "source": "pipeline_derived",
            } if pri_row else None),
            "evaluated_priority": {
                "category": CATEGORY_LABELS_P[eval_res.category],
                "category_code": eval_res.category,
                "score": eval_res.score,
                "score_components": [{"factor": f, "contribution": w} for f, w in (eval_res.components or [])],
                "tier": TIER_LABELS_P[eval_res.tier],
                "rule_id": eval_res.rule_id,
                "rule_summary": eval_rule.summary,
                "explanation": eval_rule.explain(ev_obj),
                "rule_limitation": eval_rule.limitation,
                "includes_live_external": bool((not have_local_vep and ext_vep) or (not have_local_clinvar and cv_live_rec)),
                "source": "pipeline_derived",
            },
            "limitations": [
                "Research prioritisation indicates curation attention given available evidence, not pathogenicity or clinical risk.",
                "IndiGenomes contains no individual genotypes, sample IDs, or cohort allele frequencies.",
                "External population frequencies (gnomAD v4 / 1000G) must not be treated as IndiGen cohort allele frequencies.",
            ],
            "suggested_further_investigation": suggestions,
        },
        "H_scientific_literature": {
            "status": pm_res.get("status"),
            "query_used": pm_res.get("query_used"),
            "articles": pm_res.get("articles") or [],
            "counts_by_scope": pm_res.get("counts_by_scope") or {"variant_direct": 0, "gene_associated": 0, "general_background": 0},
            "disclaimer": pm_res.get("disclaimer"),
            "source": "external_live_api" if (pm_res.get("articles")) else "unavailable",
            "source_version": pm_res.get("source_version"),
            "retrieved_at_utc": pm_res.get("retrieved_at_utc"),
            "cached": bool(pm_res.get("cached")),
            "error": pm_res.get("error"),
            "note": pm_res.get("note"),
        },
        "same_position_other_alleles": same_pos_other,
        "nearby_variants": [
            {
                "id": variant_id(n["chrom"], n["pos"], n["ref"], n["alt"]),
                "chrom": n["chrom"], "pos": n["pos"], "ref": n["ref"], "alt": n["alt"],
                "variant_type": VT_LABELS.get(n["vt"], "Unknown"),
                "distance": n["pos"] - pos,
            }
            for n in neighbours
        ],
        "external_links": ext_links,
    }


@app.route("/api/investigate/query", methods=["GET", "POST"])
def investigate_query():
    """
    9-step Variant Investigation Pipeline returning structured sections A-H,
    evidence completeness report, and research recommendations.
    """
    payload = request.get_json(silent=True) if request.method == "POST" else {}
    if not isinstance(payload, dict):
        payload = {}
    return jsonify(_run_investigation_dict(payload, request.args))


@app.post("/api/investigate/pdf")
def investigate_pdf():
    """
    Generate and return a ReportLab PDF Research Report directly from a completed
    Variant Investigation payload (or run the pipeline for raw variant coordinates).
    """
    from reports.pdf_report import generate_variant_pdf_report

    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        body = {}

    inv = body.get("investigation")
    if not isinstance(inv, dict) or "A_variant_identification" not in inv:
        inv = _run_investigation_dict(body, request.args)

    investigator = str(body.get("investigator") or "").strip() or None
    note = str(body.get("note") or "").strip() or None
    pdf_bytes = generate_variant_pdf_report(
        inv,
        investigator=investigator,
        researcher_note=note,
        local_provenance=annotation_meta(),
    )

    vid = ((inv.get("A_variant_identification") or {}).get("variant_id") or {}).get("value") or "variant"
    safe_vid = re.sub(r"[^A-Za-z0-9._-]+", "_", str(vid)).strip("_")
    filename = f"GenomePredict_{safe_vid}_Research_Report.pdf"

    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _external_links(chrom: str, pos: int, ref: str, alt: str,
                    gene_id: Optional[str] = None,
                    variation_id: Optional[str] = None) -> dict[str, str]:
    c_no_chr = norm_chrom(chrom)
    c_chr = f"chr{c_no_chr}" if not chrom.startswith(("chr", "HLA-")) else chrom
    links = {
        "ensembl_region": f"https://www.ensembl.org/Homo_sapiens/Location/View?r={c_no_chr}:{max(1, pos - 50)}-{pos + 50}",
        "gnomad": f"https://gnomad.broadinstitute.org/variant/{c_no_chr}-{pos}-{ref}-{alt}?dataset=gnomad_r4",
        "ucsc": f"https://genome.ucsc.edu/cgi-bin/hgTracks?db=hg38&position={c_chr}:{max(1, pos - 25)}-{pos + 25}",
    }
    if gene_id:
        links["ensembl_gene"] = f"https://www.ensembl.org/Homo_sapiens/Gene/Summary?g={gene_id}"
    if variation_id:
        links["clinvar"] = f"https://www.ncbi.nlm.nih.gov/clinvar/variation/{variation_id}/"
    return links


def _format_unified_row(eng, r: sqlite3.Row) -> dict[str, Any]:
    e = build_evidence(eng, r)
    rule = rule_from_mask(r["rulemask"]) if r["rulemask"] is not None else None
    sources = []
    if r["clnsig"] or r["variation_id"] is not None:
        sources.append("ClinVar")
    if r["impact"] or r["most_severe_consequence"]:
        sources.append("Ensembl VEP")
    if r["region"] is not None:
        sources.append("Ensembl GTF")

    return {
        "vid": r["vid"],
        "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
        "chrom": r["chrom"],
        "pos": r["pos"],
        "ref": r["ref"],
        "alt": r["alt"],
        "variant_type": VT_LABELS.get(r["vt"], "Unknown"),
        "vrt_code": r["vrt"],
        "length_change": len(r["alt"]) - len(r["ref"]),
        "gene_name": r["gene_name"] or None,
        "gene_id": r["gene_id"],
        "biotype": r["biotype"],
        "n_genes": r["n_genes"] or 0,
        "region": REGION_LABELS.get(r["region"]) if r["region"] is not None else None,
        "priority_category": CATEGORY_LABELS_P.get(r["category"], "Insufficient evidence"),
        "priority_category_code": r["category"],
        "priority_score": r["score"],
        "evidence_tier": TIER_LABELS_P.get(r["tier"], TIER_LABELS_P[0]),
        "evidence_sources": sources,
        "rule_id": rule["id"] if rule else None,
        "explanation": eng.RULES_BY_ID[rule["id"]].explain(e) if rule else None,
        "clinvar": ({
            "clnsig": clean_clinvar(r["clnsig"]),
            "review_status": clean_clinvar(r["clnrevstat"]),
            "review_stars": r["review_stars"],
            "variation_id": r["variation_id"],
            "conditions": clean_clinvar(r["clndn"]),
        } if (r["clnsig"] is not None or r["variation_id"] is not None) else None),
        "vep": ({
            "most_severe_consequence": r["most_severe_consequence"],
            "impact": r["impact"],
            "amino_acids": r["amino_acids"],
            "transcript_id": r["transcript_id"],
            "sift_prediction": r["sift_prediction"],
            "polyphen_prediction": r["polyphen_prediction"],
        } if (r["most_severe_consequence"] is not None or r["impact"] is not None) else None),
    }


def _parse_variant_line(raw: str) -> Optional[dict[str, Any]]:
    s = raw.strip()
    if not s or s.startswith("#"):
        return None
    m = _RE_VAR_ALLELE.match(s)
    if m:
        return {"chrom": norm_chrom(m.group(1)), "pos": int(m.group(2)),
                "ref": m.group(3).upper(), "alt": m.group(4).upper(), "raw": s}
    parts = re.split(r"[\t\s]+", s)
    if len(parts) >= 5 and parts[1].isdigit():
        # VCF line: CHROM POS ID REF ALT ...
        alt = parts[4].split(",")[0].upper()
        ref = parts[3].upper()
        if re.match(r"^[ACGTN]+$", ref) and re.match(r"^[ACGTN]+$", alt):
            return {"chrom": norm_chrom(parts[0]), "pos": int(parts[1]),
                    "ref": ref, "alt": alt, "raw": s}
    if len(parts) >= 4 and parts[1].isdigit():
        # CHROM POS REF ALT
        ref, alt = parts[2].upper(), parts[3].upper()
        if re.match(r"^[ACGTN]+$", ref) and re.match(r"^[ACGTN]+$", alt):
            return {"chrom": norm_chrom(parts[0]), "pos": int(parts[1]),
                    "ref": ref, "alt": alt, "raw": s}
    m_pos = _RE_LOCUS_POS.match(s)
    if m_pos:
        return {"chrom": norm_chrom(m_pos.group(1)),
                "pos": int(m_pos.group(2).replace(",", "")),
                "ref": None, "alt": None, "raw": s}
    return None


@app.get("/api/search")
def omni_search():
    """Parse a variant ID, genomic locus, ClinVar ID, or gene symbol."""
    q = (request.args.get("q") or "").strip()
    if not q:
        raise ApiError("Query 'q' is required.")

    # 1. Exact variant coordinate + alleles
    parsed = _parse_variant_line(q)
    if parsed and parsed["ref"] and parsed["alt"]:
        conn = db()
        try:
            row = conn.execute(
                "SELECT rowid, chrom, pos, ref, alt FROM variants "
                "WHERE chrom=? AND pos=? AND ref=? AND alt=? LIMIT 1",
                (parsed["chrom"], parsed["pos"], parsed["ref"], parsed["alt"]),
            ).fetchone()
        finally:
            conn.close()
        return jsonify({
            "kind": "variant",
            "found": row is not None,
            "chrom": parsed["chrom"],
            "pos": parsed["pos"],
            "ref": parsed["ref"],
            "alt": parsed["alt"],
            "label": variant_id(parsed["chrom"], parsed["pos"], parsed["ref"], parsed["alt"]),
        })

    # 2. Locus range chr:start-end
    mr = _RE_LOCUS_RANGE.match(q)
    if mr:
        p1 = int(mr.group(2).replace(",", ""))
        p2 = int(mr.group(3).replace(",", ""))
        return jsonify({
            "kind": "region",
            "chrom": norm_chrom(mr.group(1)),
            "pos_min": min(p1, p2),
            "pos_max": max(p1, p2),
        })

    # 3. Single position chr:pos
    mp = _RE_LOCUS_POS.match(q)
    if mp:
        pos = int(mp.group(2).replace(",", ""))
        return jsonify({
            "kind": "region",
            "chrom": norm_chrom(mp.group(1)),
            "pos_min": pos,
            "pos_max": pos,
        })

    # 4. ClinVar variation ID (digits or VCV...)
    cv_id = None
    if q.isdigit():
        cv_id = q
    elif q.upper().startswith("VCV") and q[3:].lstrip("0").isdigit():
        cv_id = q[3:].lstrip("0")
    if cv_id and os.path.exists(ANNOT_DB):
        conn = db(with_annotations=True)
        try:
            crow = conn.execute(
                "SELECT v.chrom, v.pos, v.ref, v.alt, c.variation_id "
                "FROM ann.clinvar c JOIN main.variants v ON v.rowid = c.vid "
                "WHERE c.variation_id = ? LIMIT 1",
                (cv_id,),
            ).fetchone()
        finally:
            conn.close()
        if crow is not None:
            return jsonify({
                "kind": "variant",
                "found": True,
                "chrom": crow["chrom"],
                "pos": crow["pos"],
                "ref": crow["ref"],
                "alt": crow["alt"],
                "variation_id": crow["variation_id"],
                "label": variant_id(crow["chrom"], crow["pos"], crow["ref"], crow["alt"]),
            })

    # 5. Gene symbol or Ensembl ID
    conn = db(with_annotations=True)
    try:
        qu = q.upper()
        grow = conn.execute(
            "SELECT gidx, gene_id, gene_name, biotype, chrom, start, end, strand "
            "FROM ann.genes WHERE gene_name = ? OR gene_id = ? LIMIT 1",
            (qu, qu),
        ).fetchone()
        if grow is None:
            like_col = "gene_id" if qu.startswith("ENSG") else "gene_name"
            matches = conn.execute(
                f"SELECT gidx, gene_id, gene_name, biotype, chrom, start, end, strand "
                f"FROM ann.genes WHERE {like_col} LIKE ? ORDER BY LENGTH({like_col}), {like_col} LIMIT 8",
                (qu + "%",),
            ).fetchall()
        else:
            matches = [grow]
    finally:
        conn.close()

    return jsonify({
        "kind": "gene" if matches else "unknown",
        "found": bool(matches),
        "query": q,
        "genes": [dict(m) for m in matches],
    })


@app.get("/api/investigate/variants")
def investigate_variants():
    """Unified Variant Investigation query uniting variants, annotations, and priority."""
    eng = priority_engine()

    chrom = request.args.get("chrom") or None
    vtype = request.args.get("vtype") or None
    gene = (request.args.get("gene") or "").strip() or None
    region = request.args.get("region") or None
    category = request.args.get("category") or None
    clinsig = (request.args.get("clinsig") or "").strip() or None
    consequence = (request.args.get("consequence") or "").strip() or None
    has_clinvar = request.args.get("has_clinvar") in ("1", "true", "yes")
    has_vep = request.args.get("has_vep") in ("1", "true", "yes")
    pos_min = arg_int("pos_min")
    pos_max = arg_int("pos_max")
    ref = (request.args.get("ref") or "").strip() or None
    alt = (request.args.get("alt") or "").strip() or None

    sort = request.args.get("sort", "score")
    order = request.args.get("order", "desc")
    if sort not in ("score", "category", "position", "file"):
        raise ApiError("sort must be 'score', 'category', 'position', or 'file'.")
    if order not in ("asc", "desc"):
        raise ApiError("order must be 'asc' or 'desc'.")

    page = arg_int("page")
    page = 1 if page is None else page
    page_size = arg_int("page_size")
    page_size = 25 if page_size is None else page_size
    if page < 1:
        raise ApiError("page must be 1 or greater.")
    if not (1 <= page_size <= MAX_PAGE_SIZE):
        raise ApiError(f"page_size must be between 1 and {MAX_PAGE_SIZE}.")

    conn = db_priority(extra_annotations=True)
    where: list[str] = []
    params: list[Any] = []
    empty_result = False

    if chrom:
        where.append("v.chrom = ?")
        params.append(norm_chrom(chrom))
    if pos_min is not None:
        where.append("v.pos >= ?")
        params.append(pos_min)
    if pos_max is not None:
        where.append("v.pos <= ?")
        params.append(pos_max)
    if vtype:
        code = VT_BY_NAME.get(vtype.lower())
        if code is None:
            conn.close()
            raise ApiError(f"Unknown variant type '{vtype}'.")
        where.append("v.vt = ?")
        params.append(code)
    if ref:
        where.append("v.ref = ?")
        params.append(ref.upper())
    if alt:
        where.append("v.alt = ?")
        params.append(alt.upper())
    if category:
        ccode = CATEGORY_BY_NAME.get(category.lower())
        if ccode is None:
            conn.close()
            raise ApiError("category must be high, moderate, low or insufficient.")
        where.append("p.category = ?")
        params.append(ccode)
    if region:
        rcode = REGION_BY_NAME.get(region.lower())
        if rcode is None:
            conn.close()
            raise ApiError("Unknown region.")
        where.append("vg.region = ?")
        params.append(rcode)
    if gene:
        grow = conn.execute(
            "SELECT gidx FROM ann.genes WHERE gene_name = ? OR gene_id = ? LIMIT 1",
            (gene.upper(), gene.upper()),
        ).fetchone()
        if grow is None:
            empty_result = True
        else:
            where.append("vg.gidx = ?")
            params.append(grow["gidx"])
    if clinsig:
        where.append("cv.clnsig LIKE ?")
        params.append("%" + clinsig.replace(" ", "_") + "%")
    if consequence:
        where.append("vp.most_severe_consequence LIKE ?")
        params.append("%" + consequence.replace(" ", "_") + "%")

    if empty_result:
        conn.close()
        return jsonify({
            "page": page, "page_size": page_size, "total": 0, "total_is_exact": True,
            "total_pages": 1, "returned": 0, "sort": sort, "order": order, "items": [],
        })

    drive_clinvar = bool(has_clinvar or clinsig)
    drive_vep = bool((has_vep or consequence) and not drive_clinvar)

    # Choose optimal driving table
    if drive_clinvar:
        base_from = "FROM ann.clinvar cv"
        joins = [
            "JOIN pri.priority p ON p.vid = cv.vid",
            "JOIN variants v ON v.rowid = cv.vid",
            "LEFT JOIN ann.variant_gene vg ON vg.vid = cv.vid",
            "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            ("JOIN" if (has_vep or consequence) else "LEFT JOIN") + " ann.vep vp ON vp.vid = cv.vid",
        ]
    elif drive_vep:
        base_from = "FROM ann.vep vp"
        joins = [
            "JOIN pri.priority p ON p.vid = vp.vid",
            "JOIN variants v ON v.rowid = vp.vid",
            "LEFT JOIN ann.variant_gene vg ON vg.vid = vp.vid",
            "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            "LEFT JOIN ann.clinvar cv ON cv.vid = vp.vid",
        ]
    elif gene or region:
        base_from = "FROM ann.variant_gene vg"
        joins = [
            "JOIN pri.priority p ON p.vid = vg.vid",
            "JOIN variants v ON v.rowid = vg.vid",
            "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            "LEFT JOIN ann.clinvar cv ON cv.vid = vg.vid",
            "LEFT JOIN ann.vep vp ON vp.vid = vg.vid",
        ]
    elif chrom or pos_min is not None or pos_max is not None or ref or alt or vtype:
        base_from = "FROM variants v"
        joins = [
            "JOIN pri.priority p ON p.vid = v.rowid",
            "LEFT JOIN ann.variant_gene vg ON vg.vid = v.rowid",
            "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            "LEFT JOIN ann.clinvar cv ON cv.vid = v.rowid",
            "LEFT JOIN ann.vep vp ON vp.vid = v.rowid",
        ]
    else:
        base_from = "FROM pri.priority p"
        joins = [
            "JOIN variants v ON v.rowid = p.vid",
            "LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid",
            "LEFT JOIN ann.genes g ON g.gidx = vg.gidx",
            "LEFT JOIN ann.clinvar cv ON cv.vid = p.vid",
            "LEFT JOIN ann.vep vp ON vp.vid = p.vid",
        ]

    clause = (" WHERE " + " AND ".join(where)) if where else ""
    order_sql = {
        "score": f"p.score IS NULL, p.score {order.upper()}, p.vid",
        "category": f"p.category {order.upper()}, p.score IS NULL, p.score DESC, p.vid",
        "position": f"v.chrom, v.pos {order.upper()}",
        "file": f"v.pos {order.upper()}" if chrom else f"v.rowid {order.upper()}",
    }[sort]

    offset = (page - 1) * page_size
    psum = load_json(PRIORITY_SUMMARY_PATH)

    try:
        # Fast exact counts when matching precomputed totals
        if not where and not drive_clinvar and not drive_vep:
            total = load_stats()["counts"]["total_records"]
            exact = True
        elif (psum and category and len(where) == 1 and not drive_clinvar and not drive_vep):
            total = psum["counts"]["by_category"].get(
                CATEGORY_LABELS_P[CATEGORY_BY_NAME[category.lower()]], 0
            )
            exact = True
        elif (not drive_clinvar and not drive_vep and not category and not gene
              and not region and pos_min is None and pos_max is None and not ref and not alt
              and (chrom or vtype)):
            if chrom and not vtype:
                r = conn.execute("SELECT records FROM chrom_stats WHERE chrom=?",
                                 (norm_chrom(chrom),)).fetchone()
                total = r["records"] if r else 0
            elif chrom and vtype:
                r = conn.execute(f"SELECT {vtype.lower()} AS n FROM chrom_stats WHERE chrom=?",
                                 (norm_chrom(chrom),)).fetchone()
                total = r["n"] if r else 0
            else:
                total = load_stats()["variant_types"].get(VT_LABELS[VT_BY_NAME[vtype.lower()]], 0)
            exact = True
        else:
            # Build minimal count joins
            c_joins = []
            vid_expr = ("cv.vid" if drive_clinvar else "vp.vid" if drive_vep
                        else "vg.vid" if (gene or region) else "v.rowid"
                        if (chrom or pos_min is not None or pos_max is not None or ref or alt or vtype)
                        else "p.vid")
            if base_from != "FROM pri.priority p" and category:
                c_joins.append(f"JOIN pri.priority p ON p.vid = {vid_expr}")
            if (base_from != "FROM variants v"
                    and (chrom or pos_min is not None or pos_max is not None or ref or alt or vtype)):
                c_joins.append(f"JOIN variants v ON v.rowid = {vid_expr}")
            if base_from != "FROM ann.variant_gene vg" and (gene or region):
                c_joins.append(f"LEFT JOIN ann.variant_gene vg ON vg.vid = {vid_expr}")
            if (has_vep or consequence) and base_from != "FROM ann.vep vp":
                c_joins.append(f"JOIN ann.vep vp ON vp.vid = {vid_expr}")

            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM (SELECT 1 {base_from} {' '.join(c_joins)}{clause} LIMIT {COUNT_LIMIT})",
                params,
            ).fetchone()
            total = row["n"]
            exact = total < COUNT_LIMIT

        # Fast path when sorting all variants by score desc via idx_pri_score
        if (not where and not drive_clinvar and not drive_vep
                and sort == "score" and order == "desc"
                and psum and offset + page_size <= psum["counts"]["variants_with_a_score"]):
            rows = conn.execute("""
                SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                       v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                       vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                       cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn,
                       vp.impact, vp.most_severe_consequence, vp.transcript_id,
                       vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                FROM pri.priority p
                JOIN variants v ON v.rowid = p.vid
                LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid
                LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                LEFT JOIN ann.clinvar cv ON cv.vid = p.vid
                LEFT JOIN ann.vep vp ON vp.vid = p.vid
                WHERE p.score IS NOT NULL
                ORDER BY p.score DESC, p.vid
                LIMIT ? OFFSET ?
            """, (page_size, offset)).fetchall()
        else:
            join_sql = "\n".join(joins)
            rows = conn.execute(f"""
                SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                       v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                       vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                       cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn,
                       vp.impact, vp.most_severe_consequence, vp.transcript_id,
                       vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                {base_from}
                {join_sql}
                {clause}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
            """, (*params, page_size, offset)).fetchall()
    finally:
        conn.close()

    items = [_format_unified_row(eng, r) for r in rows]
    return jsonify({
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_is_exact": exact,
        "total_pages": max(1, (total + page_size - 1) // page_size),
        "returned": len(items),
        "sort": sort,
        "order": order,
        "items": items,
    })


@app.get("/api/investigate/variant")
def investigate_variant():
    """Unified single-variant dossier combining source, annotation, priority & links."""
    eng = priority_engine()
    chrom = request.args.get("chrom")
    ref = request.args.get("ref")
    alt = request.args.get("alt")
    pos = arg_int("pos")
    vid = arg_int("vid")

    conn = db_priority(extra_annotations=True)
    try:
        if vid is None:
            if not chrom or pos is None or not ref or not alt:
                raise ApiError("Pass vid, or chrom, pos, ref and alt.")
            row = conn.execute(
                "SELECT rowid FROM variants WHERE chrom=? AND pos=? AND ref=? AND alt=? LIMIT 1",
                (norm_chrom(chrom), pos, ref.upper(), alt.upper()),
            ).fetchone()
            if row is None:
                raise ApiError("Variant not found in the processed dataset.", 404)
            vid = row["rowid"]

        r = conn.execute("""
            SELECT v.rowid AS vid, v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                   p.category, p.tier, p.score, p.rulemask,
                   vg.region, vg.n_genes, g.gene_id, g.gene_name, g.biotype,
                   g.chrom AS gene_chrom, g.start AS gene_start, g.end AS gene_end, g.strand,
                   cv.variation_id, cv.allele_id, cv.clnsig, cv.clnrevstat, cv.review_stars,
                   cv.clndn, cv.clnvc, cv.mc, cv.geneinfo,
                   vp.most_severe_consequence, vp.consequence_terms, vp.impact,
                   vp.gene_id AS vep_gene_id, vp.gene_symbol, vp.transcript_id,
                   vp.transcript_biotype, vp.canonical, vp.exon, vp.intron,
                   vp.amino_acids, vp.codons, vp.protein_position,
                   vp.sift_prediction, vp.sift_score,
                   vp.polyphen_prediction, vp.polyphen_score, vp.n_transcripts
            FROM variants v
            LEFT JOIN pri.priority p ON p.vid = v.rowid
            LEFT JOIN ann.variant_gene vg ON vg.vid = v.rowid
            LEFT JOIN ann.genes g ON g.gidx = vg.gidx
            LEFT JOIN ann.clinvar cv ON cv.vid = v.rowid
            LEFT JOIN ann.vep vp ON vp.vid = v.rowid
            WHERE v.rowid = ?
        """, (vid,)).fetchone()
        if r is None:
            raise ApiError("Variant not found in the processed dataset.", 404)

        neighbours = conn.execute(
            "SELECT chrom,pos,ref,alt,vt FROM variants "
            "WHERE chrom=? AND pos BETWEEN ? AND ? AND pos != ? ORDER BY pos LIMIT 12",
            (r["chrom"], r["pos"] - 1000, r["pos"] + 1000, r["pos"]),
        ).fetchall()
    finally:
        conn.close()

    vrt_labels = load_stats()["vrt_info_field"]["labels"]
    e = build_evidence(eng, r)
    cfg = cached_priority_config(eng)
    result = eng.evaluate(e, cfg)
    rule = rule_from_mask(r["rulemask"]) if r["rulemask"] is not None else None
    components = eng.score_components(e, cfg)

    ann_block = {
        "gene_annotation_available": r["region"] is not None,
        "region": REGION_LABELS.get(r["region"]) if r["region"] is not None else None,
        "n_overlapping_genes": r["n_genes"],
        "gene": ({
            "gene_id": r["gene_id"],
            "gene_name": r["gene_name"] or None,
            "biotype": r["biotype"],
            "chrom": r["gene_chrom"],
            "start": r["gene_start"],
            "end": r["gene_end"],
            "strand": r["strand"],
        } if r["gene_id"] else None),
        "clinvar": ({
            "variation_id": r["variation_id"],
            "url": (f"https://www.ncbi.nlm.nih.gov/clinvar/variation/{r['variation_id']}/"
                    if r["variation_id"] else None),
            "allele_id": r["allele_id"],
            "clinical_significance": clean_clinvar(r["clnsig"]),
            "review_status": clean_clinvar(r["clnrevstat"]),
            "review_stars": r["review_stars"],
            "conditions": clean_clinvar(r["clndn"]),
            "clinvar_variant_type": clean_clinvar(r["clnvc"]),
            "molecular_consequence": clean_clinvar(r["mc"]),
            "gene_info": r["geneinfo"],
            "evidence_type": "database-reported assertion by submitters",
        } if (r["clnsig"] is not None or r["variation_id"] is not None) else None),
        "vep": ({
            "most_severe_consequence": r["most_severe_consequence"],
            "consequence_terms": (r["consequence_terms"] or "").split(",")
                                 if r["consequence_terms"] else [],
            "impact": r["impact"],
            "gene_id": r["vep_gene_id"],
            "gene_symbol": r["gene_symbol"],
            "transcript_id": r["transcript_id"],
            "transcript_biotype": r["transcript_biotype"],
            "canonical_transcript": bool(r["canonical"]),
            "exon": r["exon"],
            "intron": r["intron"],
            "amino_acids": r["amino_acids"],
            "codons": r["codons"],
            "protein_position": r["protein_position"],
            "transcripts_reported": r["n_transcripts"],
            "predictions": {
                "sift": {"prediction": r["sift_prediction"], "score": r["sift_score"],
                         "evidence_type": "computational prediction"},
                "polyphen": {"prediction": r["polyphen_prediction"], "score": r["polyphen_score"],
                             "evidence_type": "computational prediction"},
            },
            "evidence_type": "computational annotation against transcript models",
        } if r["most_severe_consequence"] is not None else None),
        "sources": annotation_meta(),
    }

    prio_block = {
        "priority": {
            "category": CATEGORY_LABELS_P[r["category"]] if r["category"] is not None else None,
            "category_code": r["category"],
            "meaning": eng.CATEGORY_MEANINGS[CATEGORY_LABELS_P[r["category"]]]
                       if r["category"] is not None else None,
            "score": r["score"],
            "score_components": [{"factor": f, "contribution": w}
                                 for f, w in (components or [])],
            "score_note": (
                "A relative ordering aid inside a category, computed from the configured weights. "
                "Not a probability, not a pathogenicity estimate."
                if r["score"] is not None else
                "No score: this variant carries no ClinVar or VEP evidence."
            ),
            "evidence_tier": TIER_LABELS_P[r["tier"]] if r["tier"] is not None else None,
        },
        "rule": rule,
        "explanation": eng.RULES_BY_ID[rule["id"]].explain(e) if rule else None,
        "reproduced_live": {
            "category": CATEGORY_LABELS_P[result.category],
            "rule_id": result.rule_id,
            "score": result.score,
            "matches_stored": (result.category == r["category"]
                               and result.rulemask == r["rulemask"]
                               and result.score == r["score"]),
        },
        "missing_evidence": eng.missing_evidence(e),
    }

    return jsonify({
        "vid": r["vid"],
        "present_in_dataset": {
            "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
            "chrom": r["chrom"], "pos": r["pos"], "ref": r["ref"], "alt": r["alt"],
            "qual": None, "filter": None,
            "info_VRT": r["vrt"],
            "info_VRT_description": vrt_labels.get(str(r["vrt"])),
        },
        "derived_in_this_pipeline": {
            "variant_type": VT_LABELS.get(r["vt"], "Unknown"),
            "ref_length": len(r["ref"]),
            "alt_length": len(r["alt"]),
            "length_change": len(r["alt"]) - len(r["ref"]),
            "substitution": f"{r['ref']}>{r['alt']}" if r["vt"] == 1 else None,
            "contig_class": contig_class_of(r["chrom"]),
        },
        "annotation_from_external_databases": ann_block,
        "prioritisation": prio_block,
        "external_links": _external_links(
            r["chrom"], r["pos"], r["ref"], r["alt"],
            gene_id=r["gene_id"], variation_id=r["variation_id"],
        ),
        "not_available_in_this_dataset": [
            "Individual genotype (no FORMAT or sample columns in the source VCF)",
            "Sample or participant identifier",
            "Allele frequency or allele count",
            "Quality score and filter status (both '.' in the source file)",
        ],
        "nearby_variants": [
            {
                "id": variant_id(n["chrom"], n["pos"], n["ref"], n["alt"]),
                "chrom": n["chrom"], "pos": n["pos"],
                "ref": n["ref"], "alt": n["alt"],
                "variant_type": VT_LABELS.get(n["vt"], "Unknown"),
                "distance": n["pos"] - r["pos"],
            }
            for n in neighbours
        ],
    })


@app.post("/api/investigate/live-vep")
def investigate_live_vep():
    """
    On-demand real-time Ensembl VEP lookup + live priority re-evaluation.
    Reuses src/external/ensembl_vep.py (SQLite-cached) and src/prioritization/engine.py.
    """
    from external.ensembl_vep import query_ensembl_vep
    from external.normalize import normalize_variant

    body = request.get_json(silent=True) or {}
    chrom = body.get("chrom") or request.args.get("chrom")
    pos = body.get("pos") or request.args.get("pos")
    ref = body.get("ref") or request.args.get("ref")
    alt = body.get("alt") or request.args.get("alt")
    force_refresh = str(body.get("force_refresh", request.args.get("force_refresh", False))).lower() in ("1", "true", "yes")

    v = _validate_variant_input(chrom, pos, ref, alt, body.get("assembly") or request.args.get("assembly", "GRCh38"))
    norm = normalize_variant(v["chrom"], v["pos"], v["ref"], v["alt"], assembly="GRCh38", use_ref_left_align=True)
    c, pos_i, ref_u, alt_u = norm.chrom, norm.pos, norm.ref, norm.alt

    eng = priority_engine()

    # Fetch stored positional + ClinVar context if variant exists in local DB
    stored_ctx = {
        "vid": 0, "region": None, "biotype": None, "gene_name": None,
        "n_genes": 0, "variation_id": None, "clnsig": None, "review_stars": None,
    }
    conn = db(with_annotations=os.path.exists(ANNOT_DB))
    try:
        row = conn.execute(
            "SELECT rowid FROM variants WHERE chrom=? AND pos=? AND ref=? AND alt=? LIMIT 1",
            (c, pos_i, ref_u, alt_u),
        ).fetchone()
        if row is not None and os.path.exists(ANNOT_DB):
            tables = annotation_tables(conn)
            sel_cv = (", cv.variation_id, cv.clnsig, cv.review_stars"
                      if "clinvar" in tables else ", NULL AS variation_id, NULL AS clnsig, NULL AS review_stars")
            ctx = conn.execute(f"""
                SELECT vg.vid, vg.region, vg.n_genes, g.gene_name, g.biotype {sel_cv}
                FROM ann.variant_gene vg
                LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                {"LEFT JOIN ann.clinvar cv ON cv.vid = vg.vid" if "clinvar" in tables else ""}
                WHERE vg.vid = ?
            """, (row["rowid"],)).fetchone()
            if ctx is not None:
                stored_ctx = dict(ctx)
    finally:
        conn.close()

    vep_res = query_ensembl_vep(norm, need_gene_overlap=False, force_refresh=force_refresh)
    if vep_res.get("status") == "unavailable":
        raise ApiError(
            f"{vep_res.get('error') or 'Live Ensembl VEP REST request failed.'} "
            "Local database records remain available offline.",
            502,
        )
    if vep_res.get("status") == "not_found" or not vep_res.get("vep"):
        raise ApiError("Ensembl VEP returned no annotation for this allele.", 404)

    cached = vep_res["vep"]
    from_cache = bool(vep_res.get("cached"))

    e = eng.Evidence(
        vid=stored_ctx["vid"] or 0,
        region=stored_ctx["region"],
        gene_biotype=stored_ctx["biotype"] or cached["transcript_biotype"],
        gene_name=stored_ctx["gene_name"] or cached["gene_symbol"],
        n_genes=stored_ctx["n_genes"] or 0,
        clinvar_present=stored_ctx["variation_id"] is not None,
        clinvar_class=eng.classify_clinvar(stored_ctx["clnsig"]),
        clinvar_raw=stored_ctx["clnsig"],
        review_stars=stored_ctx["review_stars"],
        vep_impact=cached["impact"],
        vep_consequence=cached["most_severe_consequence"],
        sift=cached["sift_prediction"],
        polyphen=cached["polyphen_prediction"],
    )
    cfg = cached_priority_config(eng)
    res = eng.evaluate(e, cfg)
    rule_obj = eng.RULES_BY_ID[res.rule_id]

    return jsonify({
        "live_external_lookup": True,
        "cached": from_cache,
        "source_version": vep_res.get("source_version"),
        "retrieved_at_utc": vep_res.get("retrieved_at_utc"),
        "variant": variant_id(c, pos_i, ref_u, alt_u),
        "vep": {
            **cached,
            "fetched_at_utc": vep_res.get("retrieved_at_utc"),
            "predictions": {
                "sift": {"prediction": cached["sift_prediction"], "score": cached["sift_score"]},
                "polyphen": {"prediction": cached["polyphen_prediction"], "score": cached["polyphen_score"]},
            },
        },
        "live_priority": {
            "category": CATEGORY_LABELS_P[res.category],
            "category_code": res.category,
            "score": res.score,
            "score_components": [{"factor": f, "contribution": w}
                                 for f, w in (res.components or [])],
            "evidence_tier": TIER_LABELS_P[res.tier],
            "rule_id": res.rule_id,
            "rule_summary": rule_obj.summary,
            "explanation": rule_obj.explain(e),
            "note": (
                "Computed live in memory by feeding the real-time Ensembl VEP REST response "
                "into src/prioritization/engine.py. Core IndiGenomes SQLite databases are unchanged."
            ),
        },
    })


@app.post("/api/investigate/batch")
def investigate_batch():
    """Screen a pasted list of up to 200 variant sites against the 18M catalogue."""
    body = request.get_json(silent=True) or {}
    raw_text = body.get("text") or ""
    lines = [l for l in str(raw_text).splitlines() if l.strip() and not l.strip().startswith("#")]
    if not lines:
        raise ApiError("Provide at least one variant line (e.g. 'chr13:32338167:C>G' or VCF rows).")
    if len(lines) > 200:
        raise ApiError("Batch screening supports up to 200 variants per request.")

    eng = priority_engine()
    conn = db_priority(extra_annotations=True)
    results = []
    matched_count = 0
    high_count = 0
    clinvar_count = 0

    try:
        for idx, line in enumerate(lines, start=1):
            parsed = _parse_variant_line(line)
            if not parsed:
                results.append({"line": idx, "input": line, "status": "unparsed", "matches": []})
                continue

            if parsed["ref"] and parsed["alt"]:
                rows = conn.execute("""
                    SELECT v.rowid AS vid, v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                           p.category, p.tier, p.score, p.rulemask,
                           vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                           cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn,
                           vp.impact, vp.most_severe_consequence, vp.transcript_id,
                           vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                    FROM variants v
                    LEFT JOIN pri.priority p ON p.vid = v.rowid
                    LEFT JOIN ann.variant_gene vg ON vg.vid = v.rowid
                    LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                    LEFT JOIN ann.clinvar cv ON cv.vid = v.rowid
                    LEFT JOIN ann.vep vp ON vp.vid = v.rowid
                    WHERE v.chrom = ? AND v.pos = ? AND v.ref = ? AND v.alt = ?
                    LIMIT 5
                """, (parsed["chrom"], parsed["pos"], parsed["ref"], parsed["alt"])).fetchall()
            else:
                rows = conn.execute("""
                    SELECT v.rowid AS vid, v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                           p.category, p.tier, p.score, p.rulemask,
                           vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                           cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn,
                           vp.impact, vp.most_severe_consequence, vp.transcript_id,
                           vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                    FROM variants v
                    LEFT JOIN pri.priority p ON p.vid = v.rowid
                    LEFT JOIN ann.variant_gene vg ON vg.vid = v.rowid
                    LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                    LEFT JOIN ann.clinvar cv ON cv.vid = v.rowid
                    LEFT JOIN ann.vep vp ON vp.vid = v.rowid
                    WHERE v.chrom = ? AND v.pos = ?
                    LIMIT 10
                """, (parsed["chrom"], parsed["pos"])).fetchall()

            formatted = [_format_unified_row(eng, r) for r in rows]
            if formatted:
                matched_count += 1
                if any(it["priority_category_code"] == 3 for it in formatted):
                    high_count += 1
                if any(it["clinvar"] is not None for it in formatted):
                    clinvar_count += 1
            results.append({
                "line": idx,
                "input": line,
                "parsed": parsed,
                "status": "matched" if formatted else "not_in_catalogue",
                "matches": formatted,
            })
    finally:
        conn.close()

    return jsonify({
        "summary": {
            "submitted": len(lines),
            "matched": matched_count,
            "unmatched": sum(1 for r in results if r["status"] == "not_in_catalogue"),
            "unparsed": sum(1 for r in results if r["status"] == "unparsed"),
            "high_priority_hits": high_count,
            "clinvar_hits": clinvar_count,
        },
        "results": results,
    })


@app.get("/api/gene/dossier")
def gene_dossier():
    """Gene-level evidence summary and top prioritised variants for a gene."""
    q = (request.args.get("gene") or "").strip()
    if not q:
        raise ApiError("Query parameter 'gene' is required.")

    eng = priority_engine()
    conn = db_priority(extra_annotations=True)
    try:
        qu = q.upper()
        grow = conn.execute(
            "SELECT gidx, gene_id, gene_name, biotype, chrom, start, end, strand "
            "FROM ann.genes WHERE gene_name = ? OR gene_id = ? LIMIT 1",
            (qu, qu),
        ).fetchone()
        if grow is None:
            raise ApiError(f"Gene '{q}' not found in Ensembl GRCh38 annotation.", 404)

        gidx = grow["gidx"]
        reg_rows = conn.execute(
            "SELECT region, COUNT(*) AS n FROM ann.variant_gene WHERE gidx = ? GROUP BY region",
            (gidx,),
        ).fetchall()
        pri_rows = conn.execute(
            "SELECT p.category, COUNT(*) AS n "
            "FROM ann.variant_gene vg JOIN pri.priority p ON p.vid = vg.vid "
            "WHERE vg.gidx = ? GROUP BY p.category",
            (gidx,),
        ).fetchall()
        cv_rows = conn.execute(
            "SELECT cv.clnsig, COUNT(*) AS n "
            "FROM ann.variant_gene vg JOIN ann.clinvar cv ON cv.vid = vg.vid "
            "WHERE vg.gidx = ? GROUP BY cv.clnsig ORDER BY n DESC LIMIT 12",
            (gidx,),
        ).fetchall()
        vep_count = conn.execute(
            "SELECT COUNT(*) FROM ann.variant_gene vg JOIN ann.vep vp ON vp.vid = vg.vid WHERE vg.gidx = ?",
            (gidx,),
        ).fetchone()[0]
        top_rows = conn.execute("""
            SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                   v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                   vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                   cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn,
                   vp.impact, vp.most_severe_consequence, vp.transcript_id,
                   vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
            FROM ann.variant_gene vg
            JOIN pri.priority p ON p.vid = vg.vid
            JOIN variants v ON v.rowid = vg.vid
            LEFT JOIN ann.genes g ON g.gidx = vg.gidx
            LEFT JOIN ann.clinvar cv ON cv.vid = vg.vid
            LEFT JOIN ann.vep vp ON vp.vid = vg.vid
            WHERE vg.gidx = ?
            ORDER BY p.category DESC, p.score IS NULL, p.score DESC, v.pos ASC
            LIMIT 25
        """, (gidx,)).fetchall()
    finally:
        conn.close()

    by_region = {REGION_LABELS[r["region"]]: r["n"] for r in reg_rows}
    by_category = {CATEGORY_LABELS_P[r["category"]]: r["n"] for r in pri_rows}
    total_variants = sum(by_region.values())

    return jsonify({
        "gene": dict(grow),
        "totals": {
            "variants_in_catalogue": total_variants,
            "clinvar_matched": sum(r["n"] for r in cv_rows),
            "vep_annotated": vep_count,
            "high_priority": by_category.get("High research priority", 0),
            "moderate_priority": by_category.get("Moderate research priority", 0),
        },
        "by_region": by_region,
        "by_category": by_category,
        "clinvar_breakdown": [{"significance": clean_clinvar(r["clnsig"]), "count": r["n"]} for r in cv_rows],
        "top_variants": [_format_unified_row(eng, r) for r in top_rows],
        "external_links": {
            "ensembl_gene": f"https://www.ensembl.org/Homo_sapiens/Gene/Summary?g={grow['gene_id']}",
            "clinvar_gene": f"https://www.ncbi.nlm.nih.gov/clinvar/?term={grow['gene_name'] or grow['gene_id']}%5Bgene%5D",
            "gnomad_gene": f"https://gnomad.broadinstitute.org/gene/{grow['gene_id']}?dataset=gnomad_r4",
        },
    })


@app.get("/api/evidence/summary")
def evidence_summary():
    """Consolidated summary payload for the Evidence Analysis page."""
    gene = load_json(GENE_SUMMARY_PATH)
    clinvar = load_json(CLINVAR_SUMMARY_PATH)
    vep = load_json(VEP_SUMMARY_PATH)
    # The summary file predates the VEP coverage extension, so the consequence
    # counts are read from the database, which holds every current record.
    if vep is not None and os.path.exists(ANNOT_DB):
        conn = db(with_annotations=True)
        try:
            if "vep" in annotation_tables(conn):
                counts = {
                    r[0]: r[1] for r in conn.execute(
                        "SELECT most_severe_consequence, COUNT(*) FROM vep "
                        "WHERE most_severe_consequence IS NOT NULL "
                        "GROUP BY most_severe_consequence ORDER BY COUNT(*) DESC")
                }
                vep = {**vep, "most_severe_consequence_distribution": counts}
        finally:
            conn.close()
    provenance = load_json(PROVENANCE_PATH)
    priority = load_json(PRIORITY_SUMMARY_PATH)
    stats = load_stats()
    return jsonify({
        "catalogue": stats["counts"],
        "gene_stage": gene,
        "clinvar_stage": clinvar,
        "vep_stage": vep,
        "priority_summary": priority,
        "provenance": provenance,
        "meta": annotation_meta(),
    })


@app.post("/api/recommendations/simulate")
def simulate_recommendations():
    """
    In-memory threshold sensitivity test using src/prioritization/engine.py.
    Never modifies config/prioritization.json or prioritization.db.
    """
    body = request.get_json(silent=True) or {}
    gene = (body.get("gene") or "").strip() or None
    min_stars = body.get("min_review_stars_for_high")
    if min_stars is None:
        min_stars = 1
    try:
        min_stars = int(min_stars)
    except (TypeError, ValueError):
        raise ApiError("min_review_stars_for_high must be an integer (0..4).")
    min_stars = max(0, min(4, min_stars))

    w_pathogenic = int(body.get("weight_pathogenic", 40))
    w_vep_high = int(body.get("weight_vep_high", 35))
    disable_h2 = bool(body.get("disable_h2_conflicting", False))
    disable_h3 = bool(body.get("disable_h3_vep_high", False))

    eng = priority_engine()
    base_cfg = cached_priority_config(eng)
    sim_cfg = json.loads(json.dumps(base_cfg))
    sim_cfg["thresholds"]["min_review_stars_for_high"] = min_stars
    sim_cfg["score"]["clinvar_class"]["pathogenic"] = w_pathogenic
    sim_cfg["score"]["vep_impact"]["HIGH"] = w_vep_high
    sim_cfg["rules_enabled"]["H2_clinvar_conflicting_reviewed"] = not disable_h2
    sim_cfg["rules_enabled"]["H3_vep_high_impact"] = not disable_h3

    conn = db_priority(extra_annotations=True)
    try:
        if gene:
            grow = conn.execute(
                "SELECT gidx FROM ann.genes WHERE gene_name = ? OR gene_id = ? LIMIT 1",
                (gene.upper(), gene.upper()),
            ).fetchone()
            if grow is None:
                raise ApiError(f"Gene '{gene}' not found.", 404)
            rows = conn.execute("""
                SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                       v.chrom, v.pos, v.ref, v.alt, v.vt,
                       vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                       cv.clnsig, cv.review_stars, cv.variation_id,
                       vp.impact, vp.most_severe_consequence,
                       vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                FROM ann.variant_gene vg
                JOIN pri.priority p ON p.vid = vg.vid
                JOIN variants v ON v.rowid = vg.vid
                LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                LEFT JOIN ann.clinvar cv ON cv.vid = vg.vid
                LEFT JOIN ann.vep vp ON vp.vid = vg.vid
                WHERE vg.gidx = ? AND p.tier >= 2
                ORDER BY p.category DESC, p.score DESC
                LIMIT 250
            """, (grow["gidx"],)).fetchall()
        else:
            rows = conn.execute("""
                SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                       v.chrom, v.pos, v.ref, v.alt, v.vt,
                       vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                       cv.clnsig, cv.review_stars, cv.variation_id,
                       vp.impact, vp.most_severe_consequence,
                       vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                FROM pri.priority p
                JOIN variants v ON v.rowid = p.vid
                LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid
                LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                LEFT JOIN ann.clinvar cv ON cv.vid = p.vid
                LEFT JOIN ann.vep vp ON vp.vid = p.vid
                WHERE p.category = 3 OR (p.tier >= 2 AND p.category = 2)
                ORDER BY p.category DESC, p.score DESC
                LIMIT 250
            """).fetchall()
    finally:
        conn.close()

    before_counts: dict[str, int] = {v: 0 for v in CATEGORY_LABELS_P.values()}
    after_counts: dict[str, int] = {v: 0 for v in CATEGORY_LABELS_P.values()}
    shifted = []

    for r in rows:
        e = build_evidence(eng, r)
        orig_cat = CATEGORY_LABELS_P[r["category"]]
        before_counts[orig_cat] += 1
        sim_res = eng.evaluate(e, sim_cfg)
        new_cat = CATEGORY_LABELS_P[sim_res.category]
        after_counts[new_cat] += 1
        if sim_res.category != r["category"] or sim_res.score != r["score"]:
            shifted.append({
                "id": variant_id(r["chrom"], r["pos"], r["ref"], r["alt"]),
                "chrom": r["chrom"], "pos": r["pos"], "ref": r["ref"], "alt": r["alt"],
                "gene_name": r["gene_name"],
                "before_category": orig_cat,
                "after_category": new_cat,
                "before_score": r["score"],
                "after_score": sim_res.score,
                "after_rule": sim_res.rule_id,
            })

    return jsonify({
        "scope": f"Gene {gene.upper()}" if gene else "Top 250 evidence-backed High/Moderate variants",
        "variants_evaluated": len(rows),
        "before_counts": before_counts,
        "after_counts": after_counts,
        "changed_count": len(shifted),
        "changed_examples": shifted[:30],
    })


@app.route("/api/literature/search", methods=["GET", "POST"])
def literature_search():
    """
    Interactive Scientific Literature Discovery against NCBI PubMed E-utilities.
    Supports filtering by gene name, variant identifier, publication year, and sort order,
    and distinguishes direct variant mentions, gene-associated studies, and background research.
    """
    from external.pubmed_api import search_pubmed_literature

    payload = request.get_json(silent=True) if request.method == "POST" else {}
    if not isinstance(payload, dict):
        payload = {}

    def param(name: str, default: Any = None) -> Any:
        val = payload.get(name)
        if val is None or val == "":
            val = request.args.get(name, default)
        return val

    gene = str(param("gene", "") or "").strip().upper() or None
    variant = str(param("variant", "") or "").strip() or None
    if not gene and not variant:
        raise ApiError("Provide a gene name and/or variant identifier to search PubMed.", 400)

    def _parse_year(raw: Any, label: str) -> Optional[int]:
        if raw is None or str(raw).strip() == "":
            return None
        try:
            y = int(str(raw).strip())
        except ValueError:
            raise ApiError(f"{label} must be a 4-digit integer year.")
        if y < 1900 or y > 2100:
            raise ApiError(f"{label} must be between 1900 and 2100.")
        return y

    year_from = _parse_year(param("year_from"), "year_from")
    year_to = _parse_year(param("year_to"), "year_to")
    if year_from and year_to and year_from > year_to:
        raise ApiError("year_from cannot exceed year_to.")

    sort_raw = str(param("sort", "relevance") or "relevance").strip().lower()
    if sort_raw not in ("relevance", "pub_date", "newest", "date"):
        raise ApiError("sort must be 'relevance' or 'pub_date'.")
    sort = "pub_date" if sort_raw in ("pub_date", "newest", "date") else "relevance"

    limit_raw = param("limit", 12)
    try:
        limit = int(limit_raw)
    except (TypeError, ValueError):
        raise ApiError("limit must be an integer.")
    if not (1 <= limit <= 25):
        raise ApiError("limit must be between 1 and 25.")

    force_refresh = str(param("force_refresh", False)).lower() in ("1", "true", "yes")

    res = search_pubmed_literature(
        gene_symbol=gene,
        variant_id=variant,
        year_from=year_from,
        year_to=year_to,
        sort=sort,
        max_results=limit,
        force_refresh=force_refresh,
    )
    return jsonify({
        **res,
        "filters_applied": {
            "gene": gene,
            "variant": variant,
            "year_from": year_from,
            "year_to": year_to,
            "sort": sort,
            "limit": limit,
        },
    })


@app.post("/api/report/build")
def build_research_report():
    """Build a structured research dossier (JSON + Markdown) for pinned variants or a gene."""
    body = request.get_json(silent=True) or {}
    title = (body.get("title") or "IndiGenomes Variant Investigation Report").strip()
    investigator = (body.get("investigator") or "Research Analyst").strip()
    hypothesis = (body.get("hypothesis") or "").strip()
    gene_query = (body.get("gene") or "").strip() or None
    pinned = body.get("variants") or []
    notes = body.get("notes") or {}
    pinned_lit = body.get("literature") or []

    eng = priority_engine()
    resolved_variants = []

    conn = db_priority(extra_annotations=True)
    try:
        for item in pinned[:100]:
            chrom = norm_chrom(str(item.get("chrom", "")))
            pos = item.get("pos")
            ref = str(item.get("ref", "")).upper()
            alt = str(item.get("alt", "")).upper()
            if not chrom or pos is None or not ref or not alt:
                continue
            r = conn.execute("""
                SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                       v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                       vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                       cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn,
                       vp.impact, vp.most_severe_consequence, vp.transcript_id,
                       vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                FROM variants v
                LEFT JOIN pri.priority p ON p.vid = v.rowid
                LEFT JOIN ann.variant_gene vg ON vg.vid = v.rowid
                LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                LEFT JOIN ann.clinvar cv ON cv.vid = v.rowid
                LEFT JOIN ann.vep vp ON vp.vid = v.rowid
                WHERE v.chrom=? AND v.pos=? AND v.ref=? AND v.alt=? LIMIT 1
            """, (chrom, int(pos), ref, alt)).fetchone()
            if r is not None:
                fmt_row = _format_unified_row(eng, r)
                fmt_row["researcher_note"] = str(notes.get(fmt_row["id"], "") or "")
                resolved_variants.append(fmt_row)

        if gene_query and not resolved_variants:
            grow = conn.execute(
                "SELECT gidx, gene_name, gene_id FROM ann.genes WHERE gene_name=? OR gene_id=? LIMIT 1",
                (gene_query.upper(), gene_query.upper()),
            ).fetchone()
            if grow is not None:
                rows = conn.execute("""
                    SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                           v.chrom, v.pos, v.ref, v.alt, v.vt, v.vrt,
                           vg.region, vg.n_genes, g.gene_name, g.gene_id, g.biotype,
                           cv.clnsig, cv.clnrevstat, cv.review_stars, cv.variation_id, cv.clndn,
                           vp.impact, vp.most_severe_consequence, vp.transcript_id,
                           vp.sift_prediction, vp.polyphen_prediction, vp.amino_acids
                    FROM ann.variant_gene vg
                    JOIN pri.priority p ON p.vid = vg.vid
                    JOIN variants v ON v.rowid = vg.vid
                    LEFT JOIN ann.genes g ON g.gidx = vg.gidx
                    LEFT JOIN ann.clinvar cv ON cv.vid = vg.vid
                    LEFT JOIN ann.vep vp ON vp.vid = vg.vid
                    WHERE vg.gidx = ? AND p.tier >= 2
                    ORDER BY p.category DESC, p.score IS NULL, p.score DESC
                    LIMIT 50
                """, (grow["gidx"],)).fetchall()
                for r in rows:
                    fmt_row = _format_unified_row(eng, r)
                    fmt_row["researcher_note"] = str(notes.get(fmt_row["id"], "") or "")
                    resolved_variants.append(fmt_row)
    finally:
        conn.close()

    meta = annotation_meta()
    generated_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")

    md_lines = [
        f"# {title}",
        "",
        f"- **Generated (UTC):** {generated_utc}",
        f"- **Investigator:** {investigator}",
        f"- **Source Catalogue:** IndiGenomes GRCh38 (`IndiGenomes_Variants.vcf.gz`, 18,016,257 unique variant sites)",
        f"- **External References:** Ensembl GTF release {meta.get('ensembl_release', '116')}, "
        f"NCBI ClinVar ({meta.get('clinvar_file_date', '2026-11-08')}), Ensembl VEP release {meta.get('vep_ensembl_release', '116')}",
    ]
    if gene_query:
        md_lines.append(f"- **Target Gene Focus:** {gene_query.upper()}")
    if hypothesis:
        md_lines.extend(["", "## Research Objective / Notes", "", hypothesis])

    md_lines.extend([
        "",
        f"## Investigated Variants ({len(resolved_variants)})",
        "",
        "| Variant ID | Gene | Region | Priority | Score | Rule | ClinVar | VEP Consequence | Notes |",
        "|---|---|---|---|---:|---|---|---|---|",
    ])
    for v in resolved_variants:
        cv = v["clinvar"]["clnsig"] if v["clinvar"] else "No record"
        vep_c = v["vep"]["most_severe_consequence"] if v["vep"] else "Not in local VEP"
        sc = str(v["priority_score"]) if v["priority_score"] is not None else "—"
        note = v["researcher_note"].replace("|", "/").replace("\n", " ")
        md_lines.append(
            f"| `{v['id']}` | {v['gene_name'] or '—'} | {v['region'] or '—'} | "
            f"{v['priority_category']} | {sc} | `{v['rule_id'] or '—'}` | "
            f"{cv} | {vep_c} | {note} |"
        )

    md_lines.extend([
        "",
        "## Evidence Details & Rule Explanations",
        "",
    ])
    for v in resolved_variants:
        md_lines.append(f"### `{v['id']}` ({v['gene_name'] or 'intergenic/unannotated'})")
        md_lines.append(f"- **Priority:** {v['priority_category']} (Score: {v['priority_score'] if v['priority_score'] is not None else 'N/A'}, Tier: {v['evidence_tier']})")
        if v["explanation"]:
            md_lines.append(f"- **Rule (`{v['rule_id']}`):** {v['explanation']}")
        if v["clinvar"]:
            md_lines.append(f"- **ClinVar:** {v['clinvar']['clnsig']} ({v['clinvar']['review_stars']}-star, ID `{v['clinvar']['variation_id']}`)")
        if v["vep"]:
            md_lines.append(f"- **VEP:** {v['vep']['most_severe_consequence']} ({v['vep']['impact']}), SIFT={v['vep']['sift_prediction'] or '—'}, PolyPhen={v['vep']['polyphen_prediction'] or '—'}")
        if v["researcher_note"]:
            md_lines.append(f"- **Researcher Note:** {v['researcher_note']}")
        md_lines.append("")

    sanitized_lit = []
    seen_pmids: set[str] = set()
    for art in (pinned_lit[:50] if isinstance(pinned_lit, list) else []):
        if not isinstance(art, dict):
            continue
        pmid = str(art.get("pmid") or "").strip()
        if not pmid or pmid in seen_pmids:
            continue
        seen_pmids.add(pmid)
        sanitized_lit.append({
            "pmid": pmid,
            "title": str(art.get("title") or f"PubMed {pmid}"),
            "authors": art.get("authors") or ([art.get("first_author")] if art.get("first_author") else []),
            "first_author": art.get("first_author"),
            "journal": art.get("journal") or "",
            "pubyear": art.get("pubyear"),
            "pubdate": art.get("pubdate") or "",
            "abstract": art.get("abstract"),
            "doi": art.get("doi"),
            "url": art.get("url") or f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "evidence_scope": art.get("evidence_scope") or "general_background",
            "evidence_scope_label": art.get("evidence_scope_label") or "General Background Research",
            "match_reason": art.get("match_reason") or "",
        })

    if sanitized_lit:
        md_lines.extend([
            f"## Scientific Literature Citations ({len(sanitized_lit)})",
            "",
            "> **Note:** Presence in scientific literature does NOT by itself prove a variant is pathogenic; full-text methods and controls must be evaluated.",
            "",
        ])
        for a in sanitized_lit:
            au = a["first_author"] + (" et al." if len(a["authors"]) > 1 else "") if a.get("first_author") else "Authors unlisted"
            yr = str(a["pubyear"]) if a.get("pubyear") else (a["pubdate"] or "Year n/a")
            md_lines.append(
                f"- **[{a['title']}]({a['url']})** (PMID `{a['pmid']}`) — {au}, *{a['journal']}* ({yr}) "
                f"— Scope: *{a['evidence_scope_label']}*"
            )
            if a.get("abstract"):
                excerpt = a["abstract"].replace("\n", " ")[:420]
                if len(a["abstract"]) > 420:
                    excerpt += "..."
                md_lines.append(f"  - Abstract excerpt: {excerpt}")
        md_lines.append("")

    return jsonify({
        "generated_at_utc": generated_utc,
        "title": title,
        "investigator": investigator,
        "hypothesis": hypothesis,
        "provenance": meta,
        "variant_count": len(resolved_variants),
        "variants": resolved_variants,
        "literature_count": len(sanitized_lit),
        "literature": sanitized_lit,
        "markdown": "\n".join(md_lines),
    })


# --------------------------------------------------------------------------
# Static site
# --------------------------------------------------------------------------

@app.get("/favicon.ico")
def favicon():
    return Response(status=204)

@app.get("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.get("/static/<path:filename>")
def static_files(filename: str):
    return send_from_directory(FRONTEND_DIR, filename)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=False)
