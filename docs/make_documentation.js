/*
 * Builds GENOMEPREDICT_INDIA_WEBSITE_DOCUMENTATION.docx
 *
 * Every figure, page name, endpoint, file path and file size used below was read
 * from the project source or from the generated result files in dataset/processed/
 * and results/. Nothing is estimated.
 *
 * Run from the project root:  node docs/make_documentation.js
 */

const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  ImageRun, HeadingLevel, WidthType, ShadingType, PageBreak,
  TableOfContents, AlignmentType, BorderStyle, LevelFormat,
  PageNumber, Header, Footer,
} = require("docx");

const ROOT = path.resolve(__dirname, "..");
const SHOT = path.join(ROOT, "docs", "screenshots");
const DIAG = path.join(ROOT, "docs", "diagrams");
const OUT = path.join(ROOT, "GENOMEPREDICT_INDIA_WEBSITE_DOCUMENTATION.docx");

// A4 (11906 x 16838 twips) with 1134 twip (2 cm) margins -> 9638 twips of text.
const W = 9638;

const INK = "1B2A3A";
const MUTED = "5A6B7F";
const BRAND = "1F3864";
const RULE = "C9D3DF";

/* ------------------------------------------------------------------ atoms */

function P(text, o = {}) {
  return new Paragraph({
    alignment: o.align,
    spacing: { before: o.before === undefined ? 0 : o.before, after: o.after === undefined ? 120 : o.after },
    indent: o.indent,
    shading: o.fill ? { type: ShadingType.CLEAR, color: "auto", fill: o.fill } : undefined,
    border: o.border,
    children: [new TextRun({
      text: text,
      bold: o.bold,
      italics: o.italics,
      size: o.size || 20,
      color: o.color || INK,
      font: o.mono ? "Consolas" : undefined,
    })],
  });
}

// A paragraph made of alternating plain / bold-or-code runs.
function PR(runs, o = {}) {
  return new Paragraph({
    spacing: { before: o.before || 0, after: o.after === undefined ? 120 : o.after },
    indent: o.indent,
    shading: o.fill ? { type: ShadingType.CLEAR, color: "auto", fill: o.fill } : undefined,
    border: o.border,
    children: runs.map(r => new TextRun({
      text: r.t,
      bold: r.b,
      italics: r.i,
      size: o.size || 20,
      color: r.c || o.color || INK,
      font: r.m ? "Consolas" : undefined,
    })),
  });
}

function H(text, level) {
  return new Paragraph({ text: text, heading: level });
}
const H1 = t => H(t, HeadingLevel.HEADING_1);
const H2 = t => H(t, HeadingLevel.HEADING_2);
const H3 = t => H(t, HeadingLevel.HEADING_3);

function B(text, o = {}) {
  return new Paragraph({
    numbering: { reference: "bullets", level: o.level || 0 },
    spacing: { before: 0, after: 60 },
    children: [new TextRun({ text: text, size: 20, color: INK })],
  });
}

function NUM(text) {
  return new Paragraph({
    numbering: { reference: "steps", level: 0 },
    spacing: { before: 0, after: 80 },
    children: [new TextRun({ text: text, size: 20, color: INK })],
  });
}

function CODE(text) {
  return new Paragraph({
    spacing: { before: 60, after: 120 },
    shading: { type: ShadingType.CLEAR, color: "auto", fill: "F1F4F8" },
    border: {
      top: { style: BorderStyle.SINGLE, size: 4, color: "DCE3EC" },
      bottom: { style: BorderStyle.SINGLE, size: 4, color: "DCE3EC" },
      left: { style: BorderStyle.SINGLE, size: 4, color: "DCE3EC" },
      right: { style: BorderStyle.SINGLE, size: 4, color: "DCE3EC" },
    },
    indent: { left: 120, right: 120 },
    children: [new TextRun({ text: text, font: "Consolas", size: 18, color: "203040" })],
  });
}

// Shaded callout box.
function NOTE(label, text, fill) {
  return new Paragraph({
    spacing: { before: 120, after: 160 },
    shading: { type: ShadingType.CLEAR, color: "auto", fill: fill || "FFF6E5" },
    border: {
      top: { style: BorderStyle.SINGLE, size: 2, color: "E8D5A8" },
      bottom: { style: BorderStyle.SINGLE, size: 2, color: "E8D5A8" },
      left: { style: BorderStyle.SINGLE, size: 18, color: "D9A441" },
      right: { style: BorderStyle.SINGLE, size: 2, color: "E8D5A8" },
    },
    indent: { left: 140, right: 140 },
    children: [
      new TextRun({ text: label + "  ", bold: true, size: 20, color: "6B4E10" }),
      new TextRun({ text: text, size: 20, color: "4A3A14" }),
    ],
  });
}

function cell(text, o = {}) {
  return new TableCell({
    width: { size: o.width, type: WidthType.DXA },
    shading: o.fill ? { type: ShadingType.CLEAR, color: "auto", fill: o.fill } : undefined,
    margins: { top: 60, bottom: 60, left: 100, right: 100 },
    children: String(text).split("\u0001").map((line, i) => new Paragraph({
      spacing: { before: i ? 40 : 0, after: 0 },
      alignment: o.align,
      children: [new TextRun({
        text: line,
        bold: o.bold,
        size: o.size || 18,
        color: o.color || INK,
        font: o.mono ? "Consolas" : undefined,
      })],
    })),
  });
}

function table(headers, rows, widths, o = {}) {
  const head = new TableRow({
    tableHeader: true,
    children: headers.map((h, i) =>
      cell(h, { width: widths[i], fill: BRAND, bold: true, color: "FFFFFF", size: o.size || 18 })),
  });
  const body = rows.map((r, ri) => new TableRow({
    children: r.map((c, i) => cell(c, {
      width: widths[i],
      fill: ri % 2 ? "F4F7FA" : undefined,
      mono: o.mono && o.mono.indexOf(i) >= 0,
      align: o.right && o.right.indexOf(i) >= 0 ? AlignmentType.RIGHT : undefined,
      size: o.size || 18,
    })),
  }));
  return new Table({
    columnWidths: widths,
    width: { size: widths.reduce((a, b) => a + b, 0), type: WidthType.DXA },
    borders: {
      top: { style: BorderStyle.SINGLE, size: 4, color: RULE },
      bottom: { style: BorderStyle.SINGLE, size: 4, color: RULE },
      left: { style: BorderStyle.SINGLE, size: 4, color: RULE },
      right: { style: BorderStyle.SINGLE, size: 4, color: RULE },
      insideHorizontal: { style: BorderStyle.SINGLE, size: 2, color: RULE },
      insideVertical: { style: BorderStyle.SINGLE, size: 2, color: RULE },
    },
    rows: [head].concat(body),
  });
}

function img(file, w, h) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 120, after: 60 },
    children: [new ImageRun({
      type: file.toLowerCase().endsWith(".png") ? "png" : "jpg",
      data: fs.readFileSync(file),
      transformation: { width: w, height: h },
    })],
  });
}

function caption(text) {
  return new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { before: 0, after: 220 },
    children: [new TextRun({ text: text, italics: true, size: 17, color: MUTED })],
  });
}

function shot(name, cap) {
  const f = path.join(SHOT, name);
  const h = name.indexOf("01_") === 0 ? 650 : 643;
  return [img(f, 600, h), caption(cap)];
}

function spacer() { return P("", { after: 0 }); }
function pageBreak() { return new Paragraph({ children: [new PageBreak()] }); }

/* ----------------------------------------------------------- front matter */

const title = [
  new Paragraph({ spacing: { before: 2200, after: 0 }, alignment: AlignmentType.CENTER,
    children: [new TextRun({ text: "GenomePredict India", bold: true, size: 64, color: BRAND, font: "Georgia" })] }),
  new Paragraph({ spacing: { before: 120, after: 0 }, alignment: AlignmentType.CENTER,
    children: [new TextRun({ text: "Website Documentation", size: 36, color: INK, font: "Georgia" })] }),
  new Paragraph({ spacing: { before: 200, after: 500 }, alignment: AlignmentType.CENTER,
    children: [new TextRun({ text: "Indian Genomic Variant Analysis Platform", italics: true, size: 24, color: MUTED })] }),

  table(["Item", "Value"], [
    ["Application", "Local single-page web dashboard"],
    ["Served at", "http://127.0.0.1:8000"],
    ["Back end", "Flask 3.1.3 (Python), 25 JSON API endpoints + 2 static routes"],
    ["Front end", "Hand-written HTML / CSS / JavaScript, Chart.js bundled locally"],
    ["Pages documented", "12 navigation pages + 1 variant detail panel"],
    ["Source dataset", "IndiGenomes_Variants.vcf.gz (IndiGen programme, CSIR–IGIB)"],
    ["Genome assembly", "GRCh38 / hg38 (GCF_000001405.39)"],
    ["Variant records", "18,016,257 unique variant sites"],
    ["Verified state", "198 of 198 automated tests passing"],
    ["Document date", "12 November 2026"],
  ], [2700, 6938]),

  spacer(),
  NOTE("How this document was produced.",
    "Every page name, card, chart, table, filter, button, endpoint, file path, file size and "
    + "numeric result below was read from the project source code and from the generated result "
    + "files. Screenshots are of the running application. Features that are not implemented are "
    + "listed as not implemented in Section 9 rather than described as if they existed.",
    "EAF2FB"),

  pageBreak(),
  H1("Contents"),
  new TableOfContents("Contents", { hyperlink: true, headingStyleRange: "1-3" }),
  spacer(),
  P("In Microsoft Word, click anywhere in the list above and press F9 to fill in the page numbers.",
    { italics: true, color: MUTED, size: 18 }),
  pageBreak(),
];

/* ------------------------------------------------------------ 1. overview */

const s1 = [
  H1("1. Introduction"),

  H2("1.1 What the platform is"),
  P("GenomePredict India is a local research dashboard built over the IndiGenomes variant "
    + "catalogue — the set of whole-genome variants discovered in Indian populations by the "
    + "IndiGen programme at CSIR–IGIB. The application reads a processed copy of that "
    + "catalogue and presents it as twelve navigable pages: descriptive statistics, functional "
    + "and clinical annotation, a transparent research-prioritisation layer, and a machine-learning "
    + "experiment reported with its negative result intact."),
  P("The website computes nothing at request time. Each page displays figures that a Python "
    + "pipeline wrote to disk beforehand, so every number on screen can be traced back to the "
    + "stage that produced it."),

  H2("1.2 What the dataset actually contains"),
  P("This matters more than any feature of the website, because it bounds what the project can "
    + "honestly claim. The source VCF has eight columns and no FORMAT or sample columns:"),
  table(["Property", "Value", "Consequence"], [
    ["Columns in the VCF", "8 (CHROM, POS, ID, REF, ALT, QUAL, FILTER, INFO)",
      "Cohort-level catalogue"],
    ["FORMAT column", "Absent", "No per-sample data"],
    ["Sample columns", "0", "No individual genotypes"],
    ["Sample identifiers", "None", "No participant can be linked to any record"],
    ["INFO fields present", "VRT only", "No allele frequencies"],
    ["Phenotype data", "None", "Phenotype prediction is not possible"],
  ], [2300, 3600, 3738]),
  spacer(),
  NOTE("Why this is stated first.",
    "Because the file holds no genotypes and no phenotypes, genotype-to-phenotype prediction was "
    + "ruled out on measured evidence rather than attempted and quietly dropped. Everything the "
    + "site shows is a property of variant sites, never of people."),

  H2("1.3 What the website deliberately does not claim"),
  B("It does not predict disease, risk or clinical outcome."),
  B("It does not assert that any variant is pathogenic. ClinVar entries shown are assertions submitted by others, carrying the review level displayed alongside them."),
  B("It does not treat absence from a database as evidence of safety. Only 0.09% of the catalogue has a ClinVar record at all."),
  B("It does not describe any individual, because no row in the dataset describes an individual."),

  H2("1.4 Technology used"),
  table(["Layer", "Choice", "Why"], [
    ["VCF processing", "Python standard library only, run with python -I",
      "Isolated mode proves the pipeline needs no third-party package"],
    ["Storage", "SQLite files on disk", "No database server to install or run before a demonstration"],
    ["Web framework", "Flask 3.1.3",
      "FastAPI is installed but broken in this environment (it requires pydantic v2; pydantic 1.10.26 is present)"],
    ["Charts", "Chart.js, bundled at frontend/vendor/chart.umd.min.js",
      "The whole site works with no internet connection"],
    ["Front end", "Hand-written HTML, CSS and JavaScript",
      "No build step, no framework, no node_modules needed to run the site"],
    ["Machine learning", "scikit-learn 1.7.2", "Five model families compared against two baselines"],
  ], [1900, 3100, 4638]),

  H2("1.5 Verified state"),
  P("Every claim in this document is backed by code that was executed, not read."),
  table(["Test suite", "Tests", "Passed", "Evidence file"], [
    ["End-to-end system verification", "105", "105", "results/system_verification_report.json"],
    ["Prioritisation engine unit tests", "47", "47", "results/prioritization_test_report.json"],
    ["Machine-learning unit tests", "46", "46", "results/ml_test_report.json"],
    ["Total", "198", "198", "docs/TEST_REPORT.md"],
  ], [3400, 1000, 1100, 4138], { right: [1, 2], mono: [3] }),

  pageBreak(),
];

/* ---------------------------------------------------------- 2. navigation */

const s2 = [
  H1("2. Navigation structure"),

  H2("2.1 Screen layout"),
  P("The interface is a single HTML page with three regions:"),
  table(["Region", "Element", "Behaviour"], [
    ["Left sidebar", "aside.sidebar",
      "Brand mark, six labelled navigation groups, a live backend status pill, and a permanent reminder that the data is cohort-level. Fixed on desktop; collapses behind the ☰ button below 1000 px."],
    ["Main area", "main.main",
      "Holds all twelve page sections at once. The router shows exactly one and hides the rest, so switching pages never reloads anything."],
    ["Detail drawer", "aside.drawer",
      "Slides in from the right when any variant row is clicked. Hidden until then."],
  ], [1700, 1900, 6038]),

  H2("2.2 Sidebar groups and pages"),
  P("Twelve pages in six groups. The route in the second column is what appears in the address "
    + "bar after the # symbol."),
  table(["Group", "Page", "Route", "What it answers"], [
    ["Overview", "Dashboard", "#/", "What is in this dataset, at a glance?"],
    ["Overview", "Dataset Overview", "#/dataset", "Where did the file come from and what is in its header?"],
    ["Analysis", "Variant Statistics", "#/statistics", "How many of each variant class are there?"],
    ["Analysis", "Chromosome Analysis", "#/chromosomes", "How are variants distributed across the assembly?"],
    ["Analysis", "SNP & Indel Analysis", "#/snp-indel", "What does the substitution and indel profile look like?"],
    ["Annotation", "Annotation Overview", "#/annotation", "What gene, region and clinical context was added, and from where?"],
    ["Annotation", "Annotation Explorer", "#/annotation-explorer", "Which annotated variants match my gene / region / significance filter?"],
    ["Prioritisation", "Priority Overview", "#/priority", "How were variants ranked for research attention, and by which rules?"],
    ["Prioritisation", "Prioritised Variants", "#/priority-explorer", "Show me the variants in a category, with the rule that put them there."],
    ["Machine learning", "ML Experiment", "#/ml", "Does a trained model beat a single rule? (Answer: barely.)"],
    ["Data", "Variant Explorer", "#/explorer", "Let me search and page through the raw processed table."],
    ["Data", "Methodology", "#/methodology", "How were these numbers produced, and what are the limits?"],
  ], [1500, 2100, 2200, 3838], { mono: [2] }),

  H2("2.3 Elements present on every page"),
  table(["Element", "Where", "What it does"], [
    ["Brand block", "Sidebar, top", "DNA helix mark with the words GenomePredict / India. Not a link."],
    ["Navigation group labels", "Sidebar", "Overview, Analysis, Annotation, Prioritisation, Machine learning, Data. Plain labels, not clickable."],
    ["Navigation items", "Sidebar",
      "Twelve links. The active one is highlighted by the router from the current route."],
    ["Backend status pill", "Sidebar, bottom",
      "Shows checking… on load, then the result of GET /api/health. A coloured dot indicates whether the API answered."],
    ["Cohort-level reminder", "Sidebar, bottom",
      "“Cohort-level variant catalogue. No individual genotypes.” Visible on every page by design."],
    ["Menu button ☰", "Top-left, small screens only", "Opens and closes the sidebar below 1000 px."],
  ], [2100, 2300, 5238]),

  H2("2.4 How routing works"),
  P("Navigation is hash-based and entirely client-side. Clicking a sidebar link changes "
    + "window.location.hash; a hashchange handler hides every section whose id does not match "
    + "and shows the one that does, then calls that page's render function. Consequences worth "
    + "knowing during a demonstration:"),
  B("The browser Back and Forward buttons move between pages correctly."),
  B("Any page can be opened directly by its URL, for example http://127.0.0.1:8000/#/priority."),
  B("Reloading the page returns to the same view, not to the dashboard."),
  B("An unknown route falls back to the dashboard rather than showing an empty screen."),

  pageBreak(),
];

/* --------------------------------------------------------- 3. page by page */

function pageHead(n, name, route, source) {
  return [
    H2(n + " " + name),
    table(["Route", "Data source"], [[route, source]], [1800, 7838], { mono: [0], size: 18 }),
    spacer(),
  ];
}

const s3 = [].concat(
  [H1("3. Page-by-page walkthrough"),
   P("Each page below is documented in the same order: a screenshot of the running application, "
     + "what is on the page, and where every displayed figure comes from inside the project."),
   spacer()],

  /* ---- 3.1 dashboard ---- */
  pageHead("3.1", "Dashboard", "#/", "GET /api/summary, GET /api/chromosomes?contig_class=primary"),
  shot("01_dashboard.jpg", "Figure 1 — Dashboard. Hero banner, scope notice, six summary cards and two charts."),
  [H3("What is on this page")],
  [table(["Element", "Type", "Content and source"], [
    ["Hero banner", "Static block",
      "Project title, one-paragraph description, and four chips — Source file, Assembly, Variant records, Contigs — filled from /api/summary."],
    ["“What this dataset is”", "Blue notice",
      "Explains that the file is a catalogue of unique variant sites with no FORMAT column, no sample columns and no allele frequencies."],
    ["Dataset at a glance", "Six cards",
      "Total variant records 18,016,257 · SNVs 16,079,000 · Insertions 953,017 · Deletions 984,240 · Ti/Tv ratio 1.2255 · Primary assembly 17,125,998. Each card shows the count and its share."],
    ["Variant type composition", "Doughnut chart",
      "SNV / Insertion / Deletion / MNV / Complex. Hovering a segment shows the exact count and percentage of alleles."],
    ["Variants per chromosome", "Bar chart",
      "Record count for chromosomes 1–22, X, Y from /api/chromosomes."],
    ["Explore the platform", "Eleven tiles",
      "Shortcut links to every other page, each with a one-line description. Clicking a tile navigates to that page."],
  ], [2100, 1500, 6038])],
  [spacer(),
   PR([{ t: "Note on the numbers: " , b: true },
       { t: "MNV and Complex are both 0 in this dataset. That is a real result, not a missing value — every record in the file is either a single-base substitution or an indel with a shared anchor base." }]),
   pageBreak()],

  /* ---- 3.2 dataset ---- */
  pageHead("3.2", "Dataset Overview", "#/dataset", "GET /api/dataset"),
  shot("02_dataset_overview.jpg", "Figure 2 — Dataset Overview. Provenance read from the VCF header itself."),
  [H3("Panels on this page")],
  [table(["Panel", "Content"], [
    ["Provenance",
      "Resource name (IndiGenomes, IndiGen programme, CSIR–IGIB), the clingen.igib.res.in project page, the UCSC download URL the file came from, the publication DOI 10.1093/nar/gkaa923, and the file size 141,404,347 bytes."],
    ["File format and genome assembly",
      "VCF v4.1, file date 20200109, BioProject PRJNA663992, BioSample SAMN16191672, reference GCF_000001405.39, and the evidence used to conclude the build is GRCh38 / hg38."],
    ["What this file contains",
      "The eight column names, the single INFO field VRT with its full dbSNP description, and explicit statements that there is no FORMAT column, no sample column and no allele frequency field."],
    ["Processed outputs",
      "The files the pipeline wrote: variants.db (889,151,488 bytes), variant_statistics.json, chromosome_statistics.csv and variants_sample.csv (45,040 rows, a 1-in-400 extract)."],
    ["Data limitations",
      "Six stated limitations, including that no participant can be linked to any record and that variant classification is derived from REF/ALT string shapes."],
  ], [2300, 7338])],
  [spacer(),
   NOTE("Why a 1-in-400 extract?",
     "variants_sample.csv exists so the data can be opened in Excel during a demonstration. The "
     + "complete 18,016,257 records live in variants.db, which the website queries directly; "
     + "writing them all to CSV would produce an unusable multi-gigabyte file.", "EAF2FB"),
   pageBreak()],

  /* ---- 3.3 statistics ---- */
  pageHead("3.3", "Variant Statistics", "#/statistics", "GET /api/summary, GET /api/variant-types"),
  shot("03_variant_statistics.jpg", "Figure 3 — Variant Statistics. Counts from a single streaming pass over all records."),
  [H3("What is on this page")],
  [table(["Element", "Type", "Content"], [
    ["Six cards", "Cards",
      "Total records 18,016,257 · SNV 16,079,000 · Insertion 953,017 · Deletion 984,240 · MNV 0 · Complex 0, each with its share of alleles."],
    ["Variant classes", "Bar chart", "The same five counts on a bar scale, colour-coded by class."],
    ["dbSNP VRT codes", "Bar chart",
      "The VRT values actually present: code 1 (SNV) 16,079,000 and code 2 (DIV, deletion/insertion) 1,937,257."],
    ["Classification rules used", "Definition list",
      "The exact rule for each class, printed so the counts can be reproduced independently."],
    ["Records by assembly contig class", "Table",
      "primary 17,125,998 · alt 388,038 · random 253,249 · unplaced 246,887 · HLA 2,085, each with a definition and a share column."],
  ], [2200, 1500, 5938])],
  [spacer(), H3("The classification rules, as printed on the page")],
  [table(["Class", "Rule"], [
    ["SNV", "len(REF) == len(ALT) == 1, both single A/C/G/T bases"],
    ["Insertion", "len(ALT) > len(REF) and ALT begins with the REF anchor base"],
    ["Deletion", "len(REF) > len(ALT) and REF begins with the ALT anchor base"],
    ["MNV", "len(REF) == len(ALT) > 1 (multi-nucleotide substitution)"],
    ["Complex", "any other REF/ALT shape, including non-ACGT symbols"],
  ], [1600, 8038], { mono: [1] })],
  [spacer(),
   PR([{ t: "Independent cross-check. ", b: true },
       { t: "The pipeline's own classification (16,079,000 SNVs) agrees exactly with the dbSNP VRT code carried in the file (code 1 = 16,079,000). Two independent sources of truth produce the same number." }]),
   pageBreak()],

  /* ---- 3.4 chromosomes ---- */
  pageHead("3.4", "Chromosome Analysis", "#/chromosomes", "GET /api/chromosomes"),
  shot("04_chromosome_analysis.jpg", "Figure 4 — Chromosome Analysis with the contig-class and chart-mode controls."),
  [H3("Controls")],
  [table(["Control", "Options", "Effect"], [
    ["Contig class", "Primary (1–22, X, Y) · All contigs · Alternate haplotypes · Unlocalised (_random) · Unplaced (Un_) · HLA contigs",
      "Re-queries the API with contig_class=… and redraws both the chart and the table."],
    ["Chart", "Total records · Stacked by variant type",
      "Switches between one bar per contig and a bar split into SNV, Insertion and Deletion segments."],
  ], [1700, 4200, 3738])],
  [spacer(), H3("Output")],
  [table(["Element", "Content"], [
    ["Bar chart", "One bar per contig in the selected class. The title updates to match the selection."],
    ["Per-contig table",
      "Columns: Contig, Records, SNV, Insertion, Deletion, MNV, Complex and Share. Clicking any column heading sorts by it; clicking again reverses the order."],
  ], [2100, 7538])],
  [spacer(),
   PR([{ t: "Reading the chart: " , b: true },
       { t: "chromosome 1 and chromosome 2 carry the most variants, and chromosome Y the fewest among the primary contigs. This tracks chromosome length rather than anything biological about the cohort." }]),
   pageBreak()],

  /* ---- 3.5 snp indel ---- */
  pageHead("3.5", "SNP & Indel Analysis", "#/snp-indel", "GET /api/variant-types"),
  shot("05_snp_indel_analysis.jpg", "Figure 5 — SNP & Indel Analysis. Substitution spectrum and indel size profile."),
  [H3("Cards")],
  [table(["Card", "Value"], [
    ["SNVs", "16,079,000"],
    ["Transitions", "8,854,250"],
    ["Transversions", "7,224,750"],
    ["Ti/Tv ratio", "1.2255"],
    ["Insertions", "953,017 (49.2% of indels)"],
    ["Deletions", "984,240 (50.8% of indels)"],
  ], [3000, 6638], { right: [1] })],
  [spacer(), H3("Charts")],
  [table(["Chart", "Content"], [
    ["Substitution spectrum",
      "All twelve directed single-base substitutions, transitions highlighted. Largest: G>A 2,271,739, C>T 2,252,766, T>C 2,167,607, A>G 2,162,138."],
    ["Transitions vs transversions", "Two-slice comparison of the 8,854,250 / 7,224,750 split."],
    ["Indel length distribution",
      "Absolute length change, insertions and deletions combined, in buckets: 1 bp 667,001 · 2 bp 290,272 · 3 bp 175,443 · 4–5 bp 250,767 · 6–10 bp 227,403 · 11–20 bp 170,568 · 21–50 bp 131,464 · >50 bp 24,339."],
    ["Reference base composition at SNV sites",
      "A 3,705,729 · C 4,291,415 · G 4,337,502 · T 3,744,354."],
  ], [2500, 7138])],
  [spacer(),
   NOTE("What Ti/Tv means here.",
     "Ti/Tv is a standard quality indicator. Whole-genome variant sets typically sit near 2.0, "
     + "exome sets higher. The 1.2255 measured here is reported as it was computed; the page does "
     + "not reinterpret it or adjust it.", "EAF2FB"),
   pageBreak()],

  /* ---- 3.6 annotation overview ---- */
  pageHead("3.6", "Annotation Overview", "#/annotation", "GET /api/annotation/summary, GET /api/annotation/status"),
  shot("06_annotation_overview.jpg", "Figure 6 — Annotation Overview. Three annotation stages with their coverage."),
  [H3("Panels")],
  [table(["Panel", "Content"], [
    ["Annotation stages",
      "Gene and region (17,125,998 variants from Ensembl GTF release 116), ClinVar match (17,063 variants, GRCh38 file dated 2026-11-08) and VEP consequence (9,766 records via the Ensembl REST API), each with its coverage percentage."],
    ["Genomic region distribution",
      "Doughnut chart and a counts table: Intronic 9,840,238 · Intergenic 6,227,494 · Exonic UTR/non-coding 892,629 · Coding exon (CDS) 165,637."],
    ["What each region class means",
      "A plain-language definition of each of the four region classes, including the statement that Intergenic means no gene is annotated there, not that the position is unimportant."],
    ["Genes carrying the most catalogued variants",
      "Table of gene symbol, Ensembl ID, biotype and variant count. Top entries: RBFOX1 20,897 · CSMD1 20,430 · PTPRD 16,316 · CNTNAP2 12,929 · DLG2 12,661 · DMD 11,861."],
    ["ClinVar clinical significance",
      "Distribution across the 17,063 matched variants: Uncertain significance 10,228 · Likely benign 5,186 · Conflicting classifications 640 · Not provided 224 · Pathogenic 172 · Likely pathogenic 168 · Benign 159, and smaller classes."],
    ["ClinVar review status",
      "Review level, its meaning and the count: 1 star 14,017 · 2 star 2,528 · 0 star 249 · unmapped 224 · 3 star 45."],
    ["VEP consequence distribution",
      "Most severe consequence per variant, led by missense_variant and synonymous_variant, with the HIGH / MODERATE / LOW / MODIFIER impact split."],
    ["Evidence types used on this site",
      "States for each source whether it is a measurement, a submitted assertion or a computational prediction."],
    ["Annotation provenance",
      "The exact file names, release numbers, dates and endpoints used, so the annotation can be reproduced."],
    ["Annotation limitations", "What each annotation source cannot tell you."],
  ], [2500, 7138])],
  [spacer(),
   NOTE("The most important number on this page.",
     "17,063 of 18,016,257 variants have a ClinVar record — 0.09%. The other 99.91% are "
     + "unmatched, which means ClinVar holds no record for that exact allele. It is not evidence "
     + "that those variants are benign. The page says so in those words."),
   pageBreak()],

  /* ---- 3.7 annotation explorer ---- */
  pageHead("3.7", "Annotation Explorer", "#/annotation-explorer", "GET /api/annotation/variants, GET /api/annotation/genes"),
  shot("07_annotation_explorer.jpg", "Figure 7 — Annotation Explorer with its nine filters and results table."),
  [H3("Filters and controls")],
  [table(["Control", "Type", "Accepts"], [
    ["Chromosome", "Dropdown", "All, or any single contig (populated from /api/chromosome-list)"],
    ["Position from", "Number", "Lower bound of a coordinate range"],
    ["Position to", "Number", "Upper bound of a coordinate range"],
    ["Gene symbol", "Text with autocomplete",
      "A gene symbol or Ensembl ID. Suggestions come from /api/annotation/genes as you type."],
    ["Genomic region", "Dropdown", "All regions · Coding exon (CDS) · Exonic (UTR or non-coding) · Intronic · Intergenic"],
    ["Clinical significance", "Text", "Substring match, for example Pathogenic or Benign"],
    ["Rows", "Dropdown", "25 · 50 · 100 results per page"],
    ["Has ClinVar record", "Checkbox", "Restricts results to variants with a ClinVar assertion"],
    ["Has VEP result", "Checkbox", "Restricts results to variants with a VEP consequence"],
    ["Search", "Primary button", "Runs the query and resets to page 1"],
    ["Reset", "Button", "Clears every filter and reloads the unfiltered first page"],
  ], [2100, 2100, 5438])],
  [spacer(), H3("Results table")],
  [P("Columns: Chrom, Position, REF>ALT, Gene, Region, Consequence, ClinVar and Review. "
     + "Pagers appear above and below the table. Clicking any row opens the variant detail panel "
     + "described in Section 3.13."),
   P("An amber notice above the results explains how to read them: a gene name says where a "
     + "variant sits, not what it does, and a blank ClinVar column means no record exists for "
     + "that allele."),
   spacer(),
   PR([{ t: "Performance note. ", b: true },
       { t: "Gene search was originally measured at 4.75 s because filtering on the joined gene table made SQLite scan all 17 million annotation rows. Resolving the symbol to its index first lets a partial index do the work: 0.027 s, a 175× improvement, returning the same 416 BRCA2 variants." }]),
   pageBreak()],

  /* ---- 3.8 priority overview ---- */
  pageHead("3.8", "Priority Overview", "#/priority", "GET /api/priority/summary, GET /api/priority/rules"),
  shot("08_priority_overview.jpg", "Figure 8 — Prioritisation Overview. Category distribution and the rule book."),
  [H3("What “priority” means here")],
  [P("Research prioritisation: how much a variant merits further study given the evidence held. "
     + "It is not pathogenicity, not disease risk and not a clinical classification. The page "
     + "states this definition before showing any number.")],
  [H3("Category distribution, as displayed")],
  [table(["Category", "Variants", "Share", "What it means"], [
    ["High research priority", "1,215", "0.01%",
      "A reviewed ClinVar assertion of pathogenicity, an unresolved conflict between submitters, or a predicted protein-truncating consequence"],
    ["Moderate research priority", "160,965", "0.89%",
      "Weaker, unreviewed or ambiguous evidence — a missense prediction, an Uncertain-significance assertion, or an unassessed coding variant"],
    ["Low research priority", "897,665", "4.98%",
      "Evidence that points away from further study: a reviewed benign assertion, or a consequence with little expected effect"],
    ["Insufficient evidence", "16,956,412", "94.12%",
      "Only the variant's position is known. Nothing has assessed it, so no priority can be assigned"],
  ], [2200, 1300, 900, 5238], { right: [1, 2] })],
  [spacer(), H3("Panels on this page")],
  [table(["Panel", "Content"], [
    ["Priority category distribution", "Doughnut chart of the four categories above."],
    ["Evidence availability",
      "What evidence each variant actually had: ClinVar + VEP 7,939 · ClinVar only 9,124 · VEP only 1,827 · positional annotation only 17,107,108 · no annotation 890,259."],
    ["Which rule assigned each category",
      "Every rule with its category, what it matches, and how many variants it fired on."],
    ["Priority score distribution",
      "The additive score, computed only where ClinVar or VEP evidence exists. 18,890 variants carry a score."],
    ["Genes with the most high-priority variants", "Ranked table of gene symbol and count."],
    ["What each category means", "The four definitions quoted above, in full."],
    ["The rule book", "All fifteen rules in evaluation order. The first rule that matches wins."],
    ["Configuration in force",
      "Shows config/prioritization.json version 1.1 and lists any disabled rules (currently none), so the ranking is reproducible and adjustable."],
    ["Limitations of this prioritisation", "Why the ranking is not a clinical classification."],
  ], [2700, 6938])],
  [spacer(), H3("The rule book, with how often each rule fired")],
  [table(["Rule", "Category", "Fired on"], [
    ["H1_clinvar_pathogenic_reviewed", "High", "435"],
    ["H2_clinvar_conflicting_reviewed", "High", "640"],
    ["H3_vep_high_impact", "High", "140"],
    ["M1_clinvar_pathogenic_unreviewed", "Moderate", "16"],
    ["M2_vep_moderate_impact", "Moderate", "3,262"],
    ["M3_clinvar_uncertain_significance", "Moderate", "8,493"],
    ["M4_coding_exon_unassessed", "Moderate", "149,092"],
    ["M5_clinvar_unusable_in_coding_exon", "Moderate", "102"],
    ["L1_clinvar_benign_reviewed", "Low", "4,849"],
    ["L2_vep_low_or_modifier_impact", "Low", "846"],
    ["L3_utr_or_noncoding_exon", "Low", "891,940"],
    ["L4_clinvar_unusable_in_noncoding_exon", "Low", "30"],
    ["I1_positional_evidence_only", "Insufficient", "16,066,076"],
    ["I2_no_gene_annotation", "Insufficient", "890,259"],
    ["I4_clinvar_unusable_elsewhere", "Insufficient", "77"],
    ["I3_unclassified", "Insufficient", "0"],
  ], [4600, 2000, 3038], { mono: [0], right: [2] })],
  [spacer(),
   NOTE("Why I3_unclassified matters.",
     "I3 is the catch-all for a variant that no other rule could categorise. It fired 105 times "
     + "in an earlier run, which exposed three genuine gaps in the rule set — zero-star benign "
     + "assertions, HIGH-impact VEP calls in non-coding positional genes, and 224 ClinVar records "
     + "with no CLNSIG value. Rules M5, L4 and I4 were added to cover them. It now fires 0 times, "
     + "and that zero is the evidence that the rule set is complete.", "EAF2FB"),
   pageBreak()],

  /* ---- 3.9 prioritised variants ---- */
  pageHead("3.9", "Prioritised Variants", "#/priority-explorer", "GET /api/priority/variants"),
  shot("09_prioritised_variants.jpg", "Figure 9 — Prioritised Variant Explorer. Every row carries the rule that classified it."),
  [H3("Filters and controls")],
  [table(["Control", "Type", "Accepts"], [
    ["Priority category", "Dropdown", "High · Moderate · Low · Insufficient evidence · All categories (High is the default)"],
    ["Chromosome", "Dropdown", "All, or any single contig"],
    ["Position from / to", "Number × 2", "A coordinate range"],
    ["Gene symbol", "Text with autocomplete", "A gene symbol, with suggestions as you type"],
    ["Functional consequence", "Text", "Substring match on the VEP consequence term, for example missense"],
    ["Sort by", "Dropdown", "Priority score · Category · Position"],
    ["Rows", "Dropdown", "25 · 50 · 100"],
    ["Search / Reset", "Buttons", "Run the query, or clear every filter"],
  ], [2100, 2100, 5438])],
  [spacer(), H3("Results table")],
  [P("Ten columns: Priority, Score, Chrom, Position, REF>ALT, Gene, Consequence, ClinVar, Rule "
     + "and Evidence. The Rule column is what makes the ranking auditable — for any row on "
     + "screen you can say exactly which rule assigned the category and on what evidence."),
   NOTE("Priority means research attention, not risk.",
     "The page carries this warning above the table. A High category marks a variant worth a "
     + "closer look given the evidence held. It is not a pathogenicity call, not a disease "
     + "prediction, and says nothing about any individual — this dataset contains no genotypes."),
   pageBreak()],

  /* ---- 3.10 ml ---- */
  pageHead("3.10", "ML Experiment", "#/ml",
    "GET /api/ml/results, /api/ml/diagnostics, /api/ml/vep-coverage, /api/ml/validation, /api/ml/inspect"),
  shot("10_ml_experiment.jpg", "Figure 10 — ML Experiment, section A. The experiment is stated before any result is shown."),
  [P("This is the longest page on the site. It is organised into five lettered sections plus a "
     + "verdict banner at the top.")],
  [table(["Section", "Contains"], [
    ["Verdict banner",
      "“Does the model beat a single rule?” with the measured answer, shown before the detail rather than after it."],
    ["A. Experiment overview",
      "Task definition, how annotation coverage was fixed first, the measured annotation outcome, class distribution by chromosome, feature availability, and data integrity checks."],
    ["Leakage control",
      "Excluded features and why; the three feature sets evaluated; the pre-training diagnostic that measured how much a single feature reveals about the label."],
    ["B. Model evaluation",
      "The full results table, precision-recall curves, ROC curves, confusion matrices, and a harder check that holds out whole chromosomes."],
    ["C. Explainability", "Permutation importance on the held-out test set."],
    ["D. Model inspector", "An interactive form that runs the saved model on feature values you choose."],
    ["Limitations", "What the experiment does not establish, and the reproducibility record."],
  ], [2500, 7138])],
  [spacer()],
  shot("11_ml_model_comparison.jpg", "Figure 11 — ML Experiment, section B. All models and baselines on the same held-out test set."),
  [H3("The model inspector (section D)")],
  [P("Six inputs, then a Run model button:")],
  [table(["Input", "Options"], [
    ["VEP impact", "HIGH · MODERATE (default) · LOW · MODIFIER"],
    ["VEP consequence", "missense_variant · stop_gained · frameshift_variant · synonymous_variant · intron_variant · splice_donor_variant · 5_prime_UTR_variant · 3_prime_UTR_variant"],
    ["Variant type", "SNV · Insertion · Deletion"],
    ["Genomic region", "Coding exon · Exonic UTR/non-coding · Intronic · Intergenic"],
    ["Indel frame", "not_an_indel · frame_shifting · in_frame"],
    ["Length change", "A number from 0 to 200"],
  ], [2200, 7438])],
  [P("The page tells you how to use it: change only VEP impact, then change only the other "
     + "fields, and watch which one moves the output. The answer is visible in seconds, and it "
     + "is the same answer the permutation-importance chart gives."),
   NOTE("This is not a diagnostic tool.",
     "The inspector shows what the saved model outputs for a chosen set of feature values. It "
     + "says nothing about disease, nothing about pathogenicity, and nothing about any person. "
     + "The page states this immediately above the form."),
   pageBreak()],

  /* ---- 3.11 variant explorer ---- */
  pageHead("3.11", "Variant Explorer", "#/explorer", "GET /api/variants"),
  shot("12_variant_explorer.jpg", "Figure 12 — Variant Explorer. Direct, paged access to the processed variant table."),
  [H3("Filters and controls")],
  [table(["Control", "Type", "Accepts"], [
    ["Chromosome", "Dropdown", "All, or any single contig"],
    ["Position from", "Number", "Lower bound of a coordinate range"],
    ["Position to", "Number", "Upper bound of a coordinate range"],
    ["Variant type", "Dropdown", "All · SNV · Insertion · Deletion · MNV · Complex"],
    ["REF", "Text, max 30 chars", "An exact reference allele, for example A"],
    ["ALT", "Text, max 30 chars", "An exact alternate allele, for example G"],
    ["Rows", "Dropdown", "25 · 50 · 100 results per page"],
    ["Search", "Primary button", "Runs the query"],
    ["Reset", "Button", "Clears every field"],
  ], [2100, 2100, 5438])],
  [spacer(), H3("Results table")],
  [P("Eight columns: Chrom, Position, REF, ALT, Type, Length Δ, VRT and Variant ID. Chrom "
     + "and Position are sortable — click the heading to sort, click again to reverse. Pagers "
     + "sit above and below the table, and the heading reports how many rows matched. Clicking a "
     + "row opens the variant detail panel."),
   PR([{ t: "Input validation. ", b: true },
       { t: "page=0 and page_size=0 are rejected with HTTP 400 rather than being silently replaced by a default. This was a real bug found during Phase 6 verification — the original code used arg_int(...) or 1, which turns an explicit 0 into the default so the range check never fired." }]),
   pageBreak()],

  /* ---- 3.12 methodology ---- */
  pageHead("3.12", "Methodology", "#/methodology", "GET /api/dataset, GET /api/annotation/summary"),
  shot("13_methodology.jpg", "Figure 13 — Methodology & Limitations."),
  [H3("Panels")],
  [table(["Panel", "Content"], [
    ["About the IndiGenomes dataset", "Origin, programme, publication and what the resource is."],
    ["Processing methodology", "How the gzip file was streamed, what was counted, and in what order."],
    ["Variant classification rules", "The same five rules printed on the Statistics page."],
    ["Cohort-level records vs individual-level genotype data",
      "A side-by-side comparison table showing what each kind of file contains and what each supports. This is the panel that explains why phenotype prediction is not possible here."],
    ["Limitations", "The six dataset limitations, stated as properties of the data."],
    ["Annotation approach, and why these tools",
      "A table of tool, advantages, limitations in this context and the decision taken — so the choice of Ensembl GTF, ClinVar and VEP is defended rather than assumed."],
    ["Reproducing these results", "The commands that regenerate every figure on the site."],
  ], [2700, 6938])],
  [pageBreak()],

  /* ---- 3.13 drawer ---- */
  [H2("3.13 Variant detail panel")],
  [P("Not a navigation item. It slides in from the right when a row is clicked in the Variant "
     + "Explorer, the Annotation Explorer or the Prioritised Variant Explorer, and it is the "
     + "single place where everything known about one variant appears together.")],
  shot("14_variant_detail_panel.jpg", "Figure 14 — Variant detail panel, opened from a results row."),
  [H3("Sections of the panel")],
  [table(["Section", "Fields"], [
    ["Present in the source dataset",
      "Variant ID, Chromosome, Position, REF, ALT, QUAL, FILTER, INFO VRT and the VRT meaning. A missing value here reads “not present in file”."],
    ["Derived by this pipeline",
      "Variant type, REF length, ALT length, Length change, Substitution and Contig class. A missing value here reads “not applicable to this variant type”."],
    ["Research priority",
      "The category, the score, the rule that assigned it and the evidence behind it — read from prioritization.db."],
    ["Annotation from external databases",
      "Gene, biotype, region, ClinVar significance and review level, VEP consequence, impact, SIFT and PolyPhen-2 where present, each labelled with its source."],
    ["Not available in this dataset",
      "An explicit list of what cannot be shown, so an empty field is never mistaken for a negative finding."],
    ["Nearby variants (±1 kb)",
      "A table of Position, REF>ALT, Type and signed Distance for other catalogued variants within one kilobase."],
  ], [2700, 6938])],
  [spacer(),
   P("The panel closes with the × button or by clicking the dimmed backdrop. The two source "
     + "sections are separated deliberately: a reader can always tell which values came out of "
     + "the file and which were computed by this project.")],
  [pageBreak()],
);

/* ------------------------------------------------------- 4. data pipeline */

const s4 = [
  H1("4. Data processing pipeline"),
  P("Five stages run offline, each writing its own files. No stage overwrites the one before it, "
    + "and the original dataset is never modified."),
  img(path.join(DIAG, "dataflow.png"), 620, 547),
  caption("Figure 15 — The processing pipeline, from source VCF to dashboard."),

  H2("4.1 The stages"),
  table(["#", "Stage", "Command", "Writes"], [
    ["—", "Source dataset", "(not executed)",
      "IndiGenomes_Variants.vcf.gz, 141,404,347 bytes, opened read-only"],
    ["1", "VCF processing", "python -I src/data_processing/process_vcf.py",
      "variants.db · variant_statistics.json · chromosome_statistics.csv · variants_sample.csv"],
    ["2", "Annotation", "python run_annotation.py",
      "annotations.db · three annotation summary JSON files"],
    ["3", "Prioritisation", "python -I src/prioritization/run_prioritization.py",
      "prioritization.db · prioritization_summary.json · prioritized_variants.csv"],
    ["4", "VEP extension", "python -I src/annotation/extend_vep_labelled.py",
      "appends to annotations.db · vep_coverage_report.json"],
    ["5", "ML experiment", "python src/ml/experiment.py",
      "ml_experiment_results.json · models/variant_classifier_v1.joblib"],
  ], [500, 1700, 3400, 4038], { mono: [2] }),
  spacer(),
  NOTE("Two Python invocation styles, and why.",
    "Stages 1 to 4 use the standard library only and are run with python -I (isolated mode), "
    + "which proves they need no third-party package. Stage 5 and the web server need scikit-learn "
    + "and Flask from per-user site-packages, which -I hides, so they must be run with plain "
    + "python. Using -I for them gives ModuleNotFoundError.", "EAF2FB"),

  H2("4.2 Stage 1 — VCF processing"),
  P("The gzip file is streamed line by line; nothing is loaded into memory whole. Each record's "
    + "REF and ALT strings are classified, counted and written to SQLite. Total runtime: 206.6 "
    + "seconds, of which 165.6 seconds is parsing."),
  table(["Measurement", "Result"], [
    ["Records read", "18,016,257"],
    ["Alternate alleles", "18,016,257"],
    ["Multiallelic records", "0"],
    ["Malformed or skipped records", "0"],
    ["Distinct contigs seen", "630"],
    ["Records on the primary assembly", "17,125,998"],
    ["Database written", "dataset/processed/variants.db, 889,151,488 bytes"],
  ], [3600, 6038]),

  H2("4.3 Stage 2 — Gene, region and clinical annotation"),
  P("Three independent sources are used, and the website labels each one by the kind of evidence "
    + "it provides."),
  table(["Source", "Release / date", "Method", "Result"], [
    ["Ensembl GTF", "Release 116, GRCh38", "Interval overlap against gene, exon and CDS intervals",
      "17,125,998 variants annotated across 78,696 genes; 56,492 genes carry at least one variant"],
    ["NCBI ClinVar", "GRCh38 file dated 2026-11-08", "Exact match on CHROM, POS, REF and ALT",
      "17,063 of 18,016,257 matched (0.09%); 13,319 positions matched coordinate but not allele"],
    ["Ensembl VEP", "REST API, release 116", "Consequence prediction against transcript models",
      "9,766 records after the Phase 5B extension"],
  ], [1700, 1900, 2800, 3238]),
  spacer(),
  P("Only the primary assembly (chromosomes 1–22, X, Y) is gene-annotated. The 890,259 "
    + "records on alt, random, unplaced and HLA contigs have UCSC-style names with no counterpart "
    + "in the Ensembl GTF, so no gene annotation is attempted for them. That is recorded as a "
    + "known gap, not silently dropped."),

  H2("4.4 Stage 3 — Research prioritisation"),
  P("Fifteen ordered rules; the first rule that matches assigns the category. An additive score "
    + "is computed only where ClinVar or VEP evidence exists, as an ordering aid within a "
    + "category — 18,890 variants carry one. The rule set lives in config/prioritization.json "
    + "(version 1.1) and individual rules can be disabled without editing code. All 18,016,257 "
    + "variants were evaluated; the full rule-by-rule counts are in Section 3.8."),

  H2("4.5 Stage 4 — VEP coverage extension"),
  P("The first VEP pass covered a deterministic subset of 4,970 variants, which left most "
    + "ClinVar-labelled variants without a consequence call and concentrated coverage on "
    + "chromosomes 1 and 2. Before any model was trained, coverage was extended:"),
  table(["Measurement", "Before", "After"], [
    ["VEP records in the database", "5,170", "9,766"],
    ["Labelled variants with a VEP call", "1,149 of 5,944", "5,944 of 5,944"],
    ["Labelled coverage", "19.3%", "100.0%"],
    ["Chromosomes with full coverage", "2 (chr1, chr2)", "All 23"],
    ["Failed chunks", "—", "0"],
  ], [4200, 2700, 2738], { right: [1, 2] }),
  spacer(),
  P("The extension appends only; it never drops or rewrites an existing record. Because the "
    + "annotation layer changed, Stage 3 had to be re-run — verification check 46 exists "
    + "specifically to detect that mismatch."),
  pageBreak(),
];

/* --------------------------------------------------------------- 5. the ML */

const s5 = [
  H1("5. Machine learning component"),

  H2("5.1 The question actually asked"),
  P("Phenotype prediction is impossible with this dataset, so a different and answerable "
    + "question was posed: given a variant's functional annotation, can a trained model predict "
    + "its ClinVar classification better than a single hand-written rule? This is a methodological "
    + "question, and it has a measurable answer."),

  H2("5.2 The labelled dataset"),
  table(["Property", "Value"], [
    ["Labelled variants", "5,944"],
    ["Pathogenic / likely pathogenic", "457"],
    ["Benign / likely benign", "5,487"],
    ["Class imbalance", "12.01 : 1"],
    ["Majority-class accuracy", "0.9231"],
    ["Distinct genes", "2,486"],
    ["Genes carrying a pathogenic label", "362"],
    ["Chromosomes represented", "23"],
    ["Label source", "NCBI ClinVar CLNSIG"],
  ], [4200, 5438]),
  spacer(),
  P("Variants of uncertain significance and variants with conflicting assertions were excluded "
    + "rather than forced into a class, so nothing in this experiment applies to them."),

  H2("5.3 Leakage control"),
  P("Seven feature families were excluded before training. Each exclusion has a stated reason."),
  table(["Excluded", "Why"], [
    ["CLNSIG", "This is the label itself"],
    ["MC (ClinVar molecular consequence)",
      "Shipped inside the ClinVar record alongside the label. Measured at 0.6435 normalised mutual information and 96.8% single-rule accuracy — it restates the label"],
    ["CLNVC (ClinVar variant type)", "Supplied with the ClinVar record rather than derived independently"],
    ["CLNREVSTAT / review stars", "A property of the assertion and its reviewers, not of the variant"],
    ["CLNDN (reported conditions)", "Present only for variants asserted to cause a condition — near-perfect label leakage"],
    ["Gene identity", "Would let the model memorise which genes get sequenced and submitted, which is the ascertainment bias itself. Gene is used only to group the splits"],
    ["ClinVar variation / allele ID", "Record identifiers carry no biology and correlate with submission era"],
  ], [2800, 6838]),
  spacer(),
  P("The train/test split is StratifiedGroupKFold grouped by gene, because 246 genes carry both "
    + "a pathogenic and a benign label and a random split would place near-identical variants on "
    + "both sides. The result: 4,839 training variants (390 positive), 1,105 test variants (67 "
    + "positive), and zero genes shared between the two sides."),

  H2("5.4 Feature sets"),
  table(["Set", "Features", "Leakage risk"], [
    ["Context only (no VEP)", "variant type, genomic region, gene biotype, indel frame, length change, overlapping-gene count", "None"],
    ["Context + VEP consequence", "the above plus VEP consequence term and impact rating",
      "Indirect — collinear with the label via ClinVar submission practice"],
    ["+ SIFT / PolyPhen-2", "the above plus SIFT and PolyPhen-2 predictions",
      "Circular — both are pathogenicity predictors trained on curated variant sets, so using them to predict ClinVar is self-referential"],
  ], [2300, 4400, 2938]),

  H2("5.5 Results on the held-out test set"),
  P("Five model families × three feature sets, against two baselines. PR-AUC is the primary "
    + "metric because the classes are imbalanced 12:1. The baselines come first, because they are "
    + "what any model has to beat."),
  table(["Model", "Feature set", "Prec", "Recall", "F1", "PR-AUC", "vs 1-rule"], [
    ["Majority baseline", "—", "0.0000", "0.0000", "0.0000", "0.0606", "—"],
    ["One rule: VEP impact = HIGH", "vep_impact only", "1.0000", "0.8209", "0.9016", "0.8749", "—"],
    ["Logistic regression", "Context only", "1.0000", "0.2388", "0.3855", "0.3125", "−0.5625"],
    ["Random forest", "Context only", "0.8889", "0.2388", "0.3765", "0.2915", "−0.5834"],
    ["Gradient boosting", "Context only", "0.7619", "0.2388", "0.3636", "0.2917", "−0.5832"],
    ["Logistic regression", "Context + VEP", "1.0000", "0.8209", "0.9016", "0.8834", "+0.0085"],
    ["Random forest", "Context + VEP", "1.0000", "0.8209", "0.9016", "0.8899", "+0.0151"],
    ["Gradient boosting", "Context + VEP", "1.0000", "0.8209", "0.9016", "0.8881", "+0.0133"],
    ["Decision tree", "Context + VEP", "1.0000", "0.8209", "0.9016", "0.8862", "+0.0113"],
    ["SVM (RBF)", "Context + VEP", "0.3457", "0.9701", "0.5098", "0.6679", "−0.2070"],
    ["Logistic regression", "+ SIFT / PolyPhen", "0.8611", "0.9254", "0.8921", "0.9532", "+0.0783"],
    ["Random forest", "+ SIFT / PolyPhen", "0.7949", "0.9254", "0.8552", "0.9461", "+0.0713"],
  ], [2300, 1900, 900, 950, 900, 1000, 1688], { right: [2, 3, 4, 5, 6], size: 17 }),
  spacer(),
  NOTE("Read the fourth, fifth and sixth columns of the “Context + VEP” rows.",
    "Four different model families — logistic regression, random forest, gradient boosting and "
    + "a decision tree — reproduce the one rule's precision, recall and F1 to four decimal "
    + "places. They are not learning something the rule missed. They are rediscovering the rule."),

  H2("5.6 The verdict"),
  P("Excluding the circular SIFT / PolyPhen-2 feature set, the best model improves on the "
    + "one-rule baseline by +0.0151 PR-AUC. That is not a meaningful improvement, and the site "
    + "says so in those words."),
  table(["Measurement", "Value"], [
    ["One-rule baseline PR-AUC", "0.8749"],
    ["Best model PR-AUC (non-circular)", "0.8899"],
    ["Improvement", "+0.0151"],
    ["Meaningful improvement?", "No"],
  ], [4600, 5038]),
  spacer(),
  P("The interpretation recorded in the results file: the labels are largely explained by "
    + "consequence class, which reflects how variants are submitted to ClinVar rather than what "
    + "makes them pathogenic."),

  H2("5.7 Explainability"),
  P("Permutation importance on the held-out test set, scored by PR-AUC, for a random forest on "
    + "the Context + VEP feature set:"),
  table(["Feature", "Importance"], [
    ["vep_impact", "+0.7294"],
    ["vep_consequence", "+0.0750"],
    ["n_genes", "+0.0033"],
    ["gene_biotype", "0.0000"],
    ["abs_length_change", "−0.0019"],
    ["variant_type", "−0.0020"],
    ["indel_frame", "−0.0024"],
    ["region_label", "−0.0081"],
  ], [4600, 5038], { right: [1], mono: [0] }),
  spacer(),
  P("One feature carries the model. Everything else sits at zero or below it. Negative "
    + "importance means shuffling the feature made the model marginally better — it was noise."),

  H2("5.8 A harder check"),
  P("Holding out entire chromosomes 1 and 2 rather than splitting by gene gives PR-AUC 0.9070 "
    + "against a one-rule baseline of 0.8909 on the same split — the same conclusion under a "
    + "harder test."),

  H2("5.9 What was saved, and what was not used"),
  table(["Item", "Decision"], [
    ["Saved model", "models/variant_classifier_v1.joblib, 6,448 bytes — logistic regression on Context + VEP"],
    ["Why logistic regression", "The most interpretable candidate, and within noise of the others. There is no case for shipping a less transparent model for no measurable gain"],
    ["XGBoost", "Not installed. GradientBoostingClassifier substitutes; both are gradient-boosted tree ensembles and the difference is far smaller than the gap between every model and the one-rule baseline"],
    ["SHAP", "Not installed. Permutation importance answers the same question for this model"],
    ["Reproducibility", "random_state 42 · Python 3.14.4 · scikit-learn 1.7.2 · numpy 2.3.4 · pandas 2.3.3"],
  ], [2400, 7238]),
  spacer(),
  NOTE("A negative result, reported as one.",
    "The experiment did not produce a useful classifier, and the website does not pretend it "
    + "did. It reports the measurement, the baseline it failed to beat, and the reason — which "
    + "is a finding about how curated variant databases are built, not a software failure."),
  pageBreak(),
];

/* ------------------------------------------------------- 6. architecture */

const s6 = [
  H1("6. System architecture"),
  P("One Flask process serves both the JSON API and the web pages on port 8000. There is no "
    + "database server, no build step and no external service call at request time."),
  img(path.join(DIAG, "architecture.png"), 620, 512),
  caption("Figure 16 — System architecture. Arrows into the data store run one way: the web application only reads."),

  H2("6.1 Components"),
  table(["Layer", "Component", "Detail"], [
    ["Client", "Web browser",
      "frontend/index.html, app.js (123 KB), styles.css, and Chart.js bundled at frontend/vendor/chart.umd.min.js"],
    ["Server", "Flask application", "src/api/app.py, launched by run.py — 25 JSON endpoints"],
    ["Server", "Static routes", "GET / serves index.html; GET /static/<path> serves the rest of frontend/"],
    ["Server", "Model loader", "joblib, lazy and cached, behind /api/ml/inspect"],
    ["Data", "variants.db", "848 MB · 18,016,257 rows"],
    ["Data", "annotations.db", "518 MB · genes, clinvar and vep tables"],
    ["Data", "prioritization.db", "501 MB · 18,016,257 rows"],
    ["Data", "JSON summaries", "dataset/processed/*.json and models/*.joblib"],
  ], [1200, 2200, 6238]),

  H2("6.2 API endpoints"),
  P("All twenty-five return JSON. Every one is covered by an automated verification check "
    + "(checks 67–93 of the system verification report)."),
  table(["Group", "Endpoint", "Returns"], [
    ["Core", "/api/health", "Readiness of the backend and the databases behind it"],
    ["Core", "/api/stats", "Raw contents of variant_statistics.json"],
    ["Core", "/api/dataset", "Provenance, header fields and processed outputs"],
    ["Core", "/api/summary", "The headline counts used by the dashboard cards"],
    ["Core", "/api/chromosomes", "Per-contig counts; accepts contig_class"],
    ["Core", "/api/chromosome-list", "Contig names, used to fill the dropdowns"],
    ["Core", "/api/variant-types", "Class counts, substitution spectrum and indel distribution"],
    ["Core", "/api/variants", "Paged, filtered query over the variant table"],
    ["Core", "/api/variant", "One variant by chrom, pos, ref and alt, plus nearby variants"],
    ["Annotation", "/api/annotation/status", "Whether the annotation database is present and complete"],
    ["Annotation", "/api/annotation/summary", "Region, gene, ClinVar and VEP distributions"],
    ["Annotation", "/api/annotation/genes", "Gene symbol lookup for the autocomplete fields"],
    ["Annotation", "/api/annotation/variants", "Paged, filtered query over annotated variants"],
    ["Annotation", "/api/annotation/variant", "Full annotation for one variant"],
    ["Priority", "/api/priority/status", "Whether the prioritisation database is present and current"],
    ["Priority", "/api/priority/summary", "Category counts, evidence tiers and rule-level counts"],
    ["Priority", "/api/priority/rules", "The fifteen rules in evaluation order"],
    ["Priority", "/api/priority/variants", "Paged, filtered query over prioritised variants"],
    ["Priority", "/api/priority/variant", "Priority, score, rule and evidence for one variant"],
    ["ML", "/api/ml/status", "Whether the experiment results and model file are present"],
    ["ML", "/api/ml/results", "The full experiment record"],
    ["ML", "/api/ml/diagnostics", "The pre-training leakage diagnostics"],
    ["ML", "/api/ml/vep-coverage", "The before/after VEP coverage report"],
    ["ML", "/api/ml/validation", "Final-state annotation validation"],
    ["ML", "/api/ml/inspect", "Runs the saved model on supplied feature values"],
  ], [1300, 3000, 5338], { mono: [1], size: 17 }),

  H2("6.3 Design decisions worth defending"),
  table(["Decision", "Reason"], [
    ["SQLite, opened with PRAGMA query_only = ON",
      "The web application physically cannot write to the data it displays"],
    ["ATTACH DATABASE with a bound parameter",
      "The project path contains spaces, and a file: URI is not interpreted unless the connection is opened in URI mode"],
    ["Partial indexes on the annotation tables",
      "Lets a gene lookup use an index instead of scanning 17 million rows — the 175× speed-up in Section 3.7"],
    ["Chart.js vendored locally", "The entire site works offline"],
    ["No front-end framework", "No build step, so the site runs from a clean checkout with Flask alone"],
    ["Flask rather than FastAPI",
      "FastAPI 0.125 is installed but requires pydantic v2, while pydantic 1.10.26 is present. Changing the Python environment before a demonstration was not worth the risk"],
  ], [3200, 6438]),
  pageBreak(),
];

/* ----------------------------------------------------------- 7. workflow */

const s7 = [
  H1("7. User workflow"),

  H2("7.1 First visit"),
  NUM("Open http://127.0.0.1:8000. The dashboard loads and the sidebar status pill turns from “checking…” to the result of the health check."),
  NUM("Read the blue notice. It states what the dataset is before any figure is interpreted."),
  NUM("Scan the six cards for scale: 18 million records, 16 million of them SNVs."),
  NUM("Use the tiles at the bottom, or the sidebar, to go deeper."),

  H2("7.2 A demonstration route that works"),
  P("Roughly ten minutes, moving from what the data is, through what was added to it, to what "
    + "could and could not be concluded from it."),
  table(["Step", "Page", "Point to make"], [
    ["1", "Dashboard", "Scale of the dataset, and that it is a catalogue of sites rather than people"],
    ["2", "Dataset Overview", "Provenance is read from the file's own header, not typed in"],
    ["3", "Variant Statistics", "The pipeline's classification agrees exactly with the dbSNP VRT codes in the file"],
    ["4", "SNP & Indel Analysis", "The substitution spectrum and Ti/Tv ratio behave as a real variant set should"],
    ["5", "Annotation Overview", "Three external sources, and the fact that only 0.09% has a ClinVar record"],
    ["6", "Annotation Explorer", "Search a familiar gene — BRCA2 returns 416 variants in under a tenth of a second"],
    ["7", "Priority Overview", "Fifteen transparent rules, and 94% of the catalogue honestly marked “insufficient evidence”"],
    ["8", "Prioritised Variants", "Every row names the rule that classified it"],
    ["9", "ML Experiment", "The negative result, and the model inspector showing one feature carries everything"],
    ["10", "Methodology", "Why phenotype prediction was ruled out on evidence"],
  ], [700, 2200, 6738]),

  H2("7.3 Looking up one variant"),
  NUM("Go to Variant Explorer, Annotation Explorer or Prioritised Variants."),
  NUM("Filter by chromosome, coordinate range, gene or any other control on that page, then press Search."),
  NUM("Click the row. The detail panel opens on the right."),
  NUM("Read the panel top to bottom: what the file said, what this pipeline derived, what priority was assigned and by which rule, what external databases added, what is not available at all, and which other variants sit within a kilobase."),
  NUM("Close with × or by clicking the dimmed backdrop. The results list is still where you left it."),

  H2("7.4 Questions the site is built to answer"),
  table(["Question", "Where to go"], [
    ["How many variants of each class are there?", "Variant Statistics"],
    ["Which chromosome carries the most?", "Chromosome Analysis"],
    ["What does gene X look like in this cohort?", "Annotation Explorer, gene symbol field"],
    ["Which variants have a reviewed pathogenic assertion?", "Prioritised Variants, category High"],
    ["Why was this variant given that priority?", "Click the row — the Rule column and the detail panel"],
    ["Does the machine-learning model actually work?", "ML Experiment — the verdict banner answers first"],
    ["Can this predict someone's disease risk?", "Methodology — the answer is no, and it explains why"],
  ], [4600, 5038]),
  pageBreak(),
];

/* ------------------------------------------------------- 8. installation */

const s8 = [
  H1("8. Installation and running"),

  H2("8.1 Prerequisites"),
  table(["Requirement", "Detail"], [
    ["Python", "3.10 or newer (developed on 3.14.4)"],
    ["Flask", "3.1.3 — required to serve the site"],
    ["scikit-learn, numpy, pandas, scipy, joblib", "Required only to re-run the Phase 5 experiment, not to view the site"],
    ["Internet", "Not required. Chart.js is bundled locally and every figure is pre-computed"],
    ["Disk", "About 3.1 GB for dataset/ and models/"],
    ["Browser", "Any current browser"],
  ], [3000, 6638]),

  H2("8.2 Installing the dependencies"),
  CODE("pip install -r requirements.txt"),
  P("Stages 1 to 4 of the pipeline need nothing from that file — they are standard-library only."),

  H2("8.3 Starting the website"),
  P("The simplest route on Windows is the batch file in the project root. Double-click it, or "
    + "from a terminal in the project folder:"),
  CODE(".\\start.bat"),
  P("Equivalently, start it directly with Python:"),
  CODE("python run.py"),
  P("Either way the site is served at http://127.0.0.1:8000 and the browser opens automatically. "
    + "Press Ctrl+C in the terminal to stop it."),
  spacer(),
  P("start.bat checks four things before starting, and stops with a readable message if any "
    + "fails, rather than leaving a half-started server:"),
  table(["#", "Guard", "Fails when"], [
    ["1", "Python is on PATH", "python is not installed or not on PATH"],
    ["2", "Flask is importable", "pip install -r requirements.txt has not been run"],
    ["3", "The processed dataset exists", "variants.db or variant_statistics.json is missing"],
    ["4", "Port 8000 is free", "Another process is already listening on 8000"],
  ], [500, 3000, 6138]),
  spacer(),
  NOTE("run.py refuses to start without the processed dataset.",
    "This is deliberate. It means the website can never display anything that was not computed "
    + "from the real source file.", "EAF2FB"),

  H2("8.4 Re-running the pipeline from scratch"),
  P("Only needed if the processed files are deleted. The stages must run in this order, and "
    + "stages 2 and 4 need an internet connection."),
  CODE("python -I src/data_processing/process_vcf.py"),
  CODE("python run_annotation.py"),
  CODE("python -I src/prioritization/run_prioritization.py"),
  CODE("python -I src/annotation/extend_vep_labelled.py"),
  CODE("python -I src/prioritization/run_prioritization.py"),
  CODE("python src/ml/experiment.py"),
  P("Stage 3 appears twice on purpose: the VEP extension changes the annotation layer, so the "
    + "prioritisation must be recomputed afterwards or the two will disagree — which "
    + "verification check 46 detects."),

  H2("8.5 Re-running the tests"),
  CODE("python src/verify_system.py"),
  CODE("python src/prioritization/test_prioritization.py"),
  CODE("python src/ml/test_ml.py"),
  P("Expected: 105, 47 and 46 checks respectively, all passing."),

  H2("8.6 Troubleshooting"),
  table(["Symptom", "Cause", "Fix"], [
    ["ModuleNotFoundError: No module named 'flask'", "Dependencies not installed", "pip install -r requirements.txt"],
    ["ModuleNotFoundError when running an ML script", "python -I was used; isolated mode hides per-user site-packages", "Run ML scripts with plain python"],
    ["start.bat reports port 8000 in use", "An earlier server is still running", "Close the other terminal, or stop the process holding the port"],
    ["“Processed dataset is missing”", "The pipeline has not been run", "Follow Section 8.4"],
    ["A database read fails intermittently", "OneDrive is syncing and briefly returns a partially materialised file",
      "Right-click the project folder in File Explorer and choose “Always keep on this device”"],
    ["start.bat not found", "cmd does not search the current directory", "Use .\\start.bat, or the full path"],
  ], [2700, 3400, 3538]),
  pageBreak(),
];

/* -------------------------------------------------------- 9. limitations */

const s9 = [
  H1("9. Limitations and future enhancements"),

  H2("9.1 Implemented and verified"),
  table(["Module", "What it does", "Verified by"], [
    ["src/data_processing/process_vcf.py", "Streams and classifies 18,016,257 records", "Checks 21–26, 40"],
    ["src/annotation/fetch_sources.py", "Downloads Ensembl GTF 116 and ClinVar with checksums", "Checks 53–55"],
    ["src/annotation/annotate_genes.py", "Gene, biotype and region for 17,125,998 variants", "Check 41"],
    ["src/annotation/annotate_clinvar.py", "Exact-allele ClinVar match — 17,063 matched", "Check 42"],
    ["src/annotation/annotate_vep.py", "VEP consequences via the Ensembl REST API", "Check 43"],
    ["src/annotation/verify_annotation.py", "Independent re-check against the source databases", "12/12 ClinVar and 5/5 gene calls agree"],
    ["src/prioritization/", "Rule-based prioritisation of all 18,016,257 variants", "Checks 44–46 plus 47 unit tests"],
    ["src/ml/diagnose_features.py", "Pre-training leakage and bias diagnostics", "ml_feature_diagnostics.json"],
    ["src/annotation/extend_vep_labelled.py", "VEP coverage of labelled variants, 19.3% to 100%", "vep_coverage_report.json"],
    ["src/ml/experiment.py", "Five model families × three feature sets", "Checks 59–66 plus 46 unit tests"],
    ["src/api/app.py", "25 JSON endpoints over the processed data", "Checks 67–93"],
    ["frontend/", "Twelve-page single-page dashboard", "Manual browser verification, desktop and 375 px"],
  ], [2900, 3600, 3138], { mono: [0], size: 17 }),

  H2("9.2 Not implemented"),
  P("Stated plainly rather than presented as finished."),
  table(["Item", "Status", "Why"], [
    ["Phenotype prediction", "Not possible",
      "The catalogue has no FORMAT column, no sample columns, no participant IDs, no genotypes and no phenotypes. Ruled out on measured evidence in Phase 5"],
    ["Unsupervised gene-profile clustering", "Proposed, not implemented",
      "Offered as a secondary Phase 5 analysis; never approved, so never built"],
    ["XGBoost", "Not used", "Not installed. GradientBoostingClassifier substitutes"],
    ["SHAP explainability", "Not used", "Not installed. Permutation importance used instead"],
    ["Automated UI tests", "Not implemented",
      "Browser checks were performed manually. The API beneath the UI has 27 automated endpoint checks"],
    ["Deployment / hosting", "Not implemented",
      "A single-user local research tool. Flask's development server is used and is not suitable for public hosting"],
    ["User accounts, saved queries, data upload", "Not implemented", "Outside the scope of the project as specified"],
  ], [2700, 2100, 4838]),

  H2("9.3 Scientific limitations"),
  P("These are properties of the data, not defects in the software."),
  H3("The source dataset"),
  B("A cohort-level catalogue of unique variant sites, not individual genotypes. No row describes a person."),
  B("No allele frequencies — the only INFO field is VRT."),
  B("890,259 records sit on alt, random, unplaced and HLA contigs with no Ensembl counterpart, so they carry no gene annotation."),
  H3("Annotation"),
  B("Gene assignment is positional overlap. It says where a variant sits, not what it does."),
  B("Absence from ClinVar is not evidence of benignity. Only 0.09% of the catalogue has a ClinVar record."),
  B("ClinVar entries are submitted assertions carrying a review level, not proof."),
  B("SIFT and PolyPhen-2 are computational predictions and apply only to missense substitutions, so they are missing for roughly 90% of variants."),
  H3("Prioritisation"),
  B("Research prioritisation, not pathogenicity. 94.12% of variants land in “Insufficient evidence” — the honest outcome, since most variants have no assessment."),
  H3("Machine learning"),
  B("The result is negative and reported as such: +0.0151 PR-AUC over a one-rule baseline."),
  B("Four model families reproduced the one rule's recall (0.8209) and F1 (0.9016) exactly."),
  B("The labels largely re-encode consequence class through ClinVar submission practice. Models learn how variants get submitted, not what makes them pathogenic."),
  B("Variants of uncertain significance (10,228) and conflicting assertions (640) were excluded, so nothing here applies to them."),
  spacer(),
  NOTE("No clinical validity. No disease prediction. No diagnostic use.",
    "Nothing on this website, and nothing in this document, should be used to make a clinical "
    + "decision about any person.", "FDE8E8"),

  H2("9.4 Operational constraints"),
  table(["Constraint", "Detail"], [
    ["Storage and sync", "dataset/ is about 3.1 GB inside a OneDrive-synced folder. During sync, a read can briefly see a partially materialised database. Set the folder to “Always keep on this device” before a demonstration"],
    ["Phase coupling", "Changing the annotation layer invalidates the prioritisation. Verification check 46 detects the mismatch"],
    ["Two invocation styles", "Stages 1–4 run with python -I; the ML scripts and the server need plain python"],
    ["Internet", "Needed only by fetch_sources.py, annotate_vep.py and extend_vep_labelled.py. Everything else, including the whole website, runs offline"],
  ], [2300, 7338]),

  H2("9.5 Future enhancements"),
  P("Ordered by how much each would add relative to the work involved. None of these is "
    + "implemented; they are stated as proposals."),
  table(["Enhancement", "What it would add", "What it needs"], [
    ["Genome-wide VEP coverage", "Consequence calls for all 165,637 coding-exon variants rather than a subset, which would let rules H3 and M2 fire on the whole catalogue",
      "A long batched run against the Ensembl REST API, or a local VEP installation"],
    ["Allele frequency from an external source", "Population frequency, the single most useful missing field for filtering common variants out of a priority list",
      "A matched Indian-population frequency resource, joined on exact allele"],
    ["Individual-level data under a data access agreement", "The only route to genuine genotype–phenotype work",
      "A formal IBDC / IndiGen data request and ethics approval"],
    ["Automated browser tests", "Regression safety for the twelve pages, which are currently checked by hand",
      "A headless browser harness"],
    ["Export from the explorers", "Letting a reader take a filtered result set away as CSV",
      "A streaming CSV response on the three explorer endpoints"],
    ["Gene-level summary pages", "A per-gene view aggregating variants, regions and priorities",
      "One aggregate query and one new route"],
  ], [2400, 4000, 3238]),
  pageBreak(),
];

/* ------------------------------------------------------------- appendix */

const app = [
  H1("Appendix A — Key figures in one place"),
  P("Every number below appears somewhere on the website and was read from the generated result "
    + "files for this document."),
  table(["Figure", "Value", "Where it appears"], [
    ["Source file size", "141,404,347 bytes", "Dataset Overview"],
    ["Variant records", "18,016,257", "Dashboard, Statistics"],
    ["SNVs", "16,079,000", "Dashboard, Statistics, SNP & Indel"],
    ["Insertions", "953,017", "Dashboard, Statistics, SNP & Indel"],
    ["Deletions", "984,240", "Dashboard, Statistics, SNP & Indel"],
    ["MNV / Complex", "0 / 0", "Statistics"],
    ["Transitions / transversions", "8,854,250 / 7,224,750", "SNP & Indel"],
    ["Ti/Tv ratio", "1.2255", "Dashboard, SNP & Indel"],
    ["Distinct contigs", "630", "Dashboard, Chromosome Analysis"],
    ["Records on the primary assembly", "17,125,998", "Dashboard, Statistics"],
    ["Gene-annotated variants", "17,125,998", "Annotation Overview"],
    ["Genes in the annotation", "78,696", "Annotation Overview"],
    ["Genes carrying ≥1 variant", "56,492", "Annotation Overview"],
    ["Coding exon (CDS) variants", "165,637", "Annotation Overview"],
    ["ClinVar-matched variants", "17,063 (0.09%)", "Annotation Overview"],
    ["VEP records", "9,766", "Annotation Overview"],
    ["High research priority", "1,215", "Priority Overview"],
    ["Moderate research priority", "160,965", "Priority Overview"],
    ["Low research priority", "897,665", "Priority Overview"],
    ["Insufficient evidence", "16,956,412 (94.12%)", "Priority Overview"],
    ["Variants carrying a priority score", "18,890", "Priority Overview"],
    ["Labelled variants for ML", "5,944 (457 pathogenic, 5,487 benign)", "ML Experiment"],
    ["One-rule baseline PR-AUC", "0.8749", "ML Experiment"],
    ["Best model PR-AUC", "0.8899 (+0.0151)", "ML Experiment"],
    ["Automated tests passing", "198 / 198", "Not on the site — docs/TEST_REPORT.md"],
  ], [3300, 2800, 3538], { right: [1] }),

  H1("Appendix B — Project layout"),
  table(["Path", "Contents"], [
    ["dataset/raw/", "The original IndiGenomes VCF, never modified"],
    ["dataset/processed/", "variants.db, annotations.db, prioritization.db and the summary JSON and CSV files"],
    ["src/data_processing/", "The VCF pipeline"],
    ["src/annotation/", "Source downloads, gene, ClinVar and VEP annotation, the VEP extension and the verifier"],
    ["src/prioritization/", "The rule engine, its runner and its 47 unit tests"],
    ["src/ml/", "Diagnostics, dataset builder, model zoo, experiment and 46 unit tests"],
    ["src/api/app.py", "The Flask application"],
    ["src/verify_system.py", "The 105-check end-to-end verifier"],
    ["frontend/", "index.html, app.js, styles.css and the bundled Chart.js"],
    ["config/prioritization.json", "The prioritisation rule configuration, version 1.1"],
    ["models/", "variant_classifier_v1.joblib"],
    ["results/", "Run logs and the three machine-readable test reports"],
    ["docs/", "This document's source, the screenshots, the diagrams, TEST_REPORT.md and IMPLEMENTATION_STATUS.md"],
    ["run.py / start.bat", "Launchers for the website"],
  ], [3000, 6638], { mono: [0] }),
];

/* ------------------------------------------------------------- document */

const doc = new Document({
  creator: "GenomePredict India",
  title: "GenomePredict India — Website Documentation",
  description: "Documentation of the GenomePredict India web application.",
  styles: {
    default: {
      document: { run: { font: "Calibri", size: 20, color: INK }, paragraph: { spacing: { after: 120, line: 276 } } },
      title: {
        run: { font: "Georgia", size: 56, bold: true, color: BRAND },
        paragraph: { spacing: { before: 0, after: 240 }, keepNext: true },
      },
      heading1: {
        run: { font: "Georgia", size: 32, bold: true, color: BRAND },
        paragraph: { spacing: { before: 300, after: 160 }, keepNext: true },
      },
      heading2: {
        run: { font: "Georgia", size: 25, bold: true, color: "2C4A72" },
        paragraph: { spacing: { before: 260, after: 120 }, keepNext: true },
      },
      heading3: {
        run: { font: "Calibri", size: 22, bold: true, color: "33465C" },
        paragraph: { spacing: { before: 200, after: 100 }, keepNext: true },
      },
      heading4: {
        run: { font: "Calibri", size: 20, bold: true, color: "445A73" },
        paragraph: { spacing: { before: 160, after: 80 }, keepNext: true },
      },
    },
  },
  numbering: {
    config: [
      {
        reference: "bullets",
        levels: [{
          level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 420, hanging: 260 } } },
        }],
      },
      {
        reference: "steps",
        levels: [{
          level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT,
          style: { paragraph: { indent: { left: 460, hanging: 300 } } },
        }],
      },
    ],
  },
  sections: [{
    properties: { page: { margin: { top: 1134, right: 1134, bottom: 1134, left: 1134 } } },
    footers: {
      default: new Footer({
        children: [new Paragraph({
          alignment: AlignmentType.CENTER,
          spacing: { before: 120, after: 0 },
          children: [
            new TextRun({ text: "GenomePredict India — Website Documentation   ·   ", size: 16, color: MUTED }),
            new TextRun({ children: [PageNumber.CURRENT], size: 16, color: MUTED }),
          ],
        })],
      }),
    },
    children: []
      .concat(title, s1, s2, s3, s4, s5, s6, s7, s8, s9, app),
  }],
});

Packer.toBuffer(doc).then(buf => {
  fs.writeFileSync(OUT, buf);
  console.log("wrote " + OUT + "  (" + buf.length + " bytes)");
});
