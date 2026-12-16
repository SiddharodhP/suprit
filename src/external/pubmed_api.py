"""
Reusable NCBI PubMed E-utilities REST API service module.

Supports:
  - Searching NCBI PubMed by variant identifier (rsID, HGVS, known PMIDs) and/or gene symbol
  - Filtering by publication year window (mindate/maxdate) and sort order (relevance or pub_date)
  - Fetching full publication metadata + abstracts via efetch.fcgi (XML)
  - Classifying publications into transparent evidence-scope tiers:
      1. variant_direct      (Directly mentions or is linked to this specific variant)
      2. gene_associated     (Discusses the associated gene)
      3. general_background  (General background research)

Never claims that citing a publication proves pathogenicity.
Caches successful lookups in external_cache.db.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Optional

from .cache import get_cached, put_cached, utc_now_iso

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
USER_AGENT = "GenomePredictIndia/1.0"
DEFAULT_TIMEOUT = 15

SCOPE_LABELS: dict[str, str] = {
    "variant_direct": "Direct Variant Mention",
    "gene_associated": "Gene-Associated Study",
    "general_background": "General Background Research",
}

LITERATURE_DISCLAIMER = (
    "Scientific literature presence does NOT establish pathogenicity or clinical causality; "
    "each study's cohort, controls, functional methods, and assertion criteria must be reviewed directly."
)


def _http_bytes(url: str, timeout: int = DEFAULT_TIMEOUT) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _http_json(url: str, timeout: int = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return json.loads(_http_bytes(url, timeout=timeout).decode("utf-8"))


def _xml_text(el: Optional[ET.Element]) -> str:
    if el is None:
        return ""
    return "".join(el.itertext()).strip()


def _parse_pubyear(article_el: ET.Element) -> Optional[int]:
    """Extract a 4-digit publication year from PubDate / ArticleDate / MedlineDate."""
    for path in (
        ".//Journal/JournalIssue/PubDate/Year",
        ".//ArticleDate/Year",
        ".//Journal/JournalIssue/PubDate/MedlineDate",
        ".//MedlineCitation/DateCompleted/Year",
    ):
        txt = _xml_text(article_el.find(path))
        if txt:
            m = re.search(r"(19\d{2}|20\d{2})", txt)
            if m:
                return int(m.group(1))
    return None


def _parse_efetch_xml(xml_bytes: bytes) -> dict[str, dict[str, Any]]:
    """Parse PubMed efetch XML into a mapping of pmid -> rich metadata + abstract."""
    root = ET.fromstring(xml_bytes)
    out: dict[str, dict[str, Any]] = {}
    for art in root.findall(".//PubmedArticle"):
        pmid = _xml_text(art.find("./MedlineCitation/PMID"))
        if not pmid:
            continue
        title = _xml_text(art.find(".//Article/ArticleTitle")).rstrip(".")
        journal = (
            _xml_text(art.find(".//Article/Journal/Title"))
            or _xml_text(art.find(".//Article/Journal/ISOAbbreviation"))
            or _xml_text(art.find("./MedlineCitation/MedlineJournalInfo/MedlineTA"))
        )
        year_int = _parse_pubyear(art)
        month = _xml_text(art.find(".//Journal/JournalIssue/PubDate/Month"))
        pubdate = f"{year_int} {month}".strip() if year_int else (month or "")

        authors: list[str] = []
        for au in art.findall(".//Article/AuthorList/Author"):
            last = _xml_text(au.find("LastName"))
            ini = _xml_text(au.find("Initials"))
            coll = _xml_text(au.find("CollectiveName"))
            if last:
                authors.append(f"{last} {ini}".strip())
            elif coll:
                authors.append(coll)

        abs_parts: list[str] = []
        for ab in art.findall(".//Article/Abstract/AbstractText"):
            txt = _xml_text(ab)
            if not txt:
                continue
            label = (ab.attrib.get("Label") or "").strip()
            abs_parts.append(f"{label}: {txt}" if label else txt)
        abstract = "\n\n".join(abs_parts) if abs_parts else None

        doi = None
        pmcid = None
        for aid in art.findall(".//PubmedData/ArticleIdList/ArticleId"):
            kind = aid.attrib.get("IdType")
            val = (aid.text or "").strip()
            if kind == "doi" and val and not doi:
                doi = val
            elif kind == "pmc" and val and not pmcid:
                pmcid = val

        out[pmid] = {
            "pmid": pmid,
            "title": title or f"PubMed Record {pmid}",
            "authors": authors,
            "first_author": authors[0] if authors else None,
            "journal": journal,
            "pubyear": year_int,
            "pubdate": pubdate,
            "abstract": abstract,
            "doi": doi,
            "pmcid": pmcid,
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        }
    return out


def _classify_article_scope(
    meta: dict[str, Any],
    *,
    pmid: str,
    direct_pmids: set[str],
    variant_tokens: list[str],
    gene_symbol: Optional[str],
    gene_pmids: set[str],
) -> tuple[str, str]:
    """Classify article into variant_direct, gene_associated, or general_background."""
    haystack = " ".join([
        meta.get("title") or "",
        meta.get("abstract") or "",
    ]).lower()

    # Check direct variant linkage or textual match
    if pmid in direct_pmids:
        return "variant_direct", "Linked to this specific variant via ClinVar / dbSNP / rsID query"
    for tok in variant_tokens:
        t = tok.strip().lower()
        if len(t) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", haystack):
            return "variant_direct", f"Mentions variant identifier '{tok}' in title/abstract"

    if gene_symbol:
        g_low = gene_symbol.lower()
        gene_in_text = bool(re.search(rf"(?<![a-z0-9]){re.escape(g_low)}(?![a-z0-9])", haystack))
        if pmid in gene_pmids and gene_in_text:
            return "gene_associated", f"Focuses on gene {gene_symbol} in title/abstract"
        if gene_in_text:
            return "gene_associated", f"Mentions gene {gene_symbol} in title/abstract"

    return "general_background", "Broad or secondary PubMed match (neither direct variant nor primary gene focus confirmed in title/abstract)"


def search_pubmed_literature(
    *,
    gene_symbol: Optional[str] = None,
    variant_id: Optional[str] = None,
    rsids: Optional[list[str]] = None,
    known_pmids: Optional[list[str]] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    sort: str = "relevance",
    max_results: int = 12,
    force_refresh: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """
    Full Scientific Literature Discovery query against NCBI PubMed E-utilities
    (esearch + efetch XML) with year & relevance filtering and scope classification.
    """
    gene = (gene_symbol or "").strip().upper() or None
    var_str = (variant_id or "").strip() or None
    rsid_list = [r.strip() for r in (rsids or []) if r and r.strip()]
    if var_str and var_str.lower().startswith("rs") and var_str not in rsid_list:
        rsid_list.insert(0, var_str)
    known_list = [str(p).strip() for p in (known_pmids or []) if str(p).strip().isdigit()]

    sort_clean = "pub_date" if str(sort).lower() in ("pub_date", "date", "newest") else "relevance"
    max_n = max(1, min(int(max_results or 12), 25))
    y_from = int(year_from) if year_from else None
    y_to = int(year_to) if year_to else None

    if not gene and not var_str and not rsid_list and not known_list:
        return {
            "service": "ncbi_pubmed",
            "status": "not_found",
            "source_version": "NCBI PubMed E-utilities (esearch + efetch XML)",
            "retrieved_at_utc": utc_now_iso(),
            "query_used": None,
            "articles": [],
            "counts_by_scope": {"variant_direct": 0, "gene_associated": 0, "general_background": 0},
            "disclaimer": LITERATURE_DISCLAIMER,
            "note": "Provide a gene symbol, variant identifier, rsID, or PubMed ID to search.",
            "cached": False,
        }

    cache_key = (
        f"v2|g={gene or ''}|v={var_str or ''}|rs={','.join(sorted(rsid_list[:3]))}"
        f"|pm={','.join(sorted(known_list[:6]))}|yf={y_from or ''}|yt={y_to or ''}"
        f"|s={sort_clean}|n={max_n}"
    )
    if not force_refresh:
        cached = get_cached("ncbi_pubmed", cache_key, assembly="GRCh38")
        if cached is not None:
            return cached

    date_qs = ""
    if y_from or y_to:
        d_lo = f"{y_from or 1900}/01/01"
        d_hi = f"{y_to or 2100}/12/31"
        date_qs = f"&datetype=pdat&mindate={urllib.parse.quote(d_lo)}&maxdate={urllib.parse.quote(d_hi)}"

    try:
        direct_pmids_ordered: list[str] = []
        direct_pmid_set: set[str] = set()
        gene_pmids_ordered: list[str] = []
        gene_pmid_set: set[str] = set()
        bg_pmids_ordered: list[str] = []
        query_parts: list[str] = []

        # Tier 1: Direct variant identifiers (rsIDs, non-rsID HGVS/protein variant token, known ClinVar PMIDs)
        direct_terms: list[str] = [f'"{r}"[All Fields]' for r in rsid_list[:2]]
        if var_str and not var_str.lower().startswith("rs"):
            # Only search PubMed directly with concise HGVS / variant names (skip long chr:pos:ref>alt if gene exists)
            if gene and not re.match(r"^(?:chr)?[\dXYMT]+:\d+", var_str, re.I):
                direct_terms.append(f'("{gene}"[Gene Name] AND "{var_str}"[Title/Abstract])')
            elif not re.match(r"^(?:chr)?[\dXYMT]+:\d+", var_str, re.I):
                direct_terms.append(f'"{var_str}"[Title/Abstract]')
            else:
                direct_terms.append(f'"{var_str}"[All Fields]')

        if direct_terms:
            d_q = " OR ".join(direct_terms)
            query_parts.append(f"Variant ({', '.join(rsid_list[:2] or ([var_str] if var_str else []))})")
            es = _http_json(
                f"{EUTILS}/esearch.fcgi?db=pubmed&term={urllib.parse.quote(d_q)}"
                f"&retmode=json&retmax={max_n}&sort={sort_clean}{date_qs}",
                timeout=timeout,
            )
            for p in es.get("esearchresult", {}).get("idlist", []):
                if p not in direct_pmid_set:
                    direct_pmid_set.add(p)
                    direct_pmids_ordered.append(p)

        for p in known_list:
            if not (y_from or y_to) and p not in direct_pmid_set:
                direct_pmid_set.add(p)
                direct_pmids_ordered.append(p)

        # Tier 2: Gene-associated variant/clinical/functional studies
        remaining = max_n - len(direct_pmids_ordered)
        if gene and remaining > 0:
            g_q = (
                f'"{gene}"[Gene Name] AND '
                "(variant[Title/Abstract] OR mutation[Title/Abstract] OR pathogenic[Title/Abstract] "
                "OR clinical[Title/Abstract] OR functional[Title/Abstract])"
            )
            query_parts.append(f"Gene {gene}")
            es_g = _http_json(
                f"{EUTILS}/esearch.fcgi?db=pubmed&term={urllib.parse.quote(g_q)}"
                f"&retmode=json&retmax={max_n}&sort={sort_clean}{date_qs}",
                timeout=timeout,
            )
            for p in es_g.get("esearchresult", {}).get("idlist", []):
                if p not in direct_pmid_set and p not in gene_pmid_set:
                    gene_pmid_set.add(p)
                    gene_pmids_ordered.append(p)

        # Tier 3: General background gene literature if still short on results
        total_so_far = len(direct_pmids_ordered) + len(gene_pmids_ordered)
        if gene and total_so_far < min(4, max_n):
            bg_q = f'"{gene}"[Gene Name]'
            if "Gene" not in " ".join(query_parts):
                query_parts.append(f"Background {gene}")
            es_bg = _http_json(
                f"{EUTILS}/esearch.fcgi?db=pubmed&term={urllib.parse.quote(bg_q)}"
                f"&retmode=json&retmax={max_n}&sort={sort_clean}{date_qs}",
                timeout=timeout,
            )
            for p in es_bg.get("esearchresult", {}).get("idlist", []):
                if p not in direct_pmid_set and p not in gene_pmid_set and p not in bg_pmids_ordered:
                    bg_pmids_ordered.append(p)

        ordered_pmids = (direct_pmids_ordered + gene_pmids_ordered + bg_pmids_ordered)[:max_n]
        query_desc = " + ".join(query_parts)
        if y_from or y_to:
            query_desc += f" [{y_from or '*'}–{y_to or '*'}]"

        if not ordered_pmids:
            res = {
                "service": "ncbi_pubmed",
                "status": "not_found",
                "source_version": "NCBI PubMed E-utilities (esearch + efetch XML)",
                "retrieved_at_utc": utc_now_iso(),
                "query_used": query_desc or None,
                "articles": [],
                "counts_by_scope": {"variant_direct": 0, "gene_associated": 0, "general_background": 0},
                "disclaimer": LITERATURE_DISCLAIMER,
                "note": "No matching PubMed publications were returned for these filters.",
            }
            return put_cached("ncbi_pubmed", cache_key, res, assembly="GRCh38")

        # Fetch full XML metadata + abstracts in a single HTTP request
        ef_url = f"{EUTILS}/efetch.fcgi?db=pubmed&id={','.join(ordered_pmids)}&retmode=xml"
        parsed_map = _parse_efetch_xml(_http_bytes(ef_url, timeout=timeout))

        variant_tokens = list(rsid_list)
        if var_str and var_str not in variant_tokens:
            variant_tokens.append(var_str)

        articles: list[dict[str, Any]] = []
        counts = {"variant_direct": 0, "gene_associated": 0, "general_background": 0}
        for pid in ordered_pmids:
            meta = parsed_map.get(pid)
            if not meta:
                continue
            # Filter known_pmids that bypassed esearch's mindate/maxdate filter;
            # keep esearch hits directly (ePub dates can differ from upcoming print issue year).
            if pid in known_list and pid not in direct_pmid_set:
                if y_from and meta.get("pubyear") and meta["pubyear"] < y_from:
                    continue
                if y_to and meta.get("pubyear") and meta["pubyear"] > y_to:
                    continue
            scope, match_reason = _classify_article_scope(
                meta,
                pmid=pid,
                direct_pmids=direct_pmid_set,
                variant_tokens=variant_tokens,
                gene_symbol=gene,
                gene_pmids=gene_pmid_set,
            )
            counts[scope] += 1
            articles.append({
                **meta,
                "evidence_scope": scope,
                "evidence_scope_label": SCOPE_LABELS[scope],
                "match_reason": match_reason,
            })

        # Keep chronological sort intact when user chose newest first
        if sort_clean == "pub_date":
            articles.sort(key=lambda a: (a.get("pubyear") or 0, int(a["pmid"]) if a["pmid"].isdigit() else 0), reverse=True)

        res = {
            "service": "ncbi_pubmed",
            "status": "ok" if articles else "not_found",
            "source_version": "NCBI PubMed E-utilities (esearch + efetch XML)",
            "retrieved_at_utc": utc_now_iso(),
            "query_used": query_desc,
            "articles": articles,
            "counts_by_scope": counts,
            "disclaimer": LITERATURE_DISCLAIMER,
        }
        return put_cached("ncbi_pubmed", cache_key, res, assembly="GRCh38")
    except Exception as exc:                          # noqa: BLE001
        return {
            "service": "ncbi_pubmed",
            "status": "unavailable",
            "error": f"NCBI PubMed API unavailable ({type(exc).__name__}: {exc})",
            "source_version": "NCBI PubMed E-utilities (esearch + efetch XML)",
            "retrieved_at_utc": utc_now_iso(),
            "query_used": None,
            "articles": [],
            "counts_by_scope": {"variant_direct": 0, "gene_associated": 0, "general_background": 0},
            "disclaimer": LITERATURE_DISCLAIMER,
            "cached": False,
        }


def query_pubmed(
    gene_symbol: Optional[str] = None,
    rsids: Optional[list[str]] = None,
    known_pmids: Optional[list[str]] = None,
    max_results: int = 8,
    force_refresh: bool = False,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Convenience wrapper preserving orchestrator compatibility."""
    return search_pubmed_literature(
        gene_symbol=gene_symbol,
        rsids=rsids,
        known_pmids=known_pmids,
        max_results=max_results,
        force_refresh=force_refresh,
        timeout=timeout,
    )
