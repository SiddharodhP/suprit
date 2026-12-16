"""
Generate the architecture and data-flow diagrams used in the website
documentation. Light background so they read correctly on a printed page.

Boxes are auto-sized from their content so text can never spill outside them.

Run:  python docs/make_diagrams.py
Writes: docs/diagrams/architecture.png, docs/diagrams/dataflow.png
"""

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diagrams")
os.makedirs(OUT, exist_ok=True)

INK = "#16212e"
MUTED = "#55657a"

FILL = {"browser": "#dbeafe", "server": "#d1fae5", "store": "#fef3c7",
        "external": "#fce7f3", "pipeline": "#ede9fe"}
EDGE = {"browser": "#3b82f6", "server": "#10b981", "store": "#f59e0b",
        "external": "#ec4899", "pipeline": "#8b5cf6"}

TITLE_GAP = 0.040      # space the title occupies inside a box
LINE_GAP = 0.031       # space each body line occupies
PAD = 0.020            # breathing room at the bottom of a box


def box_height(n_lines: int, title_gap=TITLE_GAP, line_gap=LINE_GAP,
               pad=PAD) -> float:
    return title_gap + n_lines * line_gap + pad


def box(ax, x, y_top, w, title, lines, kind, title_size=10.5, body_size=8.2,
        title_gap=TITLE_GAP, line_gap=LINE_GAP, pad=PAD):
    """Draw a box whose TOP edge is at y_top. Returns its bottom edge."""
    h = box_height(len(lines), title_gap, line_gap, pad)
    y = y_top - h
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.010,rounding_size=0.018",
        facecolor=FILL[kind], edgecolor=EDGE[kind], linewidth=1.6, zorder=2))
    ax.text(x + w / 2, y_top - 0.012, title, ha="center", va="top",
            fontsize=title_size, fontweight="bold", color=INK, zorder=3)
    for i, line in enumerate(lines):
        ax.text(x + w / 2, y_top - title_gap - i * line_gap, line,
                ha="center", va="top", fontsize=body_size, color=MUTED,
                family="monospace", zorder=3)
    return y


def band(ax, y_bottom, y_top, label, colour):
    ax.add_patch(FancyBboxPatch(
        (0.012, y_bottom), 0.976, y_top - y_bottom,
        boxstyle="round,pad=0.004,rounding_size=0.010",
        facecolor=colour, edgecolor="none", alpha=0.30, zorder=0))
    ax.text(0.024, y_top - 0.012, label, ha="left", va="top", fontsize=8.0,
            fontweight="bold", color=MUTED, zorder=1)


def arrow(ax, p1, p2, label=None, style="-|>"):
    ax.add_patch(FancyArrowPatch(
        p1, p2, arrowstyle=style, mutation_scale=14,
        color="#5b6b7f", linewidth=1.4, zorder=4))
    if label:
        ax.text((p1[0] + p2[0]) / 2 + 0.085, (p1[1] + p2[1]) / 2, label,
                ha="left", va="center", fontsize=7.6, color=MUTED,
                style="italic", zorder=5,
                bbox=dict(boxstyle="round,pad=0.22", fc="white",
                          ec="#d6dde6", alpha=0.95))


# ==========================================================================
# 1. System architecture
# ==========================================================================
fig, ax = plt.subplots(figsize=(10.4, 8.6), dpi=160)
ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
fig.patch.set_facecolor("white")

ax.text(0.5, 0.992, "GenomePredict India — System Architecture",
        ha="center", va="top", fontsize=15, fontweight="bold", color=INK)
ax.text(0.5, 0.955,
        "A single Flask process serves both the JSON API and the web pages on port 8000",
        ha="center", va="top", fontsize=9, color=MUTED, style="italic")

# ---- client -------------------------------------------------------------
band(ax, 0.775, 0.938, "CLIENT", "#dbeafe")
b_browser = box(ax, 0.315, 0.893, 0.37, "Web browser",
                ["frontend/index.html", "app.js · styles.css",
                 "chart.umd.min.js (bundled)"], "browser")

# ---- server -------------------------------------------------------------
band(ax, 0.520, 0.748, "APPLICATION SERVER", "#d1fae5")
t_srv = 0.692
b_static = box(ax, 0.040, t_srv, 0.275, "Static routes",
               ["GET /", "GET /static/<path>"], "server", 10, 8.2)
b_flask = box(ax, 0.360, t_srv, 0.280, "Flask application",
              ["src/api/app.py · run.py", "25 JSON endpoints"], "server", 10, 8.2)
b_ml = box(ax, 0.685, t_srv, 0.275, "Model loader",
           ["joblib · lazy, cached", "/api/ml/inspect"], "server", 10, 8.2)

# ---- data store ---------------------------------------------------------
band(ax, 0.250, 0.505, "DATA STORE   ·   SQLite files on disk, no database server", "#fef3c7")
t_db = 0.449
box(ax, 0.030, t_db, 0.218, "variants.db",
    ["848 MB", "18,016,257 rows"], "store", 9.8, 8.0)
box(ax, 0.268, t_db, 0.218, "annotations.db",
    ["518 MB", "genes · clinvar · vep"], "store", 9.8, 8.0)
box(ax, 0.506, t_db, 0.218, "prioritization.db",
    ["501 MB", "18,016,257 rows"], "store", 9.8, 8.0)
box(ax, 0.744, t_db, 0.226, "JSON summaries",
    ["dataset/processed/", "models/*.joblib"], "store", 9.8, 8.0)

# ---- external -----------------------------------------------------------
band(ax, 0.020, 0.222, "EXTERNAL REFERENCE SOURCES   ·   downloaded once by the pipeline",
     "#fce7f3")
t_ext = 0.166
box(ax, 0.055, t_ext, 0.255, "Ensembl GTF 116",
    ["genes · exons · CDS", "141 MB"], "external", 9.8, 8.0)
box(ax, 0.370, t_ext, 0.255, "NCBI ClinVar", ["GRCh38 · 2026-11-08", "202 MB"],
    "external", 9.8, 8.0)
box(ax, 0.685, t_ext, 0.255, "Ensembl VEP REST",
    ["consequence calls", "needs internet"], "external", 9.8, 8.0)

# ---- arrows -------------------------------------------------------------
arrow(ax, (0.50, b_browser), (0.50, 0.694), "HTTP · 127.0.0.1:8000")
arrow(ax, (0.178, b_static), (0.139, 0.452))
arrow(ax, (0.500, b_flask), (0.377, 0.452), "read-only SQL")
arrow(ax, (0.822, b_ml), (0.857, 0.452))
arrow(ax, (0.139, 0.248), (0.139, 0.169), style="<|-")
arrow(ax, (0.497, 0.248), (0.497, 0.169), style="<|-")

ax.text(0.5, 0.004,
        "Arrows into the data store run one way at request time — the web application only reads.",
        ha="center", va="bottom", fontsize=8.2, color=MUTED, style="italic")

fig.savefig(os.path.join(OUT, "architecture.png"), bbox_inches="tight",
            facecolor="white")
plt.close(fig)
print("wrote diagrams/architecture.png")


# ==========================================================================
# 2. Data flow
# ==========================================================================
fig, ax = plt.subplots(figsize=(10.4, 9.2), dpi=160)
ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
fig.patch.set_facecolor("white")

ax.text(0.5, 0.992, "GenomePredict India — Data Processing Pipeline",
        ha="center", va="top", fontsize=15, fontweight="bold", color=INK)
ax.text(0.5, 0.958,
        "Each stage writes its own files; no stage overwrites the one before it",
        ha="center", va="top", fontsize=9, color=MUTED, style="italic")

stages = [
    ("Source dataset",
     ["IndiGenomes_Variants.vcf.gz  ·  134.9 MB  ·  GRCh38",
      "18,016,257 unique variant sites — opened read-only, never modified"],
     "external"),
    ("1 · VCF processing      python -I src/data_processing/process_vcf.py",
     ["Streams the gzip file line by line; classifies every REF/ALT pair",
      "-> variants.db · variant_statistics.json · chromosome_statistics.csv"],
     "pipeline"),
    ("2 · Annotation          python run_annotation.py",
     ["Gene + region from Ensembl GTF (17,125,998) · ClinVar match (17,063)",
      "-> annotations.db · three summary JSON files"],
     "pipeline"),
    ("3 · Prioritisation      python -I src/prioritization/run_prioritization.py",
     ["15 ordered rules, first match wins · 18,016,257 variants evaluated",
      "-> prioritization.db · prioritization_summary.json · CSV export"],
     "pipeline"),
    ("4 · VEP extension       python -I src/annotation/extend_vep_labelled.py",
     ["Lifts consequence coverage of labelled variants from 19.3% to 100%",
      "-> appends to annotations.db  (stage 3 must then be re-run)"],
     "pipeline"),
    ("5 · ML experiment       python src/ml/experiment.py",
     ["5,944 labelled variants · gene-grouped split · 5 models x 3 feature sets",
      "-> ml_experiment_results.json · variant_classifier_v1.joblib"],
     "pipeline"),
    ("Dashboard",
     ["Flask reads the generated files only — it never re-computes a statistic",
      "Every figure shown on screen traces to one of the outputs above"],
     "server"),
]

top = 0.912
gap = 0.022
TG, LG, PD = 0.033, 0.026, 0.013     # tighter than the architecture diagram
for i, (title, lines, kind) in enumerate(stages):
    bottom = box(ax, 0.045, top, 0.910, title, lines, kind, 9.8, 8.0,
                 title_gap=TG, line_gap=LG, pad=PD)
    if i < len(stages) - 1:
        arrow(ax, (0.5, bottom), (0.5, bottom - gap))
    top = bottom - gap

fig.savefig(os.path.join(OUT, "dataflow.png"), bbox_inches="tight", facecolor="white")
plt.close(fig)
print("wrote diagrams/dataflow.png")
