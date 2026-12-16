"""
Landscape diagrams for the Experiential Learning Phase-I presentation.

White background, RVCE-template colours. Boxes are auto-sized from their
content so text can never spill outside them.

Run:  python docs/make_slide_diagrams.py
Writes: docs/slide_diagrams/*.png
"""

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slide_diagrams")
os.makedirs(OUT, exist_ok=True)

NAVY = "#1F3864"
RED = "#C00000"
INK = "#152233"
MUTED = "#55667C"

FILL = {"source": "#FDE8EA", "proc": "#E7EDF9", "store": "#FFF4D9",
        "app": "#E4F5EB", "ui": "#EEE8F8", "note": "#F3F6FA"}
EDGE = {"source": "#C0392B", "proc": "#2C5AA0", "store": "#C98A08",
        "app": "#1E8449", "ui": "#6C4FB0", "note": "#A3B3C6"}

# Axes-unit metrics, calibrated for a figure 6.3 inches tall.
TG = 0.046      # vertical space the bold title takes
LG = 0.033      # vertical space each body line takes
PAD = 0.020     # breathing room below the last line
FIG_H = 6.3
FIG_W = 12.2


def box_h(n_lines, tg=TG, lg=LG, pad=PAD):
    return tg + n_lines * lg + pad


def canvas(title, subtitle=None, w=FIG_W, h=FIG_H):
    fig, ax = plt.subplots(figsize=(w, h), dpi=150)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    fig.patch.set_facecolor("white")
    ax.text(0.5, 1.0, title, ha="center", va="top", fontsize=17,
            fontweight="bold", color=RED)
    if subtitle:
        ax.text(0.5, 0.952, subtitle, ha="center", va="top", fontsize=9.8,
                color=MUTED, style="italic")
    return fig, ax


def box(ax, x, y_top, w, title, lines=(), kind="proc", ts=10.5, bs=8.6,
        align="center", tg=TG, lg=LG, pad=PAD):
    """Draw a box whose TOP edge is y_top. Returns its bottom edge."""
    h = box_h(len(lines), tg, lg, pad)
    y = y_top - h
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.006,rounding_size=0.013",
        facecolor=FILL[kind], edgecolor=EDGE[kind], linewidth=1.5, zorder=2))
    cx = x + w / 2 if align == "center" else x + 0.014
    ha = "center" if align == "center" else "left"
    ax.text(cx, y_top - 0.011, title, ha=ha, va="top", fontsize=ts,
            fontweight="bold", color=INK, zorder=3)
    for i, ln in enumerate(lines):
        ax.text(cx, y_top - tg - i * lg, ln, ha=ha, va="top", fontsize=bs,
                color=MUTED, zorder=3)
    return y


def label(ax, x, y, text):
    ax.text(x, y, text, ha="left", va="bottom", fontsize=7.8,
            fontweight="bold", color=MUTED, zorder=1)


def arrow(ax, p1, p2, text=None, style="-|>", lw=1.5, dy=0.012):
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=12,
                                 color="#48607C", linewidth=lw, zorder=4))
    if text:
        ax.text((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2 + dy, text,
                ha="center", va="bottom", fontsize=7.8, color=MUTED,
                style="italic", zorder=5)


def save(fig, name):
    path = os.path.join(OUT, name)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    # matplotlib's tight bbox keeps the whole axes, so trim the blank margin
    # that an unevenly filled layout leaves behind.
    try:
        from PIL import Image, ImageChops
        im = Image.open(path).convert("RGB")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bbox = ImageChops.difference(im, bg).getbbox()
        if bbox:
            m = 14
            im.crop((max(0, bbox[0] - m), max(0, bbox[1] - m),
                     min(im.width, bbox[2] + m),
                     min(im.height, bbox[3] + m))).save(path)
    except ImportError:
        pass
    print("wrote", name)


def row(ax, y_top, items, kind, n=4, x0=0.012, total=0.976, gap=0.016,
        ts=10.2, bs=8.4):
    w = (total - gap * (n - 1)) / n
    bottom = y_top
    for i, (t, ls) in enumerate(items):
        bottom = box(ax, x0 + i * (w + gap), y_top, w, t, ls, kind, ts, bs)
    return bottom


# =====================================================================  1
fig, ax = canvas("Overall System Architecture",
                 "Data flows from top to bottom, and the website only reads the databases")


def down_arrows(xs, y):
    for x in xs:
        arrow(ax, (x, y + 0.058), (x, y + 0.004))


y = 0.890
label(ax, 0.012, y + 0.010, "DATA SOURCES")
y = row(ax, y, [
    ("IndiGenomes VCF", ["CSIR–IGIB", "18,016,257 variants"]),
    ("Ensembl GTF 116", ["genes and regions", "GRCh38 genome"]),
    ("NCBI ClinVar", ["clinical records", "dated 2026-11-08"]),
    ("Ensembl VEP", ["predicted effect", "SIFT, PolyPhen-2"]),
    ("gnomAD, PubMed", ["frequency and papers", "live lookup only"]),
], "source", n=5)

y -= 0.060
label(ax, 0.012, y + 0.010, "PROCESSING   ·   Python")
y2 = row(ax, y, [
    ("VCF processing", ["reads the file once", "finds each variant type"]),
    ("Annotation", ["adds gene and region", "adds ClinVar and VEP"]),
    ("Prioritisation", ["16 ordered rules", "first match wins"]),
    ("Machine learning", ["5 models, 2 baselines", "split grouped by gene"]),
], "proc")
down_arrows((0.320, 0.570, 0.775), y)
y = y2

y -= 0.060
label(ax, 0.012, y + 0.010, "STORAGE   ·   SQLite and files")
y2 = row(ax, y, [
    ("variants.db", ["848 MB", "18,016,257 rows"]),
    ("annotations.db", ["518 MB", "genes, ClinVar, VEP"]),
    ("prioritization.db", ["501 MB", "18,016,257 rows"]),
    ("Saved ML model", ["logistic regression", "and result files"]),
], "store")
down_arrows((0.320, 0.570, 0.820), y)
y = y2

y -= 0.060
label(ax, 0.012, y + 0.010, "BACK END   ·   Flask")
y2 = row(ax, y, [
    ("Flask API", ["38 API endpoints, databases opened read-only"]),
    ("Services", ["variant search  ·  live ML prediction  ·  reports"]),
], "app", n=2)
down_arrows((0.320, 0.820), y)
y = y2

y -= 0.060
label(ax, 0.012, y + 0.010, "WEBSITE   ·   6 pages")
row(ax, y, [(t, [s]) for t, s in (
    ("Dashboard", "charts and search"), ("Machine Learning", "results, try it live"),
    ("Investigation", "look up a variant"), ("Reports", "PDF, CSV, JSON, MD"),
    ("Evidence", "ClinVar and VEP"), ("Methodology", "how it works"))],
    "ui", n=6, ts=9.4, bs=8.0)
down_arrows((0.320, 0.820), y)
save(fig, "arch_overall.png")


# =====================================================================  2
fig, ax = canvas("Project Pipeline and Machine Learning Flow",
                 "From the raw variant file to a live prediction and a report")

stages = [
    ("1 · VCF processing", ["Read the file once", "Find each variant type", "",
                            "→ 18,016,257 variants"], "proc"),
    ("2 · Annotation", ["Ensembl gene and region", "ClinVar and VEP details", "",
                        "→ 17,125,998 annotated"], "proc"),
    ("3 · Prioritisation", ["16 ordered rules", "First match wins", "",
                            "→ 1,215 high priority"], "proc"),
    ("4 · Machine learning", ["Pathogenic or benign?", "5 models, 2 baselines", "",
                              "→ 1 saved model"], "proc"),
    ("5 · Website, reports", ["6 pages, live prediction", "PDF and other reports", "",
                              "→ easy to search"], "ui"),
]
y = 0.880
label(ax, 0.012, y + 0.010, "PROJECT PIPELINE")
w, gap = 0.180, 0.019
for i, (t, ls, kind) in enumerate(stages):
    x = 0.012 + i * (w + gap)
    ybot = box(ax, x, y, w, t, ls, kind, 10.2, 8.3, align="left")
    if i < len(stages) - 1:
        arrow(ax, (x + w + 0.002, y - 0.10), (x + w + gap - 0.002, y - 0.10))

y = ybot - 0.085
label(ax, 0.012, y + 0.010, "INSIDE STEP 4   ·   MACHINE LEARNING FLOW")
xm = 0.012 + 3 * (w + gap) + w / 2
arrow(ax, (xm, ybot - 0.006), (xm, y + 0.006))
steps = [
    ("Labelled data", ["5,944 variants", "457 pathogenic", "5,487 benign"]),
    ("Fair split", ["Grouped by gene", "Train 4,839", "Test 1,105"]),
    ("Train", ["5 ML models", "2 simple baselines", "3 feature sets"]),
    ("Choose cut-off", ["Uses training", "folds only", "Cut-off 0.93"]),
    ("Save model", ["Logistic regression", "ROC-AUC 0.986", "PR-AUC 0.883"]),
    ("Live prediction", ["Try the model form", "and the Variant", "Investigation page"]),
]
w, gap = 0.1468, 0.019
for i, (t, ls) in enumerate(steps):
    x = 0.012 + i * (w + gap)
    ybot = box(ax, x, y, w, t, ls, "app", 10.0, 8.3, align="left")
    if i < len(steps) - 1:
        arrow(ax, (x + w + 0.002, y - 0.08), (x + w + gap - 0.002, y - 0.08))

box(ax, 0.012, ybot - 0.050, 0.976, "What we found",
    ["Best model: Random Forest, with ROC-AUC 0.987 and PR-AUC 0.890. One simple rule already gets PR-AUC 0.875.",
     "Second check: trained without chromosomes 1 and 2, then tested on them. ROC-AUC 0.992.",
     "Testing: 195 of 198 tests pass. The other 3 need the original VCF file."],
    "note", 10.4, 8.6, align="left")
save(fig, "pipeline.png")


# =====================================================================  3
fig, ax = canvas("Database Design  ·  DBMS Contribution",
                 "Three SQLite databases, joined on the variant key  vid = chrom:pos:ref>alt")

top = 0.900
box(ax, 0.012, top, 0.300, "variants.db",
    ["variants   (18,016,257 rows)", "   chrom, pos, ref, alt, vt, vrt",
     "chrom_stats   (630 rows)", "   contig_class, records, snv,",
     "   insertion, deletion, mnv, complex", "",
     "INDEX  idx_chrom_pos,  idx_vt"], "store", 11.5, 8.6, align="left")

box(ax, 0.350, top, 0.300, "annotations.db",
    ["genes   (78,696)", "   gidx, gene_id, gene_name, biotype",
     "variant_gene   (17,125,998)", "   vid, gidx, region, n_genes",
     "clinvar  (17,063)     vep  (9,766)", "meta   provenance key / value",
     "INDEX  idx_genes_name,  idx_vg_gene …"], "store", 11.5, 8.6, align="left")

ybot = box(ax, 0.688, top, 0.300, "prioritization.db",
           ["priority   (18,016,257 rows)", "   vid, category, tier, score, rulemask",
            "meta   engine and config version", "", "",
            "INDEX  idx_pri_cat,  idx_pri_score", ""], "store", 11.5, 8.6, align="left")

arrow(ax, (0.314, 0.70), (0.348, 0.70), "vid", style="<|-|>")
arrow(ax, (0.652, 0.70), (0.686, 0.70), "vid", style="<|-|>")

y = ybot - 0.060
box(ax, 0.012, y, 0.600, "Database techniques applied",
    ["Normalised schema — gene metadata is stored once in  genes  and",
     "   referenced by  gidx  from 17.1 million  variant_gene  rows.",
     "Cross-database joins with  ATTACH DATABASE, bound as a parameter",
     "   because the project path contains spaces.",
     "Composite and partial indexes — a gene symbol is resolved to its",
     "   gidx  first, so a lookup uses an index instead of a 17 M-row scan.",
     "Read-only enforcement —  PRAGMA query_only = ON  on every connection."],
    "note", 11.0, 8.6, align="left")

box(ax, 0.636, y, 0.352, "Measured effect",
    ["Gene search for BRCA2 (416 variants)", "",
     "   Before index strategy        4.750 s", "   After                                0.027 s",
     "   Improvement                     175×", "",
     "Paged queries of 25 / 50 / 100 rows, with", "page and page_size validated."],
    "app", 11.0, 8.6, align="left")
save(fig, "dbms.png")


# =====================================================================  4
fig, ax = canvas("Theory of Computation Contribution",
                 "Formal-language and algorithmic techniques used in the implementation")

items = [
    ("Deterministic variant classifier", "proc",
     ["Every REF/ALT pair is decided by a fixed set of",
      "transitions on string shape, with no backtracking:",
      "SNV, Insertion, Deletion, MNV, Complex.",
      "Cross-checked against the dbSNP VRT code carried",
      "in the file — 16,079,000 SNVs by both routes."]),
    ("Hand-written GTF attribute scanner", "ui",
     ["The Ensembl GTF attribute string is tokenised by a",
      "single left-to-right scan instead of a regular",
      "expression, giving linear time with no catastrophic",
      "backtracking across a 141 MB annotation file."]),
    ("Interval decomposition + linear merge walk", "ui",
     ["Overlapping gene intervals are decomposed into",
      "disjoint segments; variants and segments are then",
      "walked in sorted order in one pass — O(n + m)",
      "instead of searching 78,696 gene intervals for",
      "each of 18 million variants."]),
    ("Ordered rule set, first match wins", "proc",
     ["Prioritisation is a deterministic decision procedure:",
      "16 rules in a fixed order, the first match assigning",
      "the category. The catch-all rule  I3_unclassified",
      "fires 0 times — the evidence that the rule set is",
      "total over the input space."]),
]
tops = [0.900, 0.900, 0.612, 0.612]
for i, ((t, kind, ls), ytop) in enumerate(zip(items, tops)):
    x = 0.012 + (i % 2) * 0.496
    box(ax, x, ytop, 0.480, t, ls, kind, 11.5, 9.0, align="left")
save(fig, "toc.png")


# =====================================================================  5
fig, ax = canvas("Variant Annotation and Prioritisation Workflow",
                 "Every category is traceable to the rule and the evidence that produced it")

top = 0.900
items = [
    ("Input", "source", ["18,016,257 variants", "chrom, pos, ref, alt", "",
                         "No gene, clinical or", "functional information"]),
    ("Positional annotation", "proc", ["Ensembl GTF 116",
                                       "Coding exon        165,637",
                                       "Exonic UTR         892,629",
                                       "Intronic            9,840,238",
                                       "Intergenic          6,227,494"]),
    ("Clinical evidence", "proc", ["NCBI ClinVar, exact allele", "",
                                   "17,063 matched  (0.09%)",
                                   "Review stars recorded",
                                   "Absence is not benignity"]),
    ("Functional prediction", "proc", ["Ensembl VEP REST", "",
                                       "9,766 consequence calls",
                                       "HIGH / MODERATE / LOW /",
                                       "MODIFIER impact rating"]),
]
w, gap = 0.230, 0.0165
ybot = top
for i, (t, kind, ls) in enumerate(items):
    x = 0.012 + i * (w + gap)
    ybot = box(ax, x, top, w, t, ls, kind, 10.8, 8.6, align="left")
    if i < 3:
        arrow(ax, (x + w + 0.002, top - 0.11), (x + w + gap - 0.002, top - 0.11))

y = ybot - 0.055
y2 = box(ax, 0.012, y, 0.976,
         "Prioritisation engine  ·  16 ordered rules, first match wins",
         ["H1 reviewed pathogenic  ·  H2 reviewed conflicting  ·  H3 VEP HIGH impact       |       M1–M5  unreviewed, uncertain or unassessed coding evidence",
          "L1–L4  reviewed benign, low-impact or non-coding evidence       |       I1–I4  positional evidence only, no annotation, or an unusable assertion",
          "An additive score is computed only where ClinVar or VEP evidence exists — 18,890 variants carry one."],
         "app", 11.0, 8.6, align="left")
arrow(ax, (0.500, ybot - 0.004), (0.500, y + 0.002))

cats = [("High research priority", "1,215", "0.01 %"),
        ("Moderate research priority", "160,965", "0.89 %"),
        ("Low research priority", "897,665", "4.98 %"),
        ("Insufficient evidence", "16,956,412", "94.12 %")]
y3 = y2 - 0.060
cw, cgap = 0.230, 0.0165
for i, (t, n, pc) in enumerate(cats):
    x = 0.012 + i * (cw + cgap)
    box(ax, x, y3, cw, t, [n + "        " + pc],
        "store" if i < 3 else "note", 10.2, 10.0)
    arrow(ax, (x + cw / 2, y2 - 0.004), (x + cw / 2, y3 + 0.002))
save(fig, "annot_prior.png")


# =====================================================================  6
fig, ax = canvas("Machine Learning Workflow",
                 "A bias-aware experiment: can a trained model beat one hand-written rule?")

steps = [
    ("1 · Labelled set", ["5,944 ClinVar-labelled", "457 pathogenic",
                             "5,487 benign", "12.01 : 1 imbalance"]),
    ("2 · Leakage control", ["7 feature families excluded,", "each with a stated reason",
                                 "CLNSIG, MC, CLNDN,", "gene identity, record IDs"]),
    ("3 · Grouped split", ["StratifiedGroupKFold", "grouped by gene",
                               "train 4,839 / test 1,105", "0 genes shared"]),
    ("4 · Train and evaluate", ["5 model families ×", "3 feature sets",
                                    "against the majority and", "one-rule baselines"]),
    ("5 · Interpret", ["Permutation importance", "on the held-out set",
                           "Whole-chromosome hold-out", "as a harder check"]),
]
w, gap = 0.180, 0.017
top = 0.900
ybot = top
for i, (t, ls) in enumerate(steps):
    x = 0.012 + i * (w + gap)
    ybot = box(ax, x, top, w, t, ls, "proc", 10.2, 8.3, align="left")
    if i < len(steps) - 1:
        arrow(ax, (x + w + 0.002, top - 0.11), (x + w + gap - 0.002, top - 0.11))

y = ybot - 0.070
box(ax, 0.012, y, 0.480, "Measured outcome",
    ["Majority baseline PR-AUC                         0.0606",
     "One rule  (VEP impact = HIGH)                 0.8749",
     "Best model, non-circular features            0.8899",
     "Improvement over the one rule                 +0.0151", "",
     "Four model families reproduced the one rule's",
     "recall (0.8209) and F1 (0.9016) exactly."], "app", 11.5, 9.0, align="left")

box(ax, 0.508, y, 0.480, "Interpretation — reported as a negative result",
    ["Permutation importance:  vep_impact  +0.7294;",
     "every other feature is ≈ 0 or negative.", "",
     "The labels are largely explained by consequence class,",
     "which reflects how variants are submitted to ClinVar",
     "rather than what makes them pathogenic.",
     "A trained model is not justified here — that is the finding."],
    "note", 11.5, 9.0, align="left")
save(fig, "ml_workflow.png")


# =====================================================================  7
fig, ax = canvas("Website Architecture  ·  Front End and Back End",
                 "One Flask process serves both the JSON API and the web pages on port 8000")

top = 0.900
box(ax, 0.030, top, 0.280, "Front end  ·  browser",
    ["index.html  —  12 page sections", "app.js  —  hash router, renderers",
     "styles.css  —  dark theme", "chart.umd.min.js  —  bundled",
     "No framework, no build step"], "ui", 11.0, 8.6, align="left")
box(ax, 0.360, top, 0.280, "Back end  ·  Flask 3.1.3",
    ["src/api/app.py  +  run.py", "25 JSON API endpoints",
     "2 static routes", "Parameter validation, HTTP 400",
     "Lazy, cached model loader"], "app", 11.0, 8.6, align="left")
ybot = box(ax, 0.690, top, 0.280, "Data  ·  SQLite on disk",
           ["variants.db            848 MB", "annotations.db       518 MB",
            "prioritization.db    501 MB", "JSON summaries, .joblib model",
            "Opened read-only"], "store", 11.0, 8.6, align="left")

arrow(ax, (0.312, top - 0.11), (0.358, top - 0.11), style="<|-|>")
arrow(ax, (0.642, top - 0.11), (0.688, top - 0.11))

y = ybot - 0.070
groups = [
    ("Core data   (9)", ["/api/health", "/api/stats", "/api/dataset", "/api/summary",
                         "/api/chromosomes", "/api/chromosome-list",
                         "/api/variant-types", "/api/variants", "/api/variant"]),
    ("Annotation   (5)", ["/api/annotation/status", "/api/annotation/summary",
                          "/api/annotation/genes", "/api/annotation/variants",
                          "/api/annotation/variant", "", "", "", ""]),
    ("Prioritisation   (5)", ["/api/priority/status", "/api/priority/summary",
                              "/api/priority/rules", "/api/priority/variants",
                              "/api/priority/variant", "", "", "", ""]),
    ("Machine learning   (6)", ["/api/ml/status", "/api/ml/results",
                                "/api/ml/diagnostics", "/api/ml/vep-coverage",
                                "/api/ml/validation", "/api/ml/inspect", "", "", ""]),
]
w, gap = 0.230, 0.0165
for i, (t, ls) in enumerate(groups):
    x = 0.012 + i * (w + gap)
    box(ax, x, y, w, t, ls, "proc", 10.4, 8.2, align="left", lg=0.030)
    arrow(ax, (x + w / 2, ybot - 0.004), (x + w / 2, y + 0.002))
save(fig, "web_arch.png")


# =====================================================================  8
fig, ax = canvas("Website Navigation and User Workflow",
                 "Twelve pages in six groups, plus a detail panel reachable from any results table")

top = 0.900
groups = [
    ("Overview", ["Dashboard", "Dataset Overview", "", ""]),
    ("Analysis", ["Variant Statistics", "Chromosome Analysis", "SNP & Indel Analysis", ""]),
    ("Annotation", ["Annotation Overview", "Annotation Explorer", "", ""]),
    ("Prioritisation", ["Priority Overview", "Prioritised Variants", "", ""]),
    ("Machine learning", ["ML Experiment", "", "", ""]),
    ("Data", ["Variant Explorer", "Methodology", "", ""]),
]
w, gap = 0.1495, 0.0155
ybot = top
for i, (t, ls) in enumerate(groups):
    x = 0.012 + i * (w + gap)
    ybot = box(ax, x, top, w, t, ls, "ui", 10.2, 8.4, align="left")

y = ybot - 0.075
box(ax, 0.012, y, 0.480, "Typical user workflow",
    ["1.   Open  http://127.0.0.1:8000  — the dashboard loads",
     "2.   Read the scope notice: a catalogue of variant sites,",
     "       not of people",
     "3.   Choose a page from the sidebar, or a dashboard tile",
     "4.   Apply filters — chromosome, position range, gene,",
     "       region, clinical significance, priority category",
     "5.   Click a result row → the variant detail panel opens"],
    "note", 11.5, 9.0, align="left")

box(ax, 0.508, y, 0.480, "Variant detail panel",
    ["Present in the source dataset  —  what the VCF holds",
     "Derived by this pipeline  —  type, length, substitution",
     "Research priority  —  category, score, rule, evidence",
     "External annotation  —  gene, region, ClinVar, VEP",
     "Not available in this dataset  —  stated explicitly",
     "Nearby variants (±1 kb)  —  position, type, distance",
     ""], "app", 11.5, 9.0, align="left")

arrow(ax, (0.250, ybot - 0.004), (0.250, y + 0.002))
arrow(ax, (0.750, ybot - 0.004), (0.750, y + 0.002))
save(fig, "nav_flow.png")

print("all slide diagrams written to", OUT)
