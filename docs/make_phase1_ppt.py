"""
Update the RVCE Experiential Learning Phase-I presentation so that it describes
what GenomePredict India actually implements.

The original deck is used as the base: its template, master, RVCE logo, footer,
team details and literature review are preserved untouched. Only the content of
the proposal slides is rewritten, one diagram slide is added to the Methodology
section, and three result slides are added before the Conclusion.

Every figure written into the deck was read from the project's generated result
files. Nothing is estimated.

Run from the project root:   python docs/make_phase1_ppt.py
"""

import copy
import os

from pptx import Presentation
from pptx.util import Pt, Inches, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(os.path.expanduser("~"), "Downloads",
                    "Experiential Learning Phase -1 Template - V Semester (1).pptx")
OUT = os.path.join(ROOT, "GenomePredict_India_Updated_Phase1.pptx")
DIAG = os.path.join(ROOT, "docs", "slide_diagrams")
SHOT = os.path.join(ROOT, "docs", "screenshots")

NAVY = RGBColor(0x1F, 0x38, 0x64)
RED = RGBColor(0xC0, 0x00, 0x00)
INK = RGBColor(0x1B, 0x2A, 0x3A)

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)


# ---------------------------------------------------------------- helpers

def set_para(par, text, size=None, bold=None, color=None):
    """Replace a paragraph's text, keeping the first run's formatting."""
    runs = par.runs
    if not runs:
        r = par.add_run()
        runs = [r]
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)
    f = runs[0].font
    if size is not None:
        f.size = Pt(size)
    if bold is not None:
        f.bold = bold
    if color is not None:
        f.color.rgb = color
    return runs[0]


def fill_text_frame(tf, items, size=None, lead_size=None):
    """
    items: list of strings. The first keeps the paragraph-0 style of the
    template (the non-bulleted lead paragraph); the rest reuse the style of
    paragraph 1 (the bulleted style).
    """
    paras = list(tf.paragraphs)
    if len(paras) < 2:
        raise ValueError("template text frame needs at least two paragraphs")

    lead_p = paras[0]
    bullet_tmpl = copy.deepcopy(paras[1]._p)

    # drop every paragraph after the first
    for p in paras[1:]:
        p._p.getparent().remove(p._p)

    set_para(lead_p, items[0], lead_size or size)

    body = lead_p._p.getparent()
    from pptx.text.text import _Paragraph
    for text in items[1:]:
        new_p = copy.deepcopy(bullet_tmpl)
        body.append(new_p)
        set_para(_Paragraph(new_p, tf), text, size)


def set_lines(tf, lines, size=None):
    """Fill a text frame where every line uses the paragraph-1 (bullet) style."""
    paras = list(tf.paragraphs)
    tmpl = copy.deepcopy(paras[min(1, len(paras) - 1)]._p)
    for p in paras[1:]:
        p._p.getparent().remove(p._p)
    from pptx.text.text import _Paragraph
    set_para(paras[0], lines[0], size)
    body = paras[0]._p.getparent()
    for text in lines[1:]:
        new_p = copy.deepcopy(tmpl)
        body.append(new_p)
        set_para(_Paragraph(new_p, tf), text, size)


def title_box(slide):
    """The red Bookman Old Style heading, which is a plain text box."""
    for sh in slide.shapes:
        if sh.has_text_frame:
            for r in sh.text_frame.paragraphs[0].runs:
                if r.font.name == "Bookman Old Style" and r.font.size \
                        and r.font.size.pt >= 30:
                    return sh
    return None


def body_ph(slide):
    """The large content placeholder."""
    best, area = None, 0
    for sh in slide.shapes:
        if sh.has_text_frame and sh.height and sh.width:
            a = sh.width * sh.height
            if a > area and sh.top > Inches(0.9):
                best, area = sh, a
    return best


def dup_slide(prs, src):
    """Copy a slide (text and tables only) to the end of the deck."""
    dest = prs.slides.add_slide(src.slide_layout)
    for shp in list(dest.shapes):
        shp._element.getparent().remove(shp._element)
    for shp in src.shapes:
        if shp.shape_type == 13:          # PICTURE - its rel is not copied
            continue
        dest.shapes._spTree.append(copy.deepcopy(shp._element))
    return dest


def reorder(prs, order):
    """order: list of 0-based indices of the CURRENT slide list, in new order."""
    sldIdLst = prs.slides._sldIdLst
    ids = list(sldIdLst)
    for i in ids:
        sldIdLst.remove(i)
    for idx in order:
        sldIdLst.append(ids[idx])


def picture_size(path, max_w, max_h):
    import struct
    data = open(path, "rb").read()
    if path.lower().endswith(".png"):
        w, h = struct.unpack(">II", data[16:24])
    else:
        i, w, h = 2, None, None
        while i < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            m = data[i + 1]
            if m in (0xC0, 0xC1, 0xC2, 0xC3):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                break
            if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    scale = min(max_w / w, max_h / h)
    return int(w * scale), int(h * scale)


def add_picture(slide, path, left, top, max_w, max_h, centre_in=None):
    w, h = picture_size(path, max_w, max_h)
    if centre_in is not None:
        left = centre_in[0] + (centre_in[1] - w) // 2
    return slide.shapes.add_picture(path, left, top, width=w, height=h)


def textbox(slide, x, y, w, h, lines, size=14, bold_first=False,
            color=INK, font="Times New Roman", space=6):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    for i, ln in enumerate(lines):
        par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        bold = ln.startswith("**")
        txt = ln.replace("**", "")
        r = par.add_run()
        r.text = txt
        r.font.size = Pt(size)
        r.font.name = font
        r.font.bold = bold or (bold_first and i == 0)
        r.font.color.rgb = NAVY if bold else color
        par.space_after = Pt(space)
    return tb


def caption(slide, x, y, w, text, size=11):
    tb = slide.shapes.add_textbox(x, y, w, Inches(0.42))
    tf = tb.text_frame
    tf.word_wrap = True
    par = tf.paragraphs[0]
    par.alignment = PP_ALIGN.CENTER
    r = par.add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.name = "Times New Roman"
    r.font.italic = True
    r.font.color.rgb = RGBColor(0x55, 0x66, 0x7C)
    return tb


def subtitle(slide, text):
    """The navy sub-heading the template uses under the red section title."""
    tb = slide.shapes.add_textbox(Inches(0.45), Inches(1.06),
                                  Inches(12.4), Inches(0.55))
    par = tb.text_frame.paragraphs[0]
    r = par.add_run()
    r.text = text
    r.font.size = Pt(26)
    r.font.name = "Bookman Old Style"
    r.font.color.rgb = NAVY
    return tb


# ---------------------------------------------------------------- content

prs = Presentation(BASE)
S = prs.slides

# ---- 1. title ------------------------------------------------------------
sl = S[0]
for sh in sl.shapes:
    if sh.has_text_frame and "AI/ML Based Genomic Prediction" in sh.text_frame.text:
        for par in sh.text_frame.paragraphs:
            if "AI/ML Based Genomic Prediction" in par.text:
                set_para(par,
                         "GenomePredict India — AI/ML Based Genomic Variant "
                         "Analysis, Annotation and Research Prioritisation", 30)

# ---- 3. outline ----------------------------------------------------------
sl = S[2]
ph = [sh for sh in sl.shapes
      if sh.has_text_frame and sh.text_frame.text.startswith("Introduction")][0]
set_lines(ph.text_frame, [
    "Introduction", "Literature Review", "Problem Definition", "Objectives",
    "Methodology", "System Architecture and Processing Pipeline",
    "Outcomes Achieved", "Timeline of the project",
    "Results and Observations", "Conclusion", "References",
], size=24)

# ---- 4. introduction -----------------------------------------------------
sl = S[3]
fill_text_frame(body_ph(sl).text_frame, [
    "GenomePredict India is a completed, working system built on the IndiGenomes "
    "variant catalogue — whole-genome variants discovered in Indian populations "
    "by the IndiGen programme at CSIR–IGIB. All 18,016,257 variant records have "
    "been processed, annotated, prioritised and published through a 12-page web "
    "dashboard.",
    "Genomic Variations: 18,016,257 variant sites classified from the source VCF "
    "— 16,079,000 SNVs, 953,017 insertions and 984,240 deletions.",
    "Functional Context: 17,125,998 variants annotated with gene and genomic "
    "region; 17,063 matched to NCBI ClinVar and 9,766 to Ensembl VEP.",
    "Evidence-Based Prioritisation: a transparent 15-rule engine assigns a "
    "research-priority category to every variant, with the deciding rule shown.",
    "AI/ML Experiment: five model families tested against two baselines under "
    "gene-grouped splits, with the measured outcome reported as it was found.",
    "Scope: the dataset is a cohort-level catalogue with no individual genotypes "
    "or phenotypes, so no cognitive-trait prediction is claimed.",
], size=16, lead_size=16)

# ---- 6. problem definition ----------------------------------------------
sl = S[5]
fill_text_frame(body_ph(sl).text_frame, [
    "Genomic catalogues hold millions of variants, but almost none of them carry "
    "an assessment of what they do. The problem addressed here is how to organise "
    "18 million Indian-population variants and decide, from the evidence actually "
    "available, which of them merit further study.",
    "Clear Problem Statement: build a reproducible system that processes, "
    "annotates and prioritises whole-genome variant data, and reports exactly "
    "what the evidence does and does not support.",
    "Context of the Problem: only 17,063 of 18,016,257 variants (0.09%) carry a "
    "ClinVar assertion, so most of the catalogue has never been assessed by anyone.",
    "Significance: a transparent prioritisation layer turns an unmanageable "
    "catalogue into a ranked, auditable shortlist that a researcher can act on.",
    "Research Gap: existing resources rarely combine genomic processing, a DBMS "
    "layer, formal algorithmic analysis and a bias-aware ML evaluation in one "
    "interpretable framework.",
    "Data Constraint Measured: the IndiGenomes file has no FORMAT column, no "
    "sample columns and no phenotypes, so genotype–phenotype prediction is not "
    "possible with it.",
], size=16, lead_size=16)

# ---- 7. objectives -------------------------------------------------------
sl = S[6]
fill_text_frame(body_ph(sl).text_frame, [
    "The objectives were refined once the dataset's true structure had been "
    "measured. Each one below is implemented and verified by tests that were "
    "executed, not merely written.",
    "Genomic Data Processing: stream and classify every record of the IndiGenomes "
    "VCF — achieved for all 18,016,257 records in 206.6 seconds.",
    "Data Management: store and index the catalogue in SQLite — three databases "
    "of about 1.8 GB in total, queried read-only by the web application.",
    "TOC-Based Analysis: deterministic variant classification, a hand-written "
    "GTF scanner, and interval decomposition with a linear merge walk for gene "
    "overlap.",
    "Functional and Clinical Annotation: add gene, region, ClinVar and Ensembl "
    "VEP evidence, recording the provenance of every source used.",
    "Evidence-Based Prioritisation: assign a research-priority category to every "
    "variant using 15 ordered rules, exposing the rule and the evidence behind it.",
    "AI/ML Evaluation: test whether a trained model improves on a single rule, "
    "under leakage control and gene-grouped splitting.",
    "Delivery: publish the whole analysis through a working 12-page web dashboard "
    "that runs offline.",
], size=15, lead_size=15)

# ---- 8. methodology ------------------------------------------------------
sl = S[7]
fill_text_frame(body_ph(sl).text_frame, [
    "The implemented methodology is a five-stage offline pipeline followed by a "
    "read-only web application. Each stage writes its own files, and no stage "
    "overwrites the one before it.",
    "Stage 1 — VCF Processing: a single streaming pass over the gzip file; every "
    "REF/ALT pair classified; results written to variants.db.",
    "Stage 2 — Annotation: gene and region by interval overlap against Ensembl "
    "GTF 116; ClinVar matched on exact allele; VEP consequences fetched over REST.",
    "Stage 3 — Prioritisation: 15 ordered rules, first match wins, applied to all "
    "18,016,257 variants.",
    "Stage 4 — VEP Extension: consequence coverage of the labelled variants "
    "raised from 19.3% to 100% before any model was trained.",
    "Stage 5 — ML Experiment: five model families × three feature sets, evaluated "
    "against a majority baseline and a one-rule baseline.",
    "Verification: 198 automated tests — 105 system checks, 47 prioritisation "
    "tests and 46 machine-learning tests — all passing.",
], size=15, lead_size=15)

# ---- 9. tools and resources table ---------------------------------------
sl = S[8]
tbl = [sh for sh in sl.shapes if sh.has_table][0].table
rows = [
    ("Tool / Resource", "Purpose"),
    ("Python 3 (standard library)", "VCF parsing, annotation and prioritisation — run with python -I"),
    ("SQLite", "Three on-disk databases, ~1.8 GB, indexed and opened read-only"),
    ("Flask 3.1.3", "Back-end web framework — 25 JSON API endpoints + 2 static routes"),
    ("HTML / CSS / JavaScript", "12-page single-page dashboard, written by hand, no build step"),
    ("Chart.js (bundled locally)", "All charts; the site therefore runs with no internet connection"),
    ("Scikit-learn 1.7.2", "Logistic Regression, Random Forest, Gradient Boosting, Decision Tree, SVM"),
    ("NumPy, pandas, SciPy, joblib", "Feature matrices, evaluation metrics and model serialisation"),
    ("Ensembl GTF release 116", "Gene, exon and CDS intervals used for positional annotation"),
    ("NCBI ClinVar (GRCh38)", "Submitted clinical assertions, matched on the exact allele"),
    ("Ensembl VEP REST API", "Predicted consequence and impact, with SIFT and PolyPhen-2"),
]
while len(tbl.rows) < len(rows):
    tbl._tbl.append(copy.deepcopy(tbl.rows[len(tbl.rows) - 1]._tr))
while len(tbl.rows) > len(rows):
    tbl._tbl.remove(tbl.rows[len(tbl.rows) - 1]._tr)
for r, data in zip(tbl.rows, rows):
    for cell, text in zip(r.cells, data):
        set_para(cell.text_frame.paragraphs[0], text, 14)
        for extra in list(cell.text_frame.paragraphs)[1:]:
            extra._p.getparent().remove(extra._p)
for r in list(tbl.rows)[1:]:
    for cell in r.cells:
        for run in cell.text_frame.paragraphs[0].runs:
            run.font.bold = False

# ---- 10. methodology diagram (replaces the old picture) ------------------
sl = S[9]
for sh in list(sl.shapes):
    if sh.shape_type == 13:
        sh._element.getparent().remove(sh._element)
bp = body_ph(sl)
bp._element.getparent().remove(bp._element)
add_picture(sl, os.path.join(DIAG, "pipeline.png"), 0, Inches(1.25),
            Inches(12.3), Inches(5.35), centre_in=(0, int(SLIDE_W)))

# ---- 11. NEW: system architecture ---------------------------------------
# S[9]'s body placeholder was already removed above, so nothing to clear here.
arch = dup_slide(prs, S[9])
add_picture(arch, os.path.join(DIAG, "arch_overall.png"), 0, Inches(1.18),
            Inches(11.2), Inches(5.45), centre_in=(0, int(SLIDE_W)))

# ---- 12. proposed outcomes -> outcomes achieved --------------------------
sl = S[10]
set_para(title_box(sl).text_frame.paragraphs[0], "Outcomes Achieved")
fill_text_frame(body_ph(sl).text_frame, [
    "The system proposed in Phase-I has been built and verified. Every figure "
    "below was measured from the generated result files, not projected.",
    "Processing: 18,016,257 variants classified; Ti/Tv ratio 1.2255; the "
    "pipeline's own classification agrees exactly with the dbSNP VRT codes in "
    "the file.",
    "Annotation: 17,125,998 variants assigned a gene and region across 78,696 "
    "genes; 17,063 ClinVar matches; 9,766 VEP consequence calls.",
    "Prioritisation: 1,215 high, 160,965 moderate, 897,665 low and 16,956,412 "
    "insufficient-evidence variants, each traceable to the rule that classified it.",
    "Machine Learning: the best model beat a one-rule baseline by +0.0151 PR-AUC "
    "— not a meaningful improvement, and reported as a negative result.",
    "Interpretability: permutation importance is used in place of SHAP, which is "
    "not installed; vep_impact scores +0.7294 while every other feature is ≈ 0.",
    "Delivery: a 12-page dashboard served by Flask over 25 JSON endpoints, "
    "running entirely offline, with 198 automated tests passing.",
], size=15, lead_size=15)

# ---- 13. timeline --------------------------------------------------------
sl = S[11]
tbl = [sh for sh in sl.shapes if sh.has_table][0].table
timeline = [
    ("Phase", "Weeks", "Key Activities"),
    ("Initiation Phase", "Weeks 1–2",
     "Defined objectives and scope  ·  Measured the structure of the IndiGenomes "
     "file  ·  Established that it carries no individual genotypes — completed"),
    ("Planning Phase", "Weeks 3–4",
     "Selected the dataset, tools and database design  ·  Designed the five-stage "
     "pipeline and the rule-based prioritisation — completed"),
    ("Execution Phase", "Weeks 5–10",
     "Processed 18,016,257 variants  ·  Built the annotation, prioritisation and "
     "ML stages  ·  Built the Flask API and the 12-page dashboard — completed"),
    ("Closure Phase", "Weeks 11–13",
     "198 automated tests passing  ·  Website documentation produced  ·  "
     "Phase-I presentation and live demonstration prepared — in progress"),
]
for r, data in zip(tbl.rows, timeline):
    for cell, text in zip(r.cells, data):
        set_para(cell.text_frame.paragraphs[0], text, 14)
        for extra in list(cell.text_frame.paragraphs)[1:]:
            extra._p.getparent().remove(extra._p)
for r in list(tbl.rows)[1:]:
    for i, cell in enumerate(r.cells):
        for run in cell.text_frame.paragraphs[0].runs:
            run.font.bold = (i == 0)

# ---- 14. conclusion ------------------------------------------------------
sl = S[12]
fill_text_frame(body_ph(sl).text_frame, [
    "GenomePredict India processes, annotates and prioritises the complete "
    "IndiGenomes catalogue and presents it through a working web application. "
    "Its central contribution is that every figure on screen is traceable to the "
    "stage and the evidence that produced it.",
    "Summary: 18,016,257 variants processed, 17,125,998 annotated, all prioritised "
    "by 15 transparent rules, and published across 12 dashboard pages.",
    "Key Finding: a trained model improved on a single rule by only +0.0151 "
    "PR-AUC; the labels largely re-encode consequence class through ClinVar "
    "submission practice.",
    "Scientific Honesty: cognitive-phenotype prediction was ruled out on measured "
    "evidence, because the available data carries no individual genotypes and no "
    "phenotypes.",
    "Verification: 198 automated tests pass end to end, and the original dataset "
    "was never modified.",
    "Future Scope: genome-wide VEP coverage, population allele frequencies, and "
    "individual-level data obtained under a formal data access agreement.",
], size=15, lead_size=15)

# ---- 15. references ------------------------------------------------------
sl = S[13]
refs = body_ph(sl).text_frame
existing = [p.text for p in refs.paragraphs if p.text.strip()]
set_lines(refs, existing + [
    "IndiGen programme, CSIR–IGIB. IndiGenomes variant resource. "
    "https://clingen.igib.res.in/indigen/  ·  Nucleic Acids Research, "
    "https://doi.org/10.1093/nar/gkaa923",
    "Ensembl Genome Browser, release 116. Homo sapiens GRCh38 gene annotation "
    "(GTF). https://www.ensembl.org",
    "NCBI ClinVar. GRCh38 variant summary release dated 2026-11-08. "
    "https://www.ncbi.nlm.nih.gov/clinvar/",
    "Ensembl Variant Effect Predictor (VEP) REST API. https://rest.ensembl.org",
], size=14)

# =========================================================== new result slides

TEXT_TMPL = S[3]      # a plain text slide
PIC_TMPL = S[9]       # the picture / diagram slide

# ---- A. Results and Observations ----------------------------------------
res = dup_slide(prs, TEXT_TMPL)
set_para(title_box(res).text_frame.paragraphs[0], "Results and Observations")
bp = body_ph(res)
bp._element.getparent().remove(bp._element)

textbox(res, Inches(0.45), Inches(1.20), Inches(6.2), Inches(5.6), [
    "**1.  Functional Outcomes",
    "•  Complete IndiGenomes VCF processed — 18,016,257 variant sites "
    "classified in one streaming pass (206.6 s).",
    "•  Gene, region, ClinVar and VEP annotation layered on top, with the "
    "provenance of every source recorded.",
    "•  All 18,016,257 variants prioritised by 15 ordered rules, each variant "
    "carrying the rule that decided it.",
    "•  12-page web dashboard serving 25 JSON endpoints, working end to end "
    "and entirely offline.",
    "•  198 automated tests passing: 105 system, 47 prioritisation, 46 ML.",
    "**2.  Observations",
    "•  Only 0.09% of the catalogue carries a ClinVar assertion — absence of "
    "evidence, not evidence of safety, dominates the data.",
    "•  94.12% of variants fall into “Insufficient evidence”, which is the "
    "honest outcome rather than a failure of the method.",
    "•  One rule (VEP impact = HIGH) reaches PR-AUC 0.8749; the best trained "
    "model reaches 0.8899, a gain of only +0.0151.",
    "•  Four model families reproduced that rule's recall (0.8209) and F1 "
    "(0.9016) exactly — they rediscovered the rule.",
    "•  Gene-symbol search returns in 0.027 s after indexing, 175× faster "
    "than the first implementation.",
], size=12.5, space=3)

textbox(res, Inches(6.95), Inches(1.20), Inches(5.9), Inches(5.6), [
    "**3.  Measured Results",
    "•  SNVs 16,079,000  ·  Insertions 953,017  ·  Deletions 984,240  "
    "·  Ti/Tv 1.2255",
    "•  Gene-annotated 17,125,998 across 78,696 genes; coding-exon variants "
    "165,637",
    "•  Priority: High 1,215  ·  Moderate 160,965  ·  Low 897,665  ·  "
    "Insufficient 16,956,412",
    "•  ML dataset: 5,944 labelled variants (457 pathogenic, 5,487 benign), "
    "12.01 : 1 imbalance",
    "•  Permutation importance: vep_impact +0.7294; every other feature ≈ 0 "
    "or negative",
    "**4.  Technology Stack",
    "•  Back end: Flask 3.1.3 (Python) — 25 JSON API endpoints over read-only "
    "SQLite",
    "•  Database: SQLite — variants.db, annotations.db and prioritization.db "
    "(~1.8 GB)",
    "•  Machine Learning: scikit-learn 1.7.2 — Logistic Regression, Random "
    "Forest, Gradient Boosting, Decision Tree, SVM",
    "•  Front end: HTML / CSS / JavaScript with Chart.js bundled locally, no "
    "build step",
    "•  Data Processing: Python standard library only, run in isolated mode "
    "(python -I)",
    "**5.  Not Claimed",
    "•  No disease prediction, no clinical validity, and no cognitive-phenotype "
    "prediction — the data carries no individual genotypes or phenotypes.",
], size=12.5, space=3)

# ---- B. Website dashboard ------------------------------------------------
dash = dup_slide(prs, TEXT_TMPL)
set_para(title_box(dash).text_frame.paragraphs[0], "Website Dashboard")
bp = body_ph(dash)
bp._element.getparent().remove(bp._element)

add_picture(dash, os.path.join(SHOT, "01_dashboard.jpg"), Inches(0.45),
            Inches(1.22), Inches(5.6), Inches(5.05))
caption(dash, Inches(0.45), Inches(6.32), Inches(5.6),
        "Live dashboard at http://127.0.0.1:8000")

textbox(dash, Inches(6.45), Inches(1.22), Inches(6.45), Inches(5.3), [
    "**What the dashboard shows",
    "•  Hero banner with the source file, assembly, record count and contig "
    "count, read from the processed dataset.",
    "•  A scope notice stating that the file is a catalogue of unique variant "
    "sites with no FORMAT column, no sample columns and no allele frequencies.",
    "•  Six summary cards: total records 18,016,257, SNVs 16,079,000, "
    "insertions 953,017, deletions 984,240, Ti/Tv 1.2255 and 17,125,998 records "
    "on the primary assembly.",
    "•  A doughnut chart of variant-type composition and a bar chart of "
    "variants per chromosome for 1–22, X and Y.",
    "•  Eleven navigation tiles linking to every other page of the platform.",
    "**How it is served",
    "•  Flask reads only the files the pipeline generated — it never "
    "re-computes a statistic at request time.",
    "•  The sidebar carries a live backend status pill driven by GET "
    "/api/health, and a permanent reminder that the data is cohort-level.",
    "•  Chart.js is bundled locally, so the whole site works without an "
    "internet connection.",
], size=13, space=5)

# ---- C. Genomic analysis results ----------------------------------------
ana = dup_slide(prs, TEXT_TMPL)
set_para(title_box(ana).text_frame.paragraphs[0], "Genomic Analysis Results")
bp = body_ph(ana)
bp._element.getparent().remove(bp._element)

add_picture(ana, os.path.join(SHOT, "03_variant_statistics.jpg"), Inches(0.40),
            Inches(1.22), Inches(4.35), Inches(4.45))
caption(ana, Inches(0.40), Inches(5.78), Inches(4.35),
        "Variant Statistics — classification and dbSNP VRT codes")

add_picture(ana, os.path.join(SHOT, "08_priority_overview.jpg"), Inches(4.95),
            Inches(1.22), Inches(4.35), Inches(4.45))
caption(ana, Inches(4.95), Inches(5.78), Inches(4.35),
        "Prioritisation Overview — categories, rules and evidence")

textbox(ana, Inches(9.55), Inches(1.22), Inches(3.40), Inches(5.3), [
    "**Variant statistics",
    "•  SNV 16,079,000",
    "•  Insertion 953,017",
    "•  Deletion 984,240",
    "•  MNV 0  ·  Complex 0",
    "•  Transitions 8,854,250",
    "•  Transversions 7,224,750",
    "•  Ti/Tv ratio 1.2255",
    "•  The pipeline's own count agrees exactly with the dbSNP VRT code in "
    "the file.",
    "**Research prioritisation",
    "•  High 1,215",
    "•  Moderate 160,965",
    "•  Low 897,665",
    "•  Insufficient 16,956,412",
    "•  Priority means research attention, not pathogenicity and not risk.",
], size=12, space=3)

# ------------------------------------------------------------------ order
# current: 0..14 original, 15 arch, 16 results, 17 dashboard, 18 analysis
order = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9,   # title .. methodology diagram
         15,                              # system architecture
         10, 11,                          # outcomes achieved, timeline
         16, 17, 18,                      # results, dashboard, analysis
         12, 13, 14]                      # conclusion, references, thank you
reorder(prs, order)

# The slide-number placeholders carry a PowerPoint field, so they renumber
# themselves. Writing to them would duplicate the digit.

# A duplicated slide loses the cached value of its slide-number field, so it
# renders blank. Slides whose placeholder still holds text are left alone --
# writing to those would print the digit twice.
for i, slide in enumerate(prs.slides, start=1):
    for sh in slide.shapes:
        if not sh.has_text_frame or sh.top is None:
            continue
        if sh.top > Inches(6.7) and sh.width and sh.width < Inches(4)                 and not sh.text_frame.text.strip():
            set_para(sh.text_frame.paragraphs[0], str(i))

prs.save(OUT)
print("wrote", OUT)
print("slides:", len(prs.slides.__iter__.__self__._sldIdLst))
