"""
Reusable NCBI ClinVar E-utilities REST API service module (GRCh38).

Queries NCBI Entrez (esearch + esummary on db=clinvar) by Variation ID or
GRCh38 chromosome/position, then verifies exact normalized allele alignment
via canonical_spdi (using src/external/normalize.py) so multiallelic sites and
differently represented alleles at the same coordinate are never conflated.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, Optional

from .cache import get_cached, put_cached, utc_now_iso
from .normalize import NormalizedVariant, spdi_matches_variant

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
USER_AGENT = "GenomePredictIndia/1.0"
DEFAULT_TIMEOUT = 15

REVIEW_STARS = {
    "practice guideline": 4,
    "reviewed by expert panel": 3,
    "criteria provided, multiple submitters, no conflicts": 2,
    "criteria provided, multiple submitters": 2,
    "criteria provided, single submitter": 1,
    "criteria provided, conflicting classifications": 1,
    "criteria provided, conflicting interpretations": 1,
    "no assertion criteria provided": 0,
    "no classification provided": 0,
    "no classifications from unflagged records": 0,
    "no classification for the single variant": 0,
}


def _http_json(url: str, timeout: int = DEFAULT_TIMEOUT) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_clinvar_record(uid: str, rec: dict[str, Any]) -> dict[str, Any]:
    germ = rec.get("germline_classification") or rec.get("clinical_significance") or {}
    rev_raw = (germ.get("review_status") or "").strip()
    stars = REVIEW_STARS.get(rev_raw.lower())
    traits = [t.get("trait_name") for t in (germ.get("trait_set") or []) if t.get("trait_name")]
    vs = (rec.get("variation_set") or [{}])[0]
    spdi = vs.get("canonical_spdi") or rec.get("canonical_spdi")
    genes = [g.get("symbol") for g in (rec.get("genes") or []) if g.get("symbol")]
    subs = rec.get("supporting_submissions") or {}

    return {
        "variation_id": str(uid),
        "accession": rec.get("accession"),
        "accession_version": rec.get("accession_version"),
        "title": rec.get("title"),
        "obj_type": rec.get("obj_type"),
        "clinical_significance": germ.get("description") or None,
        "review_status": rev_raw or None,
        "review_stars": stars,
        "last_evaluated": germ.get("last_evaluated") or None,
        "conditions": "; ".join(traits) if traits else None,
        "molecular_consequences": rec.get("molecular_consequence_list") or [],
        "genes": genes,
        "canonical_spdi": spdi,
        "supporting_scv_count": len(subs.get("scv") or []),
        "supporting_rcv": (subs.get("rcv") or [])[:5],
        "source_link": f"https://www.ncbi.nlm.nih.gov/clinvar/variation/{uid}/",
    }


def query_clinvar_live(
    norm: NormalizedVariant,
    known_variation_id: Optional[str] = None,
    force_refresh: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """
    Retrieve live NCBI ClinVar assertions for a normalized GRCh38 variant.
    Verifies exact allele match via SPDI before returning a matched record.
    """
    cache_key = f"{norm.chrom}:{norm.pos}:{norm.ref}>{norm.alt}"
    if not force_refresh:
        cached = get_cached("ncbi_clinvar", cache_key, assembly=norm.assembly)
        if cached is not None:
            return cached

    try:
        candidate_ids: list[str] = []
        if known_variation_id:
            candidate_ids.append(str(known_variation_id))

        # Search GRCh38 position window (cover indel span too)
        pos_end = norm.pos + max(0, len(norm.ref) - 1)
        if pos_end > norm.pos:
            pos_expr = f"{norm.pos}:{pos_end}[Base Position for Assembly GRCh38]"
        else:
            pos_expr = f"{norm.pos}[Base Position for Assembly GRCh38]"
        term = urllib.parse.quote(f"{norm.chrom}[Chromosome] AND {pos_expr}")
        es_url = f"{EUTILS}/esearch.fcgi?db=clinvar&term={term}&retmode=json&retmax=20"
        es = _http_json(es_url, timeout=timeout)
        for cid in es.get("esearchresult", {}).get("idlist", []):
            if str(cid) not in candidate_ids:
                candidate_ids.append(str(cid))

        if not candidate_ids:
            res = {
                "service": "ncbi_clinvar",
                "status": "not_found",
                "source_version": "NCBI ClinVar E-utilities (GRCh38)",
                "assembly": norm.assembly,
                "retrieved_at_utc": utc_now_iso(),
                "matched": False,
                "record": None,
                "same_coordinate_other_alleles": [],
                "note": "No ClinVar record exists at this GRCh38 coordinate. Absence from ClinVar is NOT evidence of benignity.",
            }
            return put_cached("ncbi_clinvar", cache_key, res, assembly=norm.assembly)

        sm_url = f"{EUTILS}/esummary.fcgi?db=clinvar&id={','.join(candidate_ids[:20])}&retmode=json"
        sm = _http_json(sm_url, timeout=timeout)
        result_map = sm.get("result") or {}

        exact_match: Optional[dict[str, Any]] = None
        other_alleles: list[dict[str, Any]] = []

        for cid in candidate_ids[:20]:
            rec = result_map.get(cid)
            if not isinstance(rec, dict):
                continue
            parsed = _parse_clinvar_record(cid, rec)
            spdi = parsed.get("canonical_spdi")
            is_exact = False
            if spdi:
                is_exact = spdi_matches_variant(spdi, norm)
            elif known_variation_id and str(cid) == str(known_variation_id):
                is_exact = True

            if is_exact and exact_match is None:
                exact_match = parsed
            else:
                other_alleles.append({
                    "variation_id": parsed["variation_id"],
                    "accession_version": parsed["accession_version"],
                    "title": parsed["title"],
                    "clinical_significance": parsed["clinical_significance"],
                    "canonical_spdi": spdi,
                    "source_link": parsed["source_link"],
                })

        if exact_match is None:
            res = {
                "service": "ncbi_clinvar",
                "status": "not_found",
                "source_version": "NCBI ClinVar E-utilities (GRCh38)",
                "assembly": norm.assembly,
                "retrieved_at_utc": utc_now_iso(),
                "matched": False,
                "record": None,
                "same_coordinate_other_alleles": other_alleles[:5],
                "note": (
                    "No ClinVar record matched this exact normalized allele"
                    + (f" ({len(other_alleles)} other allele(s) exist at this coordinate)." if other_alleles else ".")
                    + " Absence from ClinVar is NOT evidence of benignity."
                ),
            }
            return put_cached("ncbi_clinvar", cache_key, res, assembly=norm.assembly)

        sv = (
            f"NCBI ClinVar {exact_match['accession_version']}"
            if exact_match.get("accession_version")
            else "NCBI ClinVar E-utilities (GRCh38)"
        )
        res = {
            "service": "ncbi_clinvar",
            "status": "ok",
            "source_version": sv,
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "matched": True,
            "record": exact_match,
            "same_coordinate_other_alleles": other_alleles[:5],
            "note": "ClinVar entries are database-reported assertions by submitters, not experimental or clinical proof.",
        }
        return put_cached("ncbi_clinvar", cache_key, res, assembly=norm.assembly)
    except Exception as exc:                          # noqa: BLE001
        return {
            "service": "ncbi_clinvar",
            "status": "unavailable",
            "error": f"NCBI ClinVar API unavailable ({type(exc).__name__}: {exc})",
            "source_version": "NCBI ClinVar E-utilities (GRCh38)",
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "matched": False,
            "record": None,
            "same_coordinate_other_alleles": [],
            "cached": False,
        }
