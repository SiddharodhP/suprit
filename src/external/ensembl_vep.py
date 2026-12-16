"""
Reusable Ensembl VEP & Gene Overlap REST API service module (GRCh38).

Retrieves transcript-level functional consequences, SIFT/PolyPhen-2 predictions,
colocated rsIDs, PubMed references, and fallback population allele frequencies.
Reuses pick_consequence() from src/annotation/annotate_vep.py.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Optional

from .cache import get_cached, put_cached, utc_now_iso
from .normalize import NormalizedVariant

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "annotation"))

REST = "https://rest.ensembl.org"
VEP_URL = (
    f"{REST}/vep/human/region"
    "?content-type=application/json&sift=b&polyphen=b&canonical=1&numbers=1"
    "&af=1&af_1kg=1&af_gnomade=1&af_gnomadg=1"
)
USER_AGENT = "GenomePredictIndia/1.0"
DEFAULT_TIMEOUT = 15

# Cache Ensembl release string once per process (also cached in external_cache.db)
_ENSEMBL_RELEASE_MEM: Optional[str] = None


def get_ensembl_release(timeout: int = 8) -> Optional[str]:
    """Query Ensembl REST /info/software for the active Ensembl release."""
    global _ENSEMBL_RELEASE_MEM
    if _ENSEMBL_RELEASE_MEM:
        return _ENSEMBL_RELEASE_MEM
    cached = get_cached("ensembl_meta", "software_release", assembly="GRCh38")
    if cached and cached.get("status") == "ok":
        _ENSEMBL_RELEASE_MEM = str(cached.get("release"))
        return _ENSEMBL_RELEASE_MEM
    try:
        req = urllib.request.Request(
            f"{REST}/info/software?content-type=application/json",
            headers={"User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        rel = data.get("release")
        if rel is not None:
            _ENSEMBL_RELEASE_MEM = str(rel)
            put_cached(
                "ensembl_meta",
                "software_release",
                {"status": "ok", "release": _ENSEMBL_RELEASE_MEM, "source_version": f"Ensembl REST {rel}"},
                assembly="GRCh38",
            )
            return _ENSEMBL_RELEASE_MEM
    except Exception:                                 # noqa: BLE001
        return None
    return None


def _pick_consequence(entry: dict[str, Any]) -> dict[str, Any]:
    try:
        import annotate_vep as av  # type: ignore
        return av.pick_consequence(entry)
    except Exception:                                 # noqa: BLE001
        tcs = entry.get("transcript_consequences") or []
        if not tcs:
            return {}
        order = {"HIGH": 0, "MODERATE": 1, "LOW": 2, "MODIFIER": 3}
        canonical = [t for t in tcs if t.get("canonical")]
        pool = canonical or tcs
        return min(pool, key=lambda t: (order.get(t.get("impact", "MODIFIER"), 4), t.get("transcript_id") or ""))


def _match_colocated_allele(freqs: dict[str, Any], norm: NormalizedVariant) -> Optional[dict[str, Any]]:
    """Carefully select only the frequency dictionary matching the exact ALT allele."""
    if not isinstance(freqs, dict) or not freqs:
        return None
    if norm.alt in freqs and isinstance(freqs[norm.alt], dict):
        return freqs[norm.alt]
    # Ensembl encodes minimal deleted allele as '-' when VCF was trimmed to anchor
    if len(norm.ref) > len(norm.alt):
        deleted_seq = norm.ref[1:]
        if "-" in freqs and isinstance(freqs["-"], dict):
            return freqs["-"]
        if deleted_seq in freqs and isinstance(freqs[deleted_seq], dict):
            return freqs[deleted_seq]
    if len(norm.alt) > len(norm.ref):
        inserted_seq = norm.alt[1:]
        if inserted_seq in freqs and isinstance(freqs[inserted_seq], dict):
            return freqs[inserted_seq]
    return None


def query_ensembl_vep(
    norm: NormalizedVariant,
    need_gene_overlap: bool = False,
    force_refresh: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """
    Query Ensembl VEP REST API (and Overlap fallback when requested) for one
    normalized GRCh38 variant. Results are cached in external_cache.db.
    """
    cache_key = f"{norm.chrom}:{norm.pos}:{norm.ref}>{norm.alt}"
    if not force_refresh:
        cached = get_cached("ensembl_vep", cache_key, assembly=norm.assembly)
        if cached is not None:
            return cached

    release = get_ensembl_release(timeout=6)
    source_version = f"Ensembl REST release {release}" if release else "Ensembl REST GRCh38"
    line = f"{norm.chrom} {norm.pos} . {norm.ref} {norm.alt} . . ."
    body = json.dumps({"variants": [line]}).encode("utf-8")

    try:
        req = urllib.request.Request(
            VEP_URL,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            entries = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {
            "service": "ensembl_vep",
            "status": "unavailable",
            "error": f"Ensembl VEP REST HTTP {exc.code}: {exc.reason}",
            "source_version": source_version,
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "cached": False,
        }
    except Exception as exc:                          # noqa: BLE001
        return {
            "service": "ensembl_vep",
            "status": "unavailable",
            "error": f"Ensembl VEP REST unreachable ({type(exc).__name__}: {exc})",
            "source_version": source_version,
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "cached": False,
        }

    if not entries:
        res = {
            "service": "ensembl_vep",
            "status": "not_found",
            "source_version": source_version,
            "ensembl_release": release,
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "vep": None,
            "transcripts": [],
            "colocated": [],
            "rsids": [],
            "pubmed_ids": [],
            "fallback_frequencies": {},
            "overlap_genes": [],
        }
        return put_cached("ensembl_vep", cache_key, res, assembly=norm.assembly)

    entry = entries[0]
    tc = _pick_consequence(entry)
    tcs = entry.get("transcript_consequences") or []

    vep_data = {
        "most_severe_consequence": entry.get("most_severe_consequence"),
        "consequence_terms": tc.get("consequence_terms") or [],
        "impact": tc.get("impact"),
        "gene_id": tc.get("gene_id"),
        "gene_symbol": tc.get("gene_symbol"),
        "transcript_id": tc.get("transcript_id"),
        "transcript_biotype": tc.get("biotype"),
        "canonical_transcript": bool(tc.get("canonical")),
        "exon": tc.get("exon"),
        "intron": tc.get("intron"),
        "amino_acids": tc.get("amino_acids"),
        "codons": tc.get("codons"),
        "protein_position": str(tc.get("protein_start")) if tc.get("protein_start") else None,
        "sift_prediction": tc.get("sift_prediction"),
        "sift_score": tc.get("sift_score"),
        "polyphen_prediction": tc.get("polyphen_prediction"),
        "polyphen_score": tc.get("polyphen_score"),
        "n_transcripts": len(tcs),
    }

    transcripts = [
        {
            "transcript_id": t.get("transcript_id"),
            "gene_symbol": t.get("gene_symbol"),
            "gene_id": t.get("gene_id"),
            "biotype": t.get("biotype"),
            "canonical": bool(t.get("canonical")),
            "impact": t.get("impact"),
            "consequence_terms": t.get("consequence_terms") or [],
            "exon": t.get("exon"),
            "intron": t.get("intron"),
            "amino_acids": t.get("amino_acids"),
        }
        for t in tcs[:8]
    ]

    rsids: list[str] = []
    pubmed_ids: list[str] = []
    colocated: list[dict[str, Any]] = []
    fallback_freqs: dict[str, float] = {}

    for cv in entry.get("colocated_variants") or []:
        cid = str(cv.get("id") or "")
        if cid.startswith("rs") and cid not in rsids:
            rsids.append(cid)
        for pmid in cv.get("pubmed") or []:
            ps = str(pmid)
            if ps not in pubmed_ids:
                pubmed_ids.append(ps)
        if cid.startswith("rs") or cv.get("clin_sig") or (cv.get("var_synonyms") or {}).get("ClinVar"):
            colocated.append({
                "id": cid,
                "clin_sig": cv.get("clin_sig") or [],
                "clin_sig_allele": cv.get("clin_sig_allele"),
                "clinvar_synonyms": ((cv.get("var_synonyms") or {}).get("ClinVar") or [])[:10],
            })
        matched_freqs = _match_colocated_allele(cv.get("frequencies") or {}, norm)
        if matched_freqs:
            for fk, fv in matched_freqs.items():
                if isinstance(fv, (int, float)):
                    fallback_freqs[fk] = float(fv)

    overlap_genes: list[dict[str, Any]] = []
    if need_gene_overlap and not vep_data.get("gene_id"):
        try:
            ov_url = (
                f"{REST}/overlap/region/human/{norm.chrom}:{norm.pos}-{norm.pos}"
                "?feature=gene;content-type=application/json"
            )
            req = urllib.request.Request(ov_url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=10) as resp:
                genes = json.loads(resp.read().decode("utf-8"))
            overlap_genes = [
                {
                    "gene_id": g.get("gene_id") or g.get("id"),
                    "gene_name": g.get("external_name"),
                    "biotype": g.get("biotype"),
                    "start": g.get("start"),
                    "end": g.get("end"),
                    "strand": "+" if g.get("strand") == 1 else "-" if g.get("strand") == -1 else None,
                }
                for g in genes
            ]
        except Exception:                             # noqa: BLE001
            pass

    res = {
        "service": "ensembl_vep",
        "status": "ok",
        "source_version": source_version,
        "ensembl_release": release,
        "assembly": norm.assembly,
        "retrieved_at_utc": utc_now_iso(),
        "vep": vep_data,
        "transcripts": transcripts,
        "colocated": colocated,
        "rsids": rsids,
        "pubmed_ids": pubmed_ids[:20],
        "fallback_frequencies": fallback_freqs,
        "overlap_genes": overlap_genes,
    }
    return put_cached("ensembl_vep", cache_key, res, assembly=norm.assembly)
