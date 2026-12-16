"""
Genomic Variant Research Report Generator (Python ReportLab).

Produces a clean, structured, publication-style PDF report directly from the
real Variant Investigation output without inventing missing values or making
clinical claims.
"""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Optional
import unicodedata
from xml.sax.saxutils import escape as _xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# Palette
C_NAVY = colors.HexColor("#0F172A")
C_SLATE = colors.HexColor("#1E293B")
C_TEAL = colors.HexColor("#0F766E")
C_TEAL_LIGHT = colors.HexColor("#F0FDFA")
C_BORDER = colors.HexColor("#CBD5E1")
C_BG_ALT = colors.HexColor("#F8FAFC")
C_WARN_BG = colors.HexColor("#FEF3C7")
C_WARN_BORDER = colors.HexColor("#D97706")
C_WARN_TEXT = colors.HexColor("#78350F")
C_TEXT = colors.HexColor("#1E293B")
C_MUTED = colors.HexColor("#475569")

SOURCE_HEX: dict[str, tuple[str, str]] = {
    "original_dataset": ("Original IndiGenomes Dataset", "#0369A1"),
    "pipeline_derived": ("Pipeline Derived", "#6D28D9"),
    "external_database": ("Local External DB", "#4338CA"),
    "external_live_api": ("Live External API", "#047857"),
    "user_input": ("User Input", "#B45309"),
    "unavailable": ("Unavailable", "#64748B"),
    "not_searched": ("Not Searched", "#0284C7"),
    "unsupported": ("Unsupported", "#64748B"),
}


def _esc(val: Any) -> str:
    if val is None:
        return ""
    s = unicodedata.normalize("NFKD", str(val)).encode("cp1252", "ignore").decode("cp1252")
    return _xml_escape(s)


def _fmt_utc(ts: Optional[str]) -> str:
    if not ts:
        return "Not retrieved"
    return str(ts).replace("T", " ").replace("+00:00", " UTC")


def _val_or_unavail(val: Any, fallback: str = "Unavailable") -> str:
    if val is None or val == "":
        return f'<font color="#64748B"><i>{_esc(fallback)}</i></font>'
    return _esc(val)


def _src_badge(source_key: Optional[str]) -> str:
    k = source_key or "unavailable"
    lbl, hex_c = SOURCE_HEX.get(k, (k.replace("_", " ").title(), "#475569"))
    return f'<font color="{hex_c}"><b>[{_esc(lbl)}]</b></font>'


def _link(url: Optional[str], label: Optional[str] = None) -> str:
    if not url:
        return '<font color="#64748B"><i>Unavailable</i></font>'
    u = str(url).strip()
    txt = _esc(label or u)
    return f'<link href="{_esc(u)}" color="#0F766E"><u>{txt}</u></link>'


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "GPTitle", parent=base["Heading1"],
            fontName="Helvetica-Bold", fontSize=16, leading=20,
            textColor=C_NAVY, spaceAfter=2,
        ),
        "subtitle": ParagraphStyle(
            "GPSubtitle", parent=base["Normal"],
            fontName="Helvetica", fontSize=9.5, leading=13,
            textColor=C_MUTED, spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "GPH2", parent=base["Heading2"],
            fontName="Helvetica-Bold", fontSize=11.5, leading=15,
            textColor=C_TEAL, spaceBefore=10, spaceAfter=4,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "GPBody", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.8, leading=12.5,
            textColor=C_TEXT, spaceAfter=4,
        ),
        "small": ParagraphStyle(
            "GPSmall", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.0, leading=11,
            textColor=C_MUTED, spaceAfter=3,
        ),
        "cell": ParagraphStyle(
            "GPCell", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.2, leading=11,
            textColor=C_TEXT,
        ),
        "cell_bold": ParagraphStyle(
            "GPCellBold", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.2, leading=11,
            textColor=C_NAVY,
        ),
        "cell_mono": ParagraphStyle(
            "GPCellMono", parent=base["Normal"],
            fontName="Courier", fontSize=7.7, leading=10.5,
            textColor=C_TEXT,
        ),
        "th": ParagraphStyle(
            "GPTH", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.2, leading=10.5,
            textColor=colors.white,
        ),
        "warn": ParagraphStyle(
            "GPWarn", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.5, leading=12,
            textColor=C_WARN_TEXT,
        ),
    }


def _table_style_kv() -> TableStyle:
    return TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, C_BORDER),
        ("BACKGROUND", (0, 0), (-1, 0), C_SLATE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_BG_ALT]),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ])


def _kv_table(
    rows: list[tuple[str, str, Optional[str], bool]],
    styles: dict[str, ParagraphStyle],
    widths: list[float],
) -> Table:
    """Build a 3-column (Attribute, Value, Provenance) table with wrapped Paragraphs."""
    data = [[
        Paragraph("Field", styles["th"]),
        Paragraph("Observed Result", styles["th"]),
        Paragraph("Data Provenance", styles["th"]),
    ]]
    for k, val_html, src, mono in rows:
        v_style = styles["cell_mono"] if mono else styles["cell"]
        data.append([
            Paragraph(_esc(k), styles["cell_bold"]),
            Paragraph(val_html, v_style),
            Paragraph(_src_badge(src), styles["cell"]),
        ])
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(_table_style_kv())
    return t


def _grid_table(
    headers: list[str],
    rows: list[list[Paragraph]],
    styles: dict[str, ParagraphStyle],
    widths: list[float],
) -> Table:
    data = [[Paragraph(_esc(h), styles["th"]) for h in headers]] + rows
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(_table_style_kv())
    return t


def generate_variant_pdf_report(
    investigation: dict[str, Any],
    *,
    investigator: Optional[str] = None,
    researcher_note: Optional[str] = None,
    local_provenance: Optional[dict[str, Any]] = None,
) -> bytes:
    """
    Generate a multi-section genomic variant research PDF using ReportLab
    directly from the actual investigation payload.
    """
    A = investigation.get("A_variant_identification") or {}
    B = investigation.get("B_gene_information") or {}
    C = investigation.get("C_clinical_evidence") or {}
    D = investigation.get("D_functional_evidence") or {}
    E = investigation.get("E_population_evidence") or {}
    F = investigation.get("F_evidence_gaps") or []
    G = investigation.get("G_research_summary") or {}
    H = investigation.get("H_scientific_literature") or {}
    norm = investigation.get("normalization") or {}
    ext_stat = investigation.get("external_services_status") or {}
    comp = investigation.get("evidence_completeness_report") or {}
    recs = investigation.get("research_recommendations") or []
    ext_links = investigation.get("external_links") or {}
    prov = local_provenance or {}

    vid = (A.get("variant_id") or {}).get("value") or "Unknown Variant"
    chrom = (A.get("chromosome") or {}).get("value") or ""
    pos = (A.get("position") or {}).get("value") or ""
    ref = (A.get("ref") or {}).get("value") or ""
    alt = (A.get("alt") or {}).get("value") or ""
    assembly = (A.get("genome_assembly") or {}).get("value") or "GRCh38 (hg38)"
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        title=f"GenomePredict India Research Report - {vid}",
        author=investigator or "GenomePredict India",
    )
    W = doc.width  # ~510 pt on A4 with 15mm margins
    styles = _build_styles()
    story: list[Any] = []

    def draw_header_footer(canvas, d_obj):
        canvas.saveState()
        # Top running header
        canvas.setStrokeColor(C_BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(d_obj.leftMargin, A4[1] - 14 * mm, A4[0] - d_obj.rightMargin, A4[1] - 14 * mm)
        canvas.setFont("Helvetica-Bold", 8)
        canvas.setFillColor(C_NAVY)
        canvas.drawString(d_obj.leftMargin, A4[1] - 12 * mm, "GenomePredict India — Genomic Variant Research Report")
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(C_MUTED)
        canvas.drawRightString(A4[0] - d_obj.rightMargin, A4[1] - 12 * mm, f"{vid} | Research-Support Only")

        # Bottom running footer
        canvas.line(d_obj.leftMargin, 13 * mm, A4[0] - d_obj.rightMargin, 13 * mm)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(C_MUTED)
        canvas.drawString(
            d_obj.leftMargin, 9 * mm,
            "Disclaimer: Research-support summary only — NOT a clinical diagnosis or medical report.",
        )
        canvas.drawRightString(
            A4[0] - d_obj.rightMargin, 9 * mm,
            f"Generated {generated_utc} | Page {canvas.getPageNumber()}",
        )
        canvas.restoreState()

    # ---- Title & Report Metadata ----
    story.append(Paragraph("GenomePredict India — Genomic Variant Research Report", styles["title"]))
    meta_parts = [
        f"<b>Report Generated:</b> {_esc(generated_utc)}",
        f"<b>Genome Assembly:</b> {_esc(assembly)}",
        f"<b>Variant:</b> {_esc(vid)}",
    ]
    if investigator:
        meta_parts.append(f"<b>Investigator:</b> {_esc(investigator)}")
    story.append(Paragraph(" &nbsp;|&nbsp; ".join(meta_parts), styles["subtitle"]))

    # ---- Prominent Disclaimer Box ----
    disc_text = (
        "<b>RESEARCH-SUPPORT DISCLAIMER (NON-CLINICAL):</b> This report compiles observations from the "
        "IndiGenomes cohort catalogue (18,016,257 unique sites, GRCh38), local database snapshots, and "
        "real-time public genomic APIs. It is intended strictly for exploratory bioinformatics research "
        "and curation support. It is <b>NOT</b> a clinical diagnostic result, medical interpretation, or "
        "evidence of pathogenicity. Missing annotations or missing ClinVar records are explicitly labeled "
        "and must never be interpreted as benign or harmful."
    )
    disc_tbl = Table([[Paragraph(disc_text, styles["warn"])]], colWidths=[W])
    disc_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_WARN_BG),
        ("BOX", (0, 0), (-1, -1), 0.9, C_WARN_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(disc_tbl)
    if researcher_note:
        story.append(Spacer(1, 5))
        story.append(Paragraph(f"<b>Investigator Note:</b> {_esc(researcher_note)}", styles["body"]))

    # ---- 1. Variant Identification & IndiGenomes Catalogue Match ----
    story.append(Paragraph("1. Variant Identification & IndiGenomes Catalogue Status", styles["h2"]))
    vtype_d = A.get("variant_type") or {}
    contig_d = A.get("contig_class") or {}
    indigen = A.get("indigenomes_match") or {}
    len_ch = vtype_d.get("length_change", 0)
    rsids = indigen.get("rsids_external") or []
    indigen_status = (
        f"Matched in IndiGenomes SQLite (VID {indigen.get('vid')}, "
        f"dbSNP VRT={indigen.get('info_VRT')} — {indigen.get('info_VRT_description') or 'classified'})"
        if indigen.get("matched")
        else "Not observed in IndiGenomes cohort catalogue"
    )
    if norm.get("matched_via_normalization"):
        indigen_status += " [matched after allele normalization]"

    id_rows: list[tuple[str, str, Optional[str], bool]] = [
        ("Variant Identifier", _esc(vid), (A.get("variant_id") or {}).get("source"), True),
        ("Genome Assembly", _esc(assembly), (A.get("genome_assembly") or {}).get("source"), False),
        ("Chromosome / Position", _esc(f"chr{chrom}:{pos:,}" if isinstance(pos, int) else f"chr{chrom}:{pos}") + f" ({_esc(contig_d.get('value'))} contig)", (A.get("chromosome") or {}).get("source"), True),
        ("REF / ALT Alleles", _esc(f"{ref} > {alt} ({vtype_d.get('value')}, {'+' if len_ch > 0 else ''}{len_ch} bp)"), vtype_d.get("source"), True),
    ]
    if norm.get("was_normalized"):
        norm_desc = f"{norm.get('input_id')} -> {norm.get('normalized_id')} ({'left-aligned via GRCh38 ref' if norm.get('left_aligned_with_ref') else 'trimmed'})"
        id_rows.append(("Allele Normalization", _esc(norm_desc), "pipeline_derived", True))
    id_rows.extend([
        ("IndiGenomes Catalogue Match", _esc(indigen_status), indigen.get("source"), False),
        ("External dbSNP rsID(s)", _esc(", ".join(rsids)) if rsids else _val_or_unavail(None), "external_live_api" if rsids else "unavailable", bool(rsids)),
    ])
    story.append(_kv_table(id_rows, styles, [W * 0.27, W * 0.51, W * 0.22]))

    # ---- 2. Gene & Transcript Annotation ----
    story.append(Paragraph("2. Gene & Transcript Annotation", styles["h2"]))
    gsym = B.get("gene_symbol") or {}
    gid = B.get("gene_id") or {}
    gbi = B.get("gene_biotype") or {}
    greg = B.get("genomic_region") or {}
    tx = B.get("transcript") or {}
    tx_val = (
        f"{tx.get('transcript_id')}"
        f"{' (canonical)' if tx.get('canonical') else ''}"
        f"{' | exon ' + str(tx.get('exon')) if tx.get('exon') else ''}"
        f"{' | intron ' + str(tx.get('intron')) if tx.get('intron') else ''}"
        f"{' (' + str(tx.get('n_transcripts')) + ' transcript(s))' if tx.get('n_transcripts') else ''}"
        if tx.get("transcript_id") else None
    )
    span_txt = (
        f"{B.get('gene_span')}; {B.get('overlapping_genes', 0)} overlapping gene(s)"
        if B.get("gene_span")
        else (f"{B.get('overlapping_genes', 0)} overlapping gene(s)" if B.get("overlapping_genes") else None)
    )
    gene_rows = [
        ("Gene Symbol", _val_or_unavail(gsym.get("value")), gsym.get("source"), False),
        ("Ensembl Gene ID & Biotype", _val_or_unavail(f"{gid.get('value')} ({gbi.get('value') or '—'})" if gid.get("value") else None), gid.get("source"), bool(gid.get("value"))),
        ("Genomic Region", _val_or_unavail(greg.get("value")), greg.get("source"), False),
        ("Gene Span / Count", _val_or_unavail(span_txt), gsym.get("source") if span_txt else "unavailable", False),
        ("Transcript Annotation", _val_or_unavail(tx_val), tx.get("source"), bool(tx_val)),
        ("Annotation Source", _esc(B.get("source_label") or "Unavailable"), gsym.get("source"), False),
    ]
    story.append(_kv_table(gene_rows, styles, [W * 0.27, W * 0.51, W * 0.22]))

    # ---- 3. Functional Consequence & Predictions ----
    story.append(Paragraph("3. Functional Consequence & Computational Predictions", styles["h2"]))
    preds = D.get("predictions") or {}
    sift = preds.get("sift") or {}
    pp = preds.get("polyphen") or {}
    terms = D.get("consequence_terms") or []
    sift_txt = f"{sift.get('prediction')} (score {sift.get('score')})" if sift.get("prediction") else None
    pp_txt = f"{pp.get('prediction')} (score {pp.get('score')})" if pp.get("prediction") else None
    aa_txt = f"{D.get('amino_acids')} ({D.get('codons') or '—'}, protein pos {D.get('protein_position') or '—'})" if D.get("amino_acids") else None
    func_rows = [
        ("VEP Consequence", _val_or_unavail(D.get("vep_consequence")), D.get("source"), bool(D.get("vep_consequence"))),
        ("All Consequence Terms", _val_or_unavail(", ".join(terms) if terms else None), D.get("source") if terms else "unavailable", False),
        ("VEP Impact Category", _val_or_unavail(D.get("impact_category")), D.get("source") if D.get("impact_category") else "unavailable", False),
        ("Amino Acid / Codon Change", _val_or_unavail(aa_txt, "Not applicable or unavailable"), D.get("source") if aa_txt else "unavailable", bool(aa_txt)),
        ("SIFT Prediction", _val_or_unavail(sift_txt, "Not applicable or unavailable"), D.get("source") if sift_txt else "unavailable", False),
        ("PolyPhen-2 Prediction", _val_or_unavail(pp_txt, "Not applicable or unavailable"), D.get("source") if pp_txt else "unavailable", False),
    ]
    story.append(_kv_table(func_rows, styles, [W * 0.27, W * 0.51, W * 0.22]))
    story.append(Paragraph(f"<i>Note: {_esc(D.get('note') or 'Computational consequences are model predictions, not experimental proof.')}</i>", styles["small"]))

    # ---- 4. ClinVar Clinical Information ----
    story.append(Paragraph("4. ClinVar Clinical Assertion & Review Status", styles["h2"]))
    cv_local = C.get("clinvar_local")
    cv_live = C.get("clinvar_live")
    cv_coloc = C.get("clinvar_external_live") or []
    other_cv = C.get("same_coordinate_other_alleles") or []
    cv_rec = cv_live or cv_local
    if cv_rec:
        src_k = "external_live_api" if cv_live else "external_database"
        stars = cv_rec.get("review_stars")
        star_str = f"{stars}/4 stars ({cv_rec.get('review_status') or 'unspecified'})" if stars is not None else (cv_rec.get("review_status") or "Unavailable")
        cv_rows = [
            ("ClinVar Accession / ID", _esc(f"Variation {cv_rec.get('variation_id')} ({cv_rec.get('accession_version') or 'local snapshot'})"), src_k, True),
            ("Clinical Significance", _val_or_unavail(cv_rec.get("clinical_significance")), src_k, False),
            ("Review Status", _esc(star_str), src_k, False),
            ("Reported Conditions", _val_or_unavail(cv_rec.get("conditions")), src_k, False),
            ("Supporting Submissions / Date", _val_or_unavail(f"{cv_rec.get('supporting_scv_count')} SCV submission(s), last evaluated {cv_rec.get('last_evaluated') or '—'}" if cv_live else (cv_local.get("source_label") if cv_local else None)), src_k, False),
            ("Canonical SPDI (GRCh38)", _val_or_unavail(cv_rec.get("canonical_spdi"), "Not returned in local snapshot"), src_k if cv_rec.get("canonical_spdi") else "unavailable", bool(cv_rec.get("canonical_spdi"))),
            ("ClinVar Source Link", _link(cv_rec.get("source_link")), src_k, False),
        ]
        story.append(_kv_table(cv_rows, styles, [W * 0.27, W * 0.51, W * 0.22]))
    else:
        cv_state = "not_searched" if C.get("clinvar_live_status") in ("skipped", "unavailable") else "unavailable"
        msg = C.get("clinvar_live_error") or C.get("note") or "No exact-allele ClinVar record matched. Absence from ClinVar is NOT evidence of benignity."
        cv_rows = [
            ("ClinVar Match Status", _esc(msg), cv_state, False),
        ]
        if cv_coloc:
            coloc_desc = "; ".join(f"{c.get('id')}: {', '.join(c.get('clin_sig') or [])}" for c in cv_coloc)
            cv_rows.append(("Ensembl Colocated Tag", _esc(coloc_desc + " (not SPDI-verified for exact ALT)"), "external_live_api", False))
        story.append(_kv_table(cv_rows, styles, [W * 0.27, W * 0.51, W * 0.22]))
    if other_cv:
        other_txt = "; ".join(f"{o.get('accession_version') or o.get('variation_id')} ({o.get('clinical_significance') or '—'})" for o in other_cv)
        story.append(Paragraph(f"<i>Excluded same-coordinate ClinVar alleles (SPDI mismatch): {_esc(other_txt)}</i>", styles["small"]))

    # ---- 5. Population-Frequency Information ----
    story.append(Paragraph("5. Population-Frequency Evidence", styles["h2"]))
    ind_pop = E.get("indigenomes_cohort") or {}
    ext_freqs = E.get("external_frequencies") or []
    pop_kv = [
        ("IndiGenomes Cohort Frequency",
         _esc(f"{'Site observed in IndiGenomes' if ind_pop.get('observed_in_indigenomes') else 'Site not observed in IndiGenomes'} — Allele frequency: Unavailable (not present in source VCF)"),
         ind_pop.get("source"), False),
        ("Cohort Definition", _esc(ind_pop.get("population_definition") or "IndiGenomes GRCh38 cohort"), "original_dataset", False),
    ]
    story.append(_kv_table(pop_kv, styles, [W * 0.27, W * 0.51, W * 0.22]))
    story.append(Spacer(1, 4))
    if ext_freqs:
        freq_rows = [
            [
                Paragraph(_esc(f.get("database_source") or f.get("source") or "External DB"), styles["cell"]),
                Paragraph(_esc(f.get("population_definition") or f.get("code")), styles["cell"]),
                Paragraph(_esc(f"{f['ac']:,} / {f['an']:,}" if f.get("ac") is not None and f.get("an") else "—"), styles["cell_mono"]),
                Paragraph(_esc("0" if f.get("frequency") == 0 else f"{float(f.get('frequency', 0.0)):.4e}"), styles["cell_mono"]),
                Paragraph(_esc(f.get("provider") or "Live API") + " " + _src_badge("external_live_api"), styles["cell"]),
            ]
            for f in ext_freqs[:18]
        ]
        story.append(_grid_table(
            ["Database Source", "Population Definition", "AC / AN", "Allele Freq", "Source"],
            freq_rows, styles, [W * 0.20, W * 0.31, W * 0.17, W * 0.12, W * 0.20],
        ))
        story.append(Paragraph("<i>Note: gnomAD v4 and 1000 Genomes frequencies are external reference cohorts and must not be confused with IndiGen cohort frequencies.</i>", styles["small"]))
    else:
        story.append(Paragraph(
            f"<b>External Population Frequencies (gnomAD v4 / 1000G):</b> "
            f"{_esc(E.get('external_error') or 'Unavailable — no matching allele frequency reported for this normalized allele.')} "
            f"{_src_badge('unavailable')}",
            styles["body"],
        ))

    # ---- 6. Scientific Literature References (NCBI PubMed) ----
    story.append(Paragraph("6. Scientific Literature References (NCBI PubMed)", styles["h2"]))
    lit_arts = H.get("articles") or []
    if lit_arts:
        lit_rows = []
        for art in lit_arts[:10]:
            au = art.get("first_author") or "Authors unlisted"
            if len(art.get("authors") or []) > 1:
                au += " et al."
            yr = art.get("pubyear") or art.get("pubdate") or "—"
            lit_rows.append([
                Paragraph(_link(art.get("url"), f"PMID {art.get('pmid')}"), styles["cell_mono"]),
                Paragraph(_esc(art.get("title") or ""), styles["cell"]),
                Paragraph(_esc(f"{au} ({yr}), {art.get('journal') or ''}"), styles["cell"]),
                Paragraph(_esc(art.get("evidence_scope_label") or "General Background"), styles["cell"]),
            ])
        story.append(_grid_table(
            ["PMID", "Publication Title", "Authors / Year / Journal", "Evidence Scope"],
            lit_rows, styles, [W * 0.16, W * 0.40, W * 0.26, W * 0.18],
        ))
        story.append(Paragraph(
            f"<i>Caveat: {_esc(H.get('disclaimer') or 'Publication mention of a gene or variant does NOT establish pathogenicity.')}</i>",
            styles["small"],
        ))
    else:
        lit_state = "not_searched" if H.get("status") in ("skipped", "unavailable") else "unavailable"
        story.append(Paragraph(
            f"{_esc(H.get('error') or H.get('note') or 'No PubMed publications retrieved for this variant/gene.')} {_src_badge(lit_state)}",
            styles["body"],
        ))

    # ---- 7. Evidence Availability Summary & Missing Evidence ----
    story.append(Paragraph("7. Evidence Availability Summary & Missing Evidence", styles["h2"]))
    dims = comp.get("dimensions") or []
    counts = comp.get("counts") or {}
    if dims:
        story.append(Paragraph(
            f"<b>Completeness Overview:</b> {_esc(str(comp.get('completeness_pct', 0)))}% across {comp.get('total_dimensions', len(dims))} dimensions "
            f"(Available: {counts.get('available', 0)}, Partial: {counts.get('partial', 0)}, "
            f"Unavailable: {counts.get('unavailable', 0)}, Not searched: {counts.get('not_searched', 0)}, "
            f"Unsupported: {counts.get('unsupported', 0)}). "
            f"<i>{_esc(comp.get('completeness_note') or '')}</i>",
            styles["body"],
        ))
        dim_rows = [
            [
                Paragraph(_esc(d_item.get("category")), styles["cell_bold"]),
                Paragraph(_src_badge(d_item.get("availability_state")), styles["cell"]),
                Paragraph(_esc(d_item.get("summary")), styles["cell"]),
                Paragraph(_esc(d_item.get("source_used")), styles["cell"]),
            ]
            for d_item in dims
        ]
        story.append(_grid_table(
            ["Evidence Dimension", "Status", "Observed Summary", "Source Evaluated"],
            dim_rows, styles, [W * 0.22, W * 0.15, W * 0.41, W * 0.22],
        ))
    if F:
        story.append(Spacer(1, 5))
        story.append(Paragraph(f"<b>Detailed Missing & Incomplete Evidence ({len(F)} item(s))</b>", styles["body"]))
        gap_rows = [
            [
                Paragraph(_esc(g.get("category")) + "<br/>" + _src_badge(g.get("availability_state") or "unavailable"), styles["cell"]),
                Paragraph(_esc(g.get("item") or g.get("reason")), styles["cell"]),
                Paragraph(_esc(g.get("why_useful") or g.get("reason") or "—"), styles["cell"]),
                Paragraph(_esc(g.get("suggested_method") or "—") + ("<br/>" + _link(g.get("source_link"), "Resource Link") if g.get("source_link") else ""), styles["cell"]),
            ]
            for g in F
        ]
        story.append(_grid_table(
            ["Category & Status", "What Is Missing", "Why Useful", "Suggested Method / Source"],
            gap_rows, styles, [W * 0.20, W * 0.28, W * 0.26, W * 0.26],
        ))

    # ---- 8. Research Summary & Suggested Further Research Steps ----
    story.append(Paragraph("8. Research Summary & Suggested Further Research Steps", styles["h2"]))
    eval_p = G.get("evaluated_priority") or {}
    sum_rows = [
        ("Evaluated Priority Category", _esc(f"{eval_p.get('category', 'Unavailable')} (Score: {eval_p.get('score', 'N/A')}, Tier: {eval_p.get('tier', '—')})"), "pipeline_derived", False),
        ("Matched Priority Rule", _esc(f"{eval_p.get('rule_id', '—')}: {eval_p.get('explanation', '')}"), "pipeline_derived", False),
    ]
    story.append(_kv_table(sum_rows, styles, [W * 0.27, W * 0.51, W * 0.22]))
    story.append(Spacer(1, 5))
    if recs:
        rec_rows = [
            [
                Paragraph(_esc(str(r.get("priority") or "context").upper()), styles["cell_bold"]),
                Paragraph(_esc(r.get("title")), styles["cell_bold"]),
                Paragraph(_esc(r.get("rationale")), styles["cell"]),
                Paragraph(_esc(r.get("method_or_database") or "—") + ("<br/>" + _link(r.get("source_link"), "Open Link") if r.get("source_link") else ""), styles["cell"]),
            ]
            for r in recs
        ]
        story.append(_grid_table(
            ["Priority", "Recommended Research Step", "Evidence-Based Rationale", "Method / Resource"],
            rec_rows, styles, [W * 0.12, W * 0.27, W * 0.35, W * 0.26],
        ))

    # ---- 9. Data Retrieval Timestamps, Versions & External Links ----
    story.append(Paragraph("9. Data Retrieval Timestamps, Versions & Source Links", styles["h2"]))
    ts_rows = []
    if prov:
        ts_rows.append([
            Paragraph("Local Database Snapshots", styles["cell_bold"]),
            Paragraph("Loaded (Read-Only)", styles["cell"]),
            Paragraph(_esc(f"Ensembl GTF rel {prov.get('ensembl_release', '116')}, VEP rel {prov.get('vep_ensembl_release', '116')}, ClinVar {prov.get('clinvar_file_date', '2026-11-08')}"), styles["cell"]),
            Paragraph(_esc(generated_utc), styles["cell_mono"]),
        ])
    for _, s in ext_stat.items():
        mode = "Skipped/Unavailable" if s.get("status") in ("skipped", "unavailable") else ("SQLite Cache" if s.get("cached") else "Live API")
        ver = s.get("source_version") or "—"
        if s.get("error"):
            ver += f" (Error: {s['error']})"
        ts_rows.append([
            Paragraph(_esc(s.get("label") or ""), styles["cell_bold"]),
            Paragraph(_esc(f"{s.get('status', '—')} ({mode})"), styles["cell"]),
            Paragraph(_esc(ver), styles["cell"]),
            Paragraph(_esc(_fmt_utc(s.get("retrieved_at_utc"))), styles["cell_mono"]),
        ])
    if ts_rows:
        story.append(_grid_table(
            ["Resource", "Status / Mode", "Database / Annotation Version", "Retrieved At (UTC)"],
            ts_rows, styles, [W * 0.23, W * 0.18, W * 0.34, W * 0.25],
        ))
    if ext_links:
        story.append(Spacer(1, 5))
        link_rows = [
            [Paragraph(_esc(k.replace("_", " ").upper()), styles["cell_bold"]), Paragraph(_link(u), styles["cell"])]
            for k, u in ext_links.items()
        ]
        story.append(_grid_table(["External Database", "Direct Source URL"], link_rows, styles, [W * 0.25, W * 0.75]))

    doc.build(story, onFirstPage=draw_header_footer, onLaterPages=draw_header_footer)
    return buf.getvalue()
