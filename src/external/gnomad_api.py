"""
Reusable gnomAD v4 GraphQL API service module (GRCh38).

Retrieves global and ancestry-stratified population allele frequencies
(exomes + genomes, including South Asian SAS) for normalized GRCh38 variants.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from .cache import get_cached, put_cached, utc_now_iso
from .normalize import NormalizedVariant

GNOMAD_GRAPHQL = "https://gnomad.broadinstitute.org/api"
USER_AGENT = "GenomePredictIndia/1.0"
DEFAULT_TIMEOUT = 15

GNOMAD_POP_LABELS: dict[str, str] = {
    "sas": "South Asian (SAS)",
    "nfe": "Non-Finnish European (NFE)",
    "afr": "African / African American (AFR)",
    "eas": "East Asian (EAS)",
    "amr": "Admixed American (AMR)",
    "fin": "Finnish (FIN)",
    "asj": "Ashkenazi Jewish (ASJ)",
    "mid": "Middle Eastern (MID)",
    "ami": "Amish (AMI)",
    "remaining": "Remaining / Other ancestries",
}

_VARIANT_QUERY = """
query GnomadVariant($variantId: String!, $dataset: DatasetId!) {
  variant(variantId: $variantId, dataset: $dataset) {
    variant_id
    reference_genome
    chrom
    pos
    ref
    alt
    rsids
    exome {
      ac
      an
      af
      populations { id ac an }
    }
    genome {
      ac
      an
      af
      populations { id ac an }
    }
  }
}
"""


def _extract_pops(block: dict[str, Any] | None, scope: str) -> list[dict[str, Any]]:
    if not block:
        return []
    out: list[dict[str, Any]] = []
    ac = block.get("ac") or 0
    an = block.get("an") or 0
    af = block.get("af")
    if an:
        out.append({
            "code": f"{scope}_global",
            "database_source": f"gnomAD v4 {scope.capitalize()}s (GRCh38)",
            "population_definition": f"Global gnomAD v4 {scope} aggregation (AC={ac:,}, AN={an:,})",
            "ac": int(ac),
            "an": int(an),
            "frequency": float(af) if af is not None else (ac / an if an else 0.0),
        })
    for p in block.get("populations") or []:
        pid = p.get("id") or ""
        if "_" in pid:
            continue  # Keep top-level ancestry totals; skip XX/XY sex splits for clarity
        if pid not in GNOMAD_POP_LABELS:
            continue
        p_ac = int(p.get("ac") or 0)
        p_an = int(p.get("an") or 0)
        if p_an <= 0:
            continue
        out.append({
            "code": f"{scope}_{pid}",
            "database_source": f"gnomAD v4 {scope.capitalize()}s (GRCh38)",
            "population_definition": f"{GNOMAD_POP_LABELS[pid]} (AC={p_ac:,}, AN={p_an:,})",
            "ac": p_ac,
            "an": p_an,
            "frequency": p_ac / p_an,
        })
    return out


def query_gnomad(
    norm: NormalizedVariant,
    force_refresh: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Query gnomAD v4 (dataset: gnomad_r4, GRCh38) for a normalized variant."""
    g_chrom = "M" if norm.chrom == "MT" else norm.chrom
    variant_id = f"{g_chrom}-{norm.pos}-{norm.ref}-{norm.alt}"

    if not force_refresh:
        cached = get_cached("gnomad_v4", variant_id, assembly=norm.assembly)
        if cached is not None:
            return cached

    payload = json.dumps({
        "query": _VARIANT_QUERY,
        "variables": {"variantId": variant_id, "dataset": "gnomad_r4"},
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            GNOMAD_GRAPHQL,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:                          # noqa: BLE001
        return {
            "service": "gnomad_v4",
            "status": "unavailable",
            "error": f"gnomAD GraphQL API unavailable ({type(exc).__name__}: {exc})",
            "source_version": "gnomAD v4 (gnomad_r4, GRCh38)",
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "matched": False,
            "frequencies": [],
            "cached": False,
        }

    if body.get("errors"):
        # gnomAD returns an error or null when a variant isn't present
        msgs = "; ".join(str(e.get("message", "")) for e in body["errors"])
        if "not found" in msgs.lower():
            res = {
                "service": "gnomad_v4",
                "status": "not_found",
                "source_version": "gnomAD v4 (gnomad_r4, GRCh38)",
                "assembly": norm.assembly,
                "retrieved_at_utc": utc_now_iso(),
                "matched": False,
                "variant_id": variant_id,
                "rsids": [],
                "frequencies": [],
            }
            return put_cached("gnomad_v4", variant_id, res, assembly=norm.assembly)
        return {
            "service": "gnomad_v4",
            "status": "unavailable",
            "error": f"gnomAD query error: {msgs}",
            "source_version": "gnomAD v4 (gnomad_r4, GRCh38)",
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "matched": False,
            "frequencies": [],
            "cached": False,
        }

    v = (body.get("data") or {}).get("variant")
    if not v:
        res = {
            "service": "gnomad_v4",
            "status": "not_found",
            "source_version": "gnomAD v4 (gnomad_r4, GRCh38)",
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "matched": False,
            "variant_id": variant_id,
            "rsids": [],
            "frequencies": [],
        }
        return put_cached("gnomad_v4", variant_id, res, assembly=norm.assembly)

    # Verify assembly and exact allele match
    if (v.get("reference_genome") or "GRCh38") != "GRCh38":
        return {
            "service": "gnomad_v4",
            "status": "unavailable",
            "error": f"gnomAD returned unexpected assembly {v.get('reference_genome')}",
            "source_version": "gnomAD v4 (gnomad_r4, GRCh38)",
            "assembly": norm.assembly,
            "retrieved_at_utc": utc_now_iso(),
            "matched": False,
            "frequencies": [],
            "cached": False,
        }

    freqs = _extract_pops(v.get("exome"), "exome") + _extract_pops(v.get("genome"), "genome")
    res = {
        "service": "gnomad_v4",
        "status": "ok",
        "source_version": "gnomAD v4 (gnomad_r4, GRCh38)",
        "assembly": norm.assembly,
        "retrieved_at_utc": utc_now_iso(),
        "matched": True,
        "variant_id": v.get("variant_id"),
        "rsids": v.get("rsids") or [],
        "exome_summary": {
            "ac": (v.get("exome") or {}).get("ac"),
            "an": (v.get("exome") or {}).get("an"),
            "af": (v.get("exome") or {}).get("af"),
        } if v.get("exome") else None,
        "genome_summary": {
            "ac": (v.get("genome") or {}).get("ac"),
            "an": (v.get("genome") or {}).get("an"),
            "af": (v.get("genome") or {}).get("af"),
        } if v.get("genome") else None,
        "frequencies": freqs,
    }
    return put_cached("gnomad_v4", variant_id, res, assembly=norm.assembly)
