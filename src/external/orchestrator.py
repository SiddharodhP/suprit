"""
Parallel fault-isolated orchestrator for all 4 external genomic resources:
  1. Ensembl VEP REST
  2. NCBI ClinVar E-utilities
  3. gnomAD v4 GraphQL
  4. NCBI PubMed E-utilities

Each service runs independently with timeouts and SQLite caching; failure of any
single resource never crashes or blocks the investigation workflow.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

from .clinvar_api import query_clinvar_live
from .ensembl_vep import query_ensembl_vep
from .gnomad_api import query_gnomad
from .normalize import NormalizedVariant
from .pubmed_api import query_pubmed


def gather_external_evidence(
    norm: NormalizedVariant,
    need_gene_overlap: bool = False,
    known_clinvar_id: Optional[str] = None,
    known_gene_symbol: Optional[str] = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """
    Query Ensembl VEP, NCBI ClinVar, and gnomAD concurrently, then query PubMed
    using discovered rsIDs, PubMed IDs, and gene symbol.
    """
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_vep = pool.submit(
            query_ensembl_vep, norm, need_gene_overlap=need_gene_overlap, force_refresh=force_refresh
        )
        f_cv = pool.submit(
            query_clinvar_live, norm, known_variation_id=known_clinvar_id, force_refresh=force_refresh
        )
        f_gn = pool.submit(
            query_gnomad, norm, force_refresh=force_refresh
        )

        vep_res = _safe_result(f_vep, "ensembl_vep")
        cv_res = _safe_result(f_cv, "ncbi_clinvar")
        gn_res = _safe_result(f_gn, "gnomad_v4")

    # Gather rsIDs, gene symbol, and colocated PMIDs for PubMed search
    rsids: list[str] = []
    for src in (vep_res.get("rsids") or [], gn_res.get("rsids") or []):
        for r in src:
            if r and r not in rsids:
                rsids.append(r)

    vep_block = vep_res.get("vep") or {}
    gene = (
        known_gene_symbol
        or vep_block.get("gene_symbol")
        or ((vep_res.get("overlap_genes") or [{}])[0].get("gene_name"))
    )
    pmids = vep_res.get("pubmed_ids") or []

    pm_res = query_pubmed(
        gene_symbol=gene,
        rsids=rsids,
        known_pmids=pmids,
        force_refresh=force_refresh,
    )

    return {
        "ensembl_vep": vep_res,
        "ncbi_clinvar": cv_res,
        "gnomad_v4": gn_res,
        "ncbi_pubmed": pm_res,
        "rsids": rsids,
    }


def _safe_result(fut, service_name: str) -> dict[str, Any]:
    try:
        return fut.result(timeout=20)
    except Exception as exc:                          # noqa: BLE001
        return {
            "service": service_name,
            "status": "unavailable",
            "error": f"{service_name} timed out or failed ({type(exc).__name__}: {exc})",
            "cached": False,
        }
