"""
Missing Evidence Discovery & Research Recommendation Engine.

Evaluates 8 evidence dimensions for any investigated GRCh38 variant:
  1. Gene annotation availability
  2. Transcript annotation availability
  3. VEP consequence availability
  4. ClinVar match availability
  5. ClinVar review status
  6. Population-frequency availability
  7. Functional evidence availability
  8. Scientific literature availability

Produces a structured Evidence Completeness Report and tailored Research
Recommendations based strictly on actually observed or missing evidence.
Never invents evidence, never makes unsupported disease predictions, and never
interprets missing evidence as benign or pathogenic.
"""

from __future__ import annotations

import urllib.parse
from typing import Any, Optional


AVAILABILITY_LABELS: dict[str, str] = {
    "available": "Available",
    "partial": "Partial",
    "unavailable": "Unavailable",
    "not_searched": "Not searched",
    "unsupported": "Unsupported",
}


def _ensembl_region_url(chrom: str, pos: int) -> str:
    lo, hi = max(1, pos - 500), pos + 500
    return f"https://www.ensembl.org/Homo_sapiens/Location/View?r={urllib.parse.quote(f'{chrom}:{lo}-{hi}')}"


def _ucsc_region_url(chrom: str, pos: int) -> str:
    lo, hi = max(1, pos - 500), pos + 500
    return f"https://genome.ucsc.edu/cgi-bin/hgTracks?db=hg38&position={urllib.parse.quote(f'chr{chrom}:{lo}-{hi}')}"


def _clinvar_search_url(chrom: str, pos: int, gene: Optional[str] = None) -> str:
    if gene:
        term = f"{gene}[gene] AND {pos}[Base Position for Assembly GRCh38]"
    else:
        term = f"{chrom}[Chromosome] AND {pos}[Base Position for Assembly GRCh38]"
    return f"https://www.ncbi.nlm.nih.gov/clinvar/?term={urllib.parse.quote(term)}"


def _gnomad_variant_url(chrom: str, pos: int, ref: str, alt: str) -> str:
    return f"https://gnomad.broadinstitute.org/variant/{chrom}-{pos}-{ref}-{alt}?dataset=gnomad_r4"


def _gnomad_region_url(chrom: str, pos: int) -> str:
    lo, hi = max(1, pos - 20), pos + 20
    return f"https://gnomad.broadinstitute.org/region/{chrom}-{lo}-{hi}?dataset=gnomad_r4"


def _pubmed_search_url(gene: Optional[str], rsids: list[str], chrom: str, pos: int) -> str:
    if rsids:
        q = rsids[0]
    elif gene:
        q = f"{gene}[Gene Name] AND (variant OR mutation)"
    else:
        q = f"chr{chrom}:{pos}"
    return f"https://pubmed.ncbi.nlm.nih.gov/?term={urllib.parse.quote(q)}"


def _litvar_url(gene: Optional[str], rsids: list[str]) -> str:
    if rsids:
        return f"https://www.ncbi.nlm.nih.gov/research/litvar2/docsum?variant=litvar@{rsids[0]}"
    if gene:
        return f"https://www.ncbi.nlm.nih.gov/research/litvar2/?query={urllib.parse.quote(gene)}"
    return "https://www.ncbi.nlm.nih.gov/research/litvar2/"


def _item(
    *,
    key: str,
    label: str,
    state: str,
    summary: str,
    source_used: str,
    what_is_missing: Optional[str] = None,
    why_useful: Optional[str] = None,
    suggested_method: Optional[str] = None,
    target_database: Optional[str] = None,
    source_link: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "category": label,
        "availability_state": state,
        "availability_label": AVAILABILITY_LABELS.get(state, state),
        "is_complete": state == "available",
        "summary": summary,
        "source_used": source_used,
        "what_is_missing": what_is_missing,
        "why_useful": why_useful,
        "suggested_method": suggested_method,
        "target_database": target_database,
        "source_link": source_link,
    }


def evaluate_variant_completeness(ctx: dict[str, Any]) -> dict[str, Any]:
    """
    Evaluate the 8 evidence dimensions and build:
      - evidence_completeness_report
      - missing_evidence_details (structured 5-part explanations)
      - research_recommendations (prioritized next-step research actions)
    """
    chrom = str(ctx["chrom"])
    pos = int(ctx["pos"])
    ref = str(ctx["ref"])
    alt = str(ctx["alt"])
    fetch_external = bool(ctx.get("fetch_external", True))
    in_indigenomes = bool(ctx.get("in_indigenomes"))
    was_normalized = bool(ctx.get("was_normalized"))
    input_id = ctx.get("input_id")
    normalized_id = ctx.get("normalized_id")

    gene_symbol = ctx.get("gene_symbol")
    gene_id = ctx.get("gene_id")
    genomic_region = ctx.get("genomic_region")
    have_local_gene = bool(ctx.get("have_local_gene"))

    vep_status = ctx.get("vep_status") or ("skipped" if not fetch_external else "unavailable")
    vep_error = ctx.get("vep_error")
    transcript_id = ctx.get("transcript_id")
    n_transcripts = ctx.get("n_transcripts")
    have_local_vep = bool(ctx.get("have_local_vep"))

    vep_consequence = ctx.get("vep_consequence")
    vep_impact = ctx.get("vep_impact")
    sift_pred = ctx.get("sift_prediction")
    polyphen_pred = ctx.get("polyphen_prediction")

    have_local_clinvar = bool(ctx.get("have_local_clinvar"))
    clinvar_local = ctx.get("clinvar_local")
    clinvar_live = ctx.get("clinvar_live")
    clinvar_live_status = ctx.get("clinvar_live_status") or ("skipped" if not fetch_external else "unavailable")
    clinvar_live_error = ctx.get("clinvar_live_error")
    ext_coloc_clin = ctx.get("ext_coloc_clin") or []
    same_pos_cv = ctx.get("same_coordinate_other_alleles") or []
    same_pos_indigen = ctx.get("same_pos_other") or []

    ext_freqs = ctx.get("external_frequencies") or []
    gnomad_status = ctx.get("gnomad_status") or ("skipped" if not fetch_external else "unavailable")
    gnomad_error = ctx.get("gnomad_error")

    pubmed_status = ctx.get("pubmed_status") or ("skipped" if not fetch_external else "unavailable")
    pubmed_articles = ctx.get("pubmed_articles") or []
    pubmed_query = ctx.get("pubmed_query") or ""
    pubmed_error = ctx.get("pubmed_error")
    rsids: list[str] = list(ctx.get("rsids") or [])

    dimensions: list[dict[str, Any]] = []
    recs: list[dict[str, Any]] = []

    # 1. Gene annotation availability
    if gene_symbol or gene_id:
        src = "Local Ensembl GTF" if have_local_gene else "Live Ensembl REST API"
        dimensions.append(_item(
            key="gene_annotation",
            label="Gene Annotation Availability",
            state="available",
            summary=f"{gene_symbol or gene_id}{f' ({genomic_region})' if genomic_region else ''}",
            source_used=src,
            source_link=f"https://www.ensembl.org/Homo_sapiens/Gene/Summary?g={urllib.parse.quote(str(gene_id))}" if gene_id else _ensembl_region_url(chrom, pos),
        ))
    elif not fetch_external or vep_status == "unavailable":
        state = "not_searched"
        reason = vep_error or "Live Ensembl gene overlap query was disabled."
        dimensions.append(_item(
            key="gene_annotation",
            label="Gene Annotation Availability",
            state=state,
            summary=f"Not checked externally ({reason})",
            source_used="Unavailable locally; live lookup skipped/failed",
            what_is_missing="Overlapping GRCh38 gene symbol, Ensembl gene ID, and genic region context.",
            why_useful="Identifies whether the locus intersects a coding gene, non-coding RNA, or intergenic DNA so transcript and regulatory databases can be selected accurately.",
            suggested_method="Enable live Ensembl REST queries or inspect the GRCh38 region on the Ensembl Genome Browser.",
            target_database="Ensembl GRCh38 Genome Browser",
            source_link=_ensembl_region_url(chrom, pos),
        ))
        recs.append({
            "id": "REC_GENE_OVERLAP",
            "priority": "medium",
            "title": "Resolve overlapping gene and genomic region on Ensembl GRCh38",
            "based_on_category": "Gene Annotation Availability",
            "availability_state": state,
            "rationale": "Local GTF annotations only cover primary contigs for catalogued variants, and external Ensembl gene lookup was not completed.",
            "method_or_database": "Ensembl REST /overlap/region or Ensembl GRCh38 Browser",
            "source_link": _ensembl_region_url(chrom, pos),
        })
    else:
        dimensions.append(_item(
            key="gene_annotation",
            label="Gene Annotation Availability",
            state="unavailable",
            summary="No overlapping Ensembl GRCh38 gene recorded (intergenic or unannotated contig)",
            source_used="Checked local GTF + Live Ensembl REST",
            what_is_missing="No protein-coding or annotated non-coding gene intersects this exact GRCh38 coordinate.",
            why_useful="Intergenic variants lack transcript consequences but can still affect enhancers, CTCF sites, or promoters.",
            suggested_method="Inspect ENCODE candidate cis-Regulatory Elements (cCREs) and conservation tracks in UCSC Genome Browser (hg38).",
            target_database="UCSC Genome Browser / ENCODE cCREs (GRCh38)",
            source_link=_ucsc_region_url(chrom, pos),
        ))
        recs.append({
            "id": "REC_REGULATORY_INTERGENIC",
            "priority": "context",
            "title": "Inspect ENCODE regulatory tracks for intergenic locus",
            "based_on_category": "Gene Annotation Availability",
            "availability_state": "unavailable",
            "rationale": "No overlapping Ensembl gene model was found at this GRCh38 position.",
            "method_or_database": "UCSC Genome Browser (hg38) & ENCODE Registry of cCREs",
            "source_link": _ucsc_region_url(chrom, pos),
        })

    # 2. Transcript annotation availability
    if transcript_id:
        src = "Local precomputed VEP DB" if have_local_vep else "Live Ensembl VEP REST"
        tx_desc = f"{transcript_id}{f' ({n_transcripts} transcripts)' if n_transcripts else ''}"
        dimensions.append(_item(
            key="transcript_annotation",
            label="Transcript Annotation Availability",
            state="available",
            summary=tx_desc,
            source_used=src,
            source_link=f"https://www.ensembl.org/Homo_sapiens/Transcript/Summary?t={urllib.parse.quote(str(transcript_id))}",
        ))
    elif not fetch_external or vep_status == "unavailable":
        dimensions.append(_item(
            key="transcript_annotation",
            label="Transcript Annotation Availability",
            state="not_searched",
            summary="Transcript mapping not queried externally",
            source_used="Unavailable in local precomputed subset; live VEP skipped/failed",
            what_is_missing="Ensembl transcript IDs (ENST), biotype, canonical isoform marker, and exon/intron coordinates.",
            why_useful="Alternative splicing means the same variant can alter coding sequence in one transcript while falling in an intron of another.",
            suggested_method="Run Ensembl VEP REST or web interface with canonical & transcript numbering flags enabled.",
            target_database="Ensembl VEP (GRCh38)",
            source_link="https://www.ensembl.org/Homo_sapiens/Tools/VEP",
        ))
    else:
        dimensions.append(_item(
            key="transcript_annotation",
            label="Transcript Annotation Availability",
            state="unavailable",
            summary="No overlapping transcript in Ensembl GRCh38 VEP",
            source_used="Checked Live Ensembl VEP REST",
            what_is_missing="No transcript model overlaps this coordinate and alternate allele.",
            why_useful="Confirms the variant does not map onto an annotated Ensembl transcript (intergenic or unmapped contig).",
            suggested_method="Verify coordinate overlap against RefSeq / GENCODE tracks if studying a non-coding locus.",
            target_database="Ensembl / UCSC Genome Browser (GRCh38)",
            source_link=_ensembl_region_url(chrom, pos),
        ))

    # 3. VEP consequence availability
    if vep_consequence:
        src = "Local precomputed VEP DB" if have_local_vep else "Live Ensembl VEP REST"
        dimensions.append(_item(
            key="vep_consequence",
            label="VEP Consequence Availability",
            state="available",
            summary=f"{vep_consequence.replace('_', ' ')} ({vep_impact or 'unranked'})",
            source_used=src,
            source_link="https://www.ensembl.org/info/genome/variation/prediction/predicted_data.html",
        ))
    elif not fetch_external or vep_status == "unavailable":
        dimensions.append(_item(
            key="vep_consequence",
            label="VEP Consequence Availability",
            state="not_searched",
            summary=vep_error or "Not queried via live Ensembl VEP REST",
            source_used="Outside local 9,766-variant VEP subset; live VEP not available",
            what_is_missing="Sequence Ontology consequence classification and predicted protein/splice impact tier.",
            why_useful="Determines whether the allele causes stop-gain, frameshift, splice-site, missense, synonymous, or non-coding sequence alterations.",
            suggested_method="Retrieve transcript-level consequences using the Ensembl VEP REST API or Ensembl VEP Web Tool.",
            target_database="Ensembl Variant Effect Predictor (VEP)",
            source_link="https://www.ensembl.org/Homo_sapiens/Tools/VEP",
        ))
        recs.append({
            "id": "REC_RUN_VEP",
            "priority": "high",
            "title": "Retrieve transcript-level consequences using Ensembl VEP",
            "based_on_category": "VEP Consequence Availability",
            "availability_state": "not_searched",
            "rationale": "This variant is outside the precomputed local VEP subset and no live VEP consequence was retrieved.",
            "method_or_database": "Ensembl VEP REST API (GRCh38)",
            "source_link": "https://www.ensembl.org/Homo_sapiens/Tools/VEP",
        })
    else:
        dimensions.append(_item(
            key="vep_consequence",
            label="VEP Consequence Availability",
            state="unavailable",
            summary="No VEP consequence returned by Ensembl GRCh38",
            source_used="Live Ensembl VEP REST queried",
            what_is_missing="No transcript consequence call was emitted by Ensembl VEP for this locus/allele.",
            why_useful="Without a Sequence Ontology consequence, transcript-level impact remains undetermined.",
            suggested_method="Verify assembly coordinate and alleles using NCBI Sequence Viewer or Ensembl VEP Web Tool.",
            target_database="Ensembl VEP (GRCh38)",
            source_link=_ensembl_region_url(chrom, pos),
        ))
        recs.append({
            "id": "REC_VERIFY_COORDINATE_VEP",
            "priority": "medium",
            "title": "Verify genomic coordinates and transcript overlap in Ensembl",
            "based_on_category": "VEP Consequence Availability",
            "availability_state": "unavailable",
            "rationale": "Ensembl VEP returned no consequence call for this normalized allele.",
            "method_or_database": "Ensembl GRCh38 Region & VEP Tool",
            "source_link": _ensembl_region_url(chrom, pos),
        })

    # 4. ClinVar match availability
    exact_cv = clinvar_live or clinvar_local
    if exact_cv:
        clnsig = exact_cv.get("clinical_significance") or "Reported"
        vid_cv = exact_cv.get("variation_id")
        src = "Local ClinVar DB + Live NCBI ClinVar" if (clinvar_local and clinvar_live) else (
            "Live NCBI ClinVar (SPDI verified)" if clinvar_live else "Local ClinVar GRCh38 DB"
        )
        dimensions.append(_item(
            key="clinvar_match",
            label="ClinVar Match Availability",
            state="available",
            summary=f"Variation ID {vid_cv}: {clnsig}",
            source_used=src,
            source_link=exact_cv.get("source_link"),
        ))
    elif ext_coloc_clin or same_pos_cv:
        alt_notes = []
        if same_pos_cv:
            alt_notes.append(f"{len(same_pos_cv)} different allele(s) in ClinVar at chr{chrom}:{pos}")
        if ext_coloc_clin:
            alt_notes.append("Ensembl colocated ClinVar summary only (not SPDI-verified for exact ALT)")
        dimensions.append(_item(
            key="clinvar_match",
            label="ClinVar Match Availability",
            state="partial",
            summary="; ".join(alt_notes),
            source_used="Live ClinVar / Ensembl colocated position check",
            what_is_missing=f"An exact normalized allele ClinVar assertion for chr{chrom}:{pos}:{ref}>{alt}. ClinVar records exist at the coordinate for other alleles.",
            why_useful="Different alternate nucleotides at the same base or codon frequently have distinct biological effects; other-allele records cannot be assumed to apply.",
            suggested_method="Search ClinVar specifically with the normalized GRCh38 SPDI/HGVS allele to confirm whether submitters tested this exact change.",
            target_database="NCBI ClinVar",
            source_link=_clinvar_search_url(chrom, pos, gene_symbol),
        ))
        recs.append({
            "id": "REC_CLINVAR_EXACT_ALLELE",
            "priority": "high",
            "title": "Search ClinVar for an exact normalized allele match",
            "based_on_category": "ClinVar Match Availability",
            "availability_state": "partial",
            "rationale": "ClinVar lists submissions at this genomic coordinate for other alleles, but no SPDI-verified exact match for your ALT allele.",
            "method_or_database": "NCBI ClinVar (exact HGVS / SPDI allele query)",
            "source_link": _clinvar_search_url(chrom, pos, gene_symbol),
        })
    elif not fetch_external or clinvar_live_status in ("skipped", "unavailable"):
        dimensions.append(_item(
            key="clinvar_match",
            label="ClinVar Match Availability",
            state="not_searched",
            summary=clinvar_live_error or "Not queried live in NCBI ClinVar",
            source_used="Absent from local ClinVar snapshot; live NCBI ClinVar skipped/failed",
            what_is_missing="Up-to-date clinical variant assertion status from live NCBI ClinVar.",
            why_useful="ClinVar collects curated clinical laboratory interpretations and expert panel assertions that may have been added after our static local snapshot.",
            suggested_method="Search ClinVar directly (or enable live external queries) for an exact GRCh38 allele match.",
            target_database="NCBI ClinVar",
            source_link=_clinvar_search_url(chrom, pos, gene_symbol),
        ))
        recs.append({
            "id": "REC_CLINVAR_SEARCH",
            "priority": "high",
            "title": "Search ClinVar for an exact allele match",
            "based_on_category": "ClinVar Match Availability",
            "availability_state": "not_searched",
            "rationale": "No match exists in the local ClinVar snapshot and live NCBI ClinVar lookup was skipped or unreachable.",
            "method_or_database": "NCBI ClinVar E-utilities / Web Search",
            "source_link": _clinvar_search_url(chrom, pos, gene_symbol),
        })
    else:
        dimensions.append(_item(
            key="clinvar_match",
            label="ClinVar Match Availability",
            state="unavailable",
            summary="No exact normalized allele match in local or live NCBI ClinVar",
            source_used="Local ClinVar DB + Live NCBI ClinVar E-utilities",
            what_is_missing="No clinical submission exists in NCBI ClinVar for this exact normalized allele. Absence from ClinVar is NOT evidence of benignity.",
            why_useful="Uncatalogued variants lack clinical curation consensus and must be evaluated via population frequency, protein/splice predictions, and gene-disease validity.",
            suggested_method="Search ClinGen Evidence Repository, LOVD, or inspect gene-level ClinVar pathogenic spectrum to contextualize this locus.",
            target_database="NCBI ClinVar / ClinGen / LOVD",
            source_link=_clinvar_search_url(chrom, pos, gene_symbol),
        ))
        if vep_impact in ("HIGH", "MODERATE") or (genomic_region and "coding" in genomic_region.lower()):
            recs.append({
                "id": "REC_CLINVAR_CONTEXT",
                "priority": "high" if vep_impact == "HIGH" else "medium",
                "title": "Inspect ClinGen / LOVD & gene-level ClinVar assertions (no exact ClinVar match)",
                "based_on_category": "ClinVar Match Availability",
                "availability_state": "unavailable",
                "rationale": "Exact allele is absent from ClinVar; absence does not imply benignity, particularly in a coding or predicted-impact region.",
                "method_or_database": "ClinVar Gene View, ClinGen Evidence Repository, and LOVD",
                "source_link": _clinvar_search_url(chrom, pos, gene_symbol),
            })

    # 5. ClinVar review status
    if exact_cv:
        stars = exact_cv.get("review_stars")
        rev_text = exact_cv.get("review_status") or "Review status not specified"
        clnsig_l = str(exact_cv.get("clinical_significance") or "").lower()
        is_conflict = "conflict" in clnsig_l
        is_vus = "uncertain" in clnsig_l
        if stars is not None and stars >= 2 and not is_conflict:
            dimensions.append(_item(
                key="clinvar_review_status",
                label="ClinVar Review Status",
                state="available",
                summary=f"{stars}/4 stars ({rev_text})",
                source_used="NCBI ClinVar review criteria",
                source_link=exact_cv.get("source_link"),
            ))
        else:
            dimensions.append(_item(
                key="clinvar_review_status",
                label="ClinVar Review Status",
                state="partial",
                summary=f"{stars if stars is not None else '?'} / 4 stars — {rev_text}",
                source_used="NCBI ClinVar review criteria",
                what_is_missing=(
                    "Unresolved disagreement across submitters (Conflicting classifications)" if is_conflict
                    else "Multi-submitter consensus or Expert Panel review criteria (currently 0 or 1 star / single submitter)."
                ),
                why_useful="Low-star (0–1 star) or conflicting assertions have lower confidence and often reflect outdated submissions, differing populations, or missing functional proof.",
                suggested_method="Inspect individual submitter SCV evidence summaries and submission dates on NCBI ClinVar.",
                target_database="NCBI ClinVar Submitter Records",
                source_link=exact_cv.get("source_link"),
            ))
            recs.append({
                "id": "REC_CLINVAR_SUBMITTERS",
                "priority": "high" if (is_conflict or is_vus) else "medium",
                "title": (
                    "Resolve conflicting ClinVar submitter classifications" if is_conflict
                    else "Review individual ClinVar SCV submitter criteria (limited review stars)"
                ),
                "based_on_category": "ClinVar Review Status",
                "availability_state": "partial",
                "rationale": f"ClinVar record holds review status '{rev_text}' ({stars} star(s)), below multi-submitter/expert-panel consensus.",
                "method_or_database": "NCBI ClinVar Variation Page (Assertion Criteria & Dates)",
                "source_link": exact_cv.get("source_link"),
            })
    else:
        cv_rev_state = "not_searched" if (not fetch_external or clinvar_live_status in ("skipped", "unavailable")) else "unavailable"
        dimensions.append(_item(
            key="clinvar_review_status",
            label="ClinVar Review Status",
            state=cv_rev_state,
            summary="No ClinVar assertion review status available (no exact ClinVar match)",
            source_used="Depends on ClinVar exact match",
            what_is_missing="ClinVar star rating and submitter review status cannot be evaluated without a matched ClinVar variation record.",
            why_useful="Review status measures independent curation agreement (0 = no criteria provided, 3 = ClinGen Expert Panel, 4 = Practice Guideline).",
            suggested_method="First search ClinVar for an exact allele match; if novel, consult ClinGen gene curation guidelines.",
            target_database="NCBI ClinVar / ClinGen",
            source_link=_clinvar_search_url(chrom, pos, gene_symbol),
        ))

    # 6. Population-frequency availability
    if ext_freqs:
        has_sas = any("sas" in str(f.get("code", "")).lower() for f in ext_freqs)
        if has_sas:
            dimensions.append(_item(
                key="population_frequency",
                label="Population-Frequency Availability",
                state="available",
                summary=f"{len(ext_freqs)} external gnomAD v4 / 1000G frequency rows (includes South Asian SAS); IndiGen cohort AF unsupported in VCF",
                source_used="Live gnomAD v4 GraphQL / Ensembl 1000G",
                source_link=_gnomad_variant_url(chrom, pos, ref, alt),
            ))
        else:
            dimensions.append(_item(
                key="population_frequency",
                label="Population-Frequency Availability",
                state="partial",
                summary=f"{len(ext_freqs)} external frequency row(s) found, but South Asian (SAS) AF is absent; IndiGen cohort AF unsupported in VCF",
                source_used="Live gnomAD v4 GraphQL / Ensembl 1000G",
                what_is_missing="South Asian (SAS) ancestry-stratified allele frequency (plus IndiGen cohort AF, which is absent from the source IndiGenomes VCF).",
                why_useful="Ancestry-matched frequency distinguishes globally rare variants from variants common in South Asian cohorts.",
                suggested_method="Investigate South Asian population databases (GenomeAsia 100K, IndiGen portal) and gnomAD exome/genome coverage.",
                target_database="gnomAD v4 / GenomeAsia 100K / IndiGen",
                source_link=_gnomad_variant_url(chrom, pos, ref, alt),
            ))
            recs.append({
                "id": "REC_POPFREQ_SAS",
                "priority": "medium",
                "title": "Investigate South Asian (SAS) population-frequency resources",
                "based_on_category": "Population-Frequency Availability",
                "availability_state": "partial",
                "rationale": "External global allele frequencies were returned without a South Asian (SAS) subgroup estimate, and IndiGenomes VCF carries no AF.",
                "method_or_database": "gnomAD v4 SAS, GenomeAsia 100K, IndiGen Web Portal",
                "source_link": _gnomad_variant_url(chrom, pos, ref, alt),
            })
    elif not fetch_external or gnomad_status in ("skipped", "unavailable"):
        dimensions.append(_item(
            key="population_frequency",
            label="Population-Frequency Availability",
            state="not_searched",
            summary=gnomad_error or "External population frequencies (gnomAD v4 / 1000G) not queried; IndiGen cohort AF unsupported in VCF",
            source_used="IndiGenomes VCF carries no AF; external lookup skipped/failed",
            what_is_missing="Reference population allele frequencies from gnomAD v4 (including South Asian SAS) and 1000 Genomes.",
            why_useful="Allele frequency helps distinguish common benign polymorphisms from ultra-rare variants candidates.",
            suggested_method="Enable live external APIs or search gnomAD v4 (GRCh38) directly for this normalized allele.",
            target_database="gnomAD v4 (GRCh38) & 1000 Genomes Phase 3",
            source_link=_gnomad_variant_url(chrom, pos, ref, alt),
        ))
        recs.append({
            "id": "REC_POPFREQ_QUERY",
            "priority": "high",
            "title": "Investigate relevant population-frequency resources (gnomAD v4 & 1000G)",
            "based_on_category": "Population-Frequency Availability",
            "availability_state": "not_searched",
            "rationale": "IndiGenomes provides site presence only (no AF column), and external population frequency lookup was skipped or unreachable.",
            "method_or_database": "gnomAD v4 GraphQL (GRCh38), 1000 Genomes, GenomeAsia 100K",
            "source_link": _gnomad_variant_url(chrom, pos, ref, alt),
        })
    else:
        dimensions.append(_item(
            key="population_frequency",
            label="Population-Frequency Availability",
            state="unavailable",
            summary="No match in gnomAD v4 (GRCh38) or 1000 Genomes Phase 3; IndiGen cohort AF unsupported in VCF",
            source_used="Checked Live gnomAD v4 GraphQL + Ensembl 1000G",
            what_is_missing="Exact-allele frequency counts in gnomAD v4 and 1000 Genomes (and cohort AF is absent from IndiGenomes VCF).",
            why_useful="Absence from gnomAD can reflect true extreme rarity OR insufficient sequencing depth/low-complexity filtering at that locus.",
            suggested_method="Check gnomAD v4 regional coverage depth at this position and inspect TopMed Bravo / GenomeAsia 100K.",
            target_database="gnomAD v4 Coverage Track / TopMed Bravo / GenomeAsia 100K",
            source_link=_gnomad_region_url(chrom, pos),
        ))
        recs.append({
            "id": "REC_POPFREQ_COVERAGE",
            "priority": "medium",
            "title": "Check gnomAD v4 site coverage and South Asian cohorts (absent from gnomAD v4)",
            "based_on_category": "Population-Frequency Availability",
            "availability_state": "unavailable",
            "rationale": "Neither gnomAD v4 nor 1000 Genomes reported this exact normalized allele; verify read coverage before assuming true population absence.",
            "method_or_database": "gnomAD v4 Region Coverage & GenomeAsia 100K",
            "source_link": _gnomad_region_url(chrom, pos),
        })

    # 7. Functional evidence availability
    is_missense = bool(vep_consequence and "missense" in vep_consequence.lower())
    is_splice_or_lof = bool(
        vep_consequence and any(k in vep_consequence.lower() for k in ("splice", "frameshift", "stop_", "start_lost"))
    )
    if not vep_consequence:
        fn_state = "not_searched" if (not fetch_external or vep_status == "unavailable") else "unavailable"
        dimensions.append(_item(
            key="functional_evidence",
            label="Functional Evidence Availability",
            state=fn_state,
            summary="Computational predictors and experimental assays unavailable without VEP transcript mapping",
            source_used="Depends on VEP / transcript annotation",
            what_is_missing="Computational pathogenicity predictors (SIFT, PolyPhen-2, SpliceAI, REVEL) and experimental functional assays.",
            why_useful="Experimental and in-silico functional assessments illuminate protein stability, enzymatic function, or mRNA splicing changes without relying solely on clinical submissions.",
            suggested_method="First retrieve VEP transcript consequences, then consult MaveDB, SpliceAI, or CADD.",
            target_database="Ensembl VEP / MaveDB / SpliceAI",
            source_link="https://www.mavedb.org/",
        ))
    elif is_missense:
        have_sift = sift_pred is not None
        have_pp = polyphen_pred is not None
        if have_sift and have_pp:
            dimensions.append(_item(
                key="functional_evidence",
                label="Functional Evidence Availability",
                state="partial",
                summary=f"Computational missense predictions present (SIFT={sift_pred}, PolyPhen-2={polyphen_pred}); experimental functional assays not curated natively",
                source_used="VEP SIFT & PolyPhen-2 (computational only)",
                what_is_missing="Direct experimental functional evidence (e.g., multiplexed assays / MAVE scores, biochemical assays). Computational scores are NOT clinical proof.",
                why_useful="Experimental measurements test actual protein function in cells, whereas SIFT/PolyPhen-2 are sequence-conservation heuristics with known false-positive/negative rates.",
                suggested_method="Review published functional studies in MaveDB / PubMed and compare calibrated predictors (REVEL, AlphaMissense) where appropriate.",
                target_database="MaveDB / AlphaMissense / Published Functional Assays",
                source_link=f"https://www.mavedb.org/search/?q={urllib.parse.quote(gene_symbol)}" if gene_symbol else "https://www.mavedb.org/",
            ))
            if not exact_cv or "uncertain" in str(exact_cv.get("clinical_significance", "")).lower():
                recs.append({
                    "id": "REC_FUNCTIONAL_MISSENSE",
                    "priority": "medium",
                    "title": "Review published functional studies or MaveDB assays (do not rely on SIFT/PolyPhen alone)",
                    "based_on_category": "Functional Evidence Availability",
                    "availability_state": "partial",
                    "rationale": "Only computational missense predictions (SIFT/PolyPhen-2) are available here without reviewed benign/pathogenic ClinVar consensus.",
                    "method_or_database": "MaveDB & PubMed Functional Assays",
                    "source_link": f"https://www.mavedb.org/search/?q={urllib.parse.quote(gene_symbol)}" if gene_symbol else "https://www.mavedb.org/",
                })
        else:
            dimensions.append(_item(
                key="functional_evidence",
                label="Functional Evidence Availability",
                state="unavailable",
                summary="SIFT and/or PolyPhen-2 scores were not returned for this missense change; experimental assays absent",
                source_used="Local/Live VEP without complete SIFT/PolyPhen-2",
                what_is_missing="Missense computational predictions (SIFT/PolyPhen-2) and experimental functional assay measurements.",
                why_useful="Missing in-silico and experimental scores leave protein-level functional impact completely unassessed.",
                suggested_method="Query dbNSFP / REVEL / AlphaMissense or MaveDB functional datasets for this missense substitution.",
                target_database="MaveDB / dbNSFP / Ensembl VEP",
                source_link=f"https://www.mavedb.org/search/?q={urllib.parse.quote(gene_symbol)}" if gene_symbol else "https://www.mavedb.org/",
            ))
            recs.append({
                "id": "REC_FUNCTIONAL_MISSENSE_MISSING",
                "priority": "medium",
                "title": "Retrieve missense functional scores & review published functional studies",
                "based_on_category": "Functional Evidence Availability",
                "availability_state": "unavailable",
                "rationale": "Variant is missense, yet SIFT/PolyPhen-2 scores and experimental assays are unavailable.",
                "method_or_database": "MaveDB, AlphaMissense, REVEL / dbNSFP",
                "source_link": "https://www.mavedb.org/",
            })
    else:
        dimensions.append(_item(
            key="functional_evidence",
            label="Functional Evidence Availability",
            state="unsupported",
            summary=f"SIFT/PolyPhen-2 apply only to missense variants (not '{vep_consequence.replace('_', ' ')}'); experimental functional assays not curated natively",
            source_used="Algorithmic scope limitation + no local assay DB",
            what_is_missing="Variant-class-appropriate functional evidence (e.g., SpliceAI/MaxEntScan for splice effects, NMD/domain analysis for LoF, experimental assays).",
            why_useful="Non-missense consequences cannot be scored by SIFT or PolyPhen-2; splicing or RNA assays are needed to determine true molecular impact.",
            suggested_method=(
                "Evaluate splicing impact with SpliceAI Lookup and review RNA/protein functional studies." if is_splice_or_lof
                else "Inspect conservation (PhyloP/GERP), regulatory tracks, and SpliceAI for cryptic splice activation."
            ),
            target_database="SpliceAI Lookup / MaveDB / Published Functional Studies",
            source_link="https://spliceailookup.broadinstitute.org/",
        ))
        if is_splice_or_lof or vep_impact == "HIGH":
            recs.append({
                "id": "REC_FUNCTIONAL_LOF_SPLICE",
                "priority": "medium",
                "title": "Review published functional & splicing validation studies (SpliceAI / RNA assays)",
                "based_on_category": "Functional Evidence Availability",
                "availability_state": "unsupported",
                "rationale": f"SIFT/PolyPhen-2 do not score '{vep_consequence.replace('_', ' ')}' variants; experimental or splice-aware validation is needed.",
                "method_or_database": "SpliceAI Lookup (GRCh38) & PubMed Functional Studies",
                "source_link": "https://spliceailookup.broadinstitute.org/",
            })

    # 8. Scientific literature availability
    used_gene_fallback = "+ Gene" in pubmed_query or (pubmed_articles and not rsids and "Gene Name" in pubmed_query)
    if pubmed_articles and not used_gene_fallback:
        dimensions.append(_item(
            key="scientific_literature",
            label="Scientific Literature Availability",
            state="available",
            summary=f"{len(pubmed_articles)} PubMed publication(s) linked via variant/PMID/rsID query",
            source_used="Live NCBI PubMed E-utilities",
            source_link=pubmed_articles[0].get("url") or _pubmed_search_url(gene_symbol, rsids, chrom, pos),
        ))
    elif pubmed_articles and used_gene_fallback:
        dimensions.append(_item(
            key="scientific_literature",
            label="Scientific Literature Availability",
            state="partial",
            summary=f"{len(pubmed_articles)} gene-level PubMed publication(s) retrieved; direct variant-specific PMID links unavailable",
            source_used="Live NCBI PubMed E-utilities (gene query fallback)",
            what_is_missing="Direct variant-specific PubMed citations linked by rsID or ClinVar PMID.",
            why_useful="Gene-level papers establish gene-disease mechanism, whereas variant-specific literature confirms whether this exact allele has been observed in affected or control individuals.",
            suggested_method="Search PubMed or LitVar2 using HGVS cDNA/protein nomenclature or genomic position.",
            target_database="NCBI PubMed & LitVar2",
            source_link=_litvar_url(gene_symbol, rsids),
        ))
        recs.append({
            "id": "REC_PUBMED_VARIANT_SPECIFIC",
            "priority": "medium",
            "title": "Search PubMed / LitVar2 for variant-specific publications",
            "based_on_category": "Scientific Literature Availability",
            "availability_state": "partial",
            "rationale": "Only gene-level PubMed articles were matched; no direct variant-level PMID link was found via dbSNP/ClinVar.",
            "method_or_database": "NCBI LitVar2 & PubMed (HGVS nomenclature search)",
            "source_link": _litvar_url(gene_symbol, rsids),
        })
    elif not fetch_external or pubmed_status in ("skipped", "unavailable"):
        dimensions.append(_item(
            key="scientific_literature",
            label="Scientific Literature Availability",
            state="not_searched",
            summary=pubmed_error or "NCBI PubMed literature lookup skipped or unavailable",
            source_used="Live NCBI PubMed E-utilities skipped/failed",
            what_is_missing="Peer-reviewed variant and gene publications indexed in NCBI PubMed.",
            why_useful="Published case reports, cohort studies, and functional experiments often exist before annotations appear in ClinVar.",
            suggested_method="Enable live PubMed lookup or search NCBI PubMed / LitVar2 directly.",
            target_database="NCBI PubMed & LitVar2",
            source_link=_pubmed_search_url(gene_symbol, rsids, chrom, pos),
        ))
        recs.append({
            "id": "REC_PUBMED_SEARCH",
            "priority": "medium",
            "title": "Search PubMed for variant-specific and gene publications",
            "based_on_category": "Scientific Literature Availability",
            "availability_state": "not_searched",
            "rationale": "No PubMed search has been executed for this variant in the current query.",
            "method_or_database": "NCBI PubMed E-utilities / LitVar2",
            "source_link": _pubmed_search_url(gene_symbol, rsids, chrom, pos),
        })
    else:
        dimensions.append(_item(
            key="scientific_literature",
            label="Scientific Literature Availability",
            state="unavailable",
            summary="No matching PubMed articles returned",
            source_used="Checked Live NCBI PubMed E-utilities",
            what_is_missing="No PubMed publications matched automated rsID, ClinVar PMID, or gene-variant search queries.",
            why_useful="Indicates either a novel/unreported variant or literature indexed only under alternative gene symbols or legacy HGVS notation.",
            suggested_method="Search NCBI LitVar2 and Google Scholar using HGVS coding/protein changes and gene aliases.",
            target_database="NCBI LitVar2 / PubMed",
            source_link=_litvar_url(gene_symbol, rsids),
        ))
        recs.append({
            "id": "REC_PUBMED_MANUAL",
            "priority": "context",
            "title": "Search LitVar2 / PubMed using HGVS notation and gene aliases",
            "based_on_category": "Scientific Literature Availability",
            "availability_state": "unavailable",
            "rationale": "Automated NCBI PubMed queries returned zero publications for this variant.",
            "method_or_database": "NCBI LitVar2 & PubMed",
            "source_link": _litvar_url(gene_symbol, rsids),
        })

    # Additional data-driven contextual recommendations (allele representation / IndiGen)
    if was_normalized:
        recs.append({
            "id": "REC_NORMALIZATION_CHECK",
            "priority": "context",
            "title": "Use normalized parsimonious representation when querying external tools",
            "based_on_category": "Allele Representation",
            "availability_state": "partial",
            "rationale": f"User input ({input_id}) was trimmed/left-aligned to {normalized_id} to avoid false misses across databases.",
            "method_or_database": "Tan et al. (2015) VCF normalization / NCBI SPDI",
            "source_link": _gnomad_variant_url(chrom, pos, ref, alt),
        })
    elif same_pos_indigen:
        recs.append({
            "id": "REC_MULTIALLELIC_INDIGEN",
            "priority": "context",
            "title": "Compare co-occurring IndiGenomes alleles at this coordinate",
            "based_on_category": "Cohort Representation",
            "availability_state": "partial",
            "rationale": f"IndiGenomes holds {len(same_pos_indigen)} other alternate allele(s) at chr{chrom}:{pos}; ensure exact REF/ALT alignment.",
            "method_or_database": "IndiGenomes Catalogue Browser",
            "source_link": None,
        })

    if not in_indigenomes:
        recs.append({
            "id": "REC_NOT_IN_INDIGENOMES",
            "priority": "context",
            "title": "Note cohort absence in IndiGenomes (site not observed in Indian WGS catalogue)",
            "based_on_category": "IndiGenomes Catalogue",
            "availability_state": "unavailable",
            "rationale": "Exact normalized allele was not found in the 18M-variant IndiGenomes reference catalogue; absence here does not indicate clinical status.",
            "method_or_database": "GenomeAsia 100K / IndiGen Web Portal",
            "source_link": _gnomad_variant_url(chrom, pos, ref, alt),
        })

    counts = {
        "available": sum(1 for d in dimensions if d["availability_state"] == "available"),
        "partial": sum(1 for d in dimensions if d["availability_state"] == "partial"),
        "unavailable": sum(1 for d in dimensions if d["availability_state"] == "unavailable"),
        "not_searched": sum(1 for d in dimensions if d["availability_state"] == "not_searched"),
        "unsupported": sum(1 for d in dimensions if d["availability_state"] == "unsupported"),
    }
    total_dims = len(dimensions)
    # Completeness reflects evidence dimensions actually filled (available=1.0, partial=0.5)
    completeness_pct = round(100.0 * (counts["available"] + 0.5 * counts["partial"]) / total_dims, 1) if total_dims else 0.0

    # Sort recommendations: high -> medium -> context, preserving deterministic order
    order = {"high": 0, "medium": 1, "context": 2}
    recs.sort(key=lambda r: order.get(r["priority"], 3))

    missing_details = [d for d in dimensions if d["availability_state"] != "available"]

    return {
        "evidence_completeness_report": {
            "total_dimensions": total_dims,
            "counts": counts,
            "completeness_pct": completeness_pct,
            "completeness_note": (
                "Completeness percentage summarizes how many of the 8 evidence dimensions have "
                "available data (partial matches weighted 0.5). It measures evidence coverage only — "
                "it is NOT a pathogenicity score and does NOT imply a variant is harmful or benign."
            ),
            "dimensions": dimensions,
            "missing_evidence_categories": missing_details,
        },
        "research_recommendations": recs,
    }
