# GenomePredict India

**Indian Genomic Variant Analysis Platform**

A reproducible analysis of the **IndiGenomes** whole-genome variant catalogue, presented
through an interactive web application.

3rd-year BE Computer Science and Engineering academic project, RV College of Engineering, Bengaluru.

---

## 1. Quick start

Open **PowerShell** or **Command Prompt** in the project folder
(`...\Desktop\5th sem EL`).

**Step 1 — process the dataset** (about 2.5 minutes, once only):

```bash
python -I src/data_processing/process_vcf.py
```

**Step 2 — run the annotation pipeline** (Phase 3; downloads ~340 MB, then about 10 minutes, once only):

```bash
python run_annotation.py
```

**Step 3 — run the prioritisation engine** (Phase 4; about 5 minutes, once only):

```bash
python -I src/prioritization/run_prioritization.py
```

**Step 4 — run the Phase 5 ML experiment** (needs internet for step 4a; about 25 minutes, once only):

```bash
python -I src/annotation/extend_vep_labelled.py
```

```bash
python src/ml/experiment.py
```

**Step 5 — start the website:**

```bash
python run.py
```

Then open **http://127.0.0.1:8000** in your browser. `run.py` opens it automatically.
Press `Ctrl+C` in the terminal window to stop the server.

### Sharing on the local network

Teammates on the **same Wi-Fi or hotspot** can open the site at `http://<this PC's IP>:8000`.
`run.py` prints the exact address next to "Teammates" when it starts.

- It works only while this PC and the website are running.
- The address can change when the PC joins another network. Check the "Teammates" line again.
- If Windows shows a firewall popup for Python, click **Allow access**.
- There is no password, so anyone on the same network can open the site.
- Some college Wi-Fi networks block devices from reaching each other. Use a phone hotspot then.
- To keep the site on this PC only, set `GP_HOST=127.0.0.1` before starting it.

> Steps 1-4 only need running once. Day to day you only need step 5.
> The site works without steps 2-4 — those pages then tell you how to run them.

### Files not in the GitHub repository

GitHub blocks files over 100 MB, so the dataset and the databases are not in the repository.
After cloning, rebuild them in this order:

| Not included | Size | How to get it |
|---|---|---|
| `dataset/raw/IndiGenomes_Variants.vcf.gz` | 135 MB | Download it from the source URL in section 3 into `dataset/raw/` |
| `dataset/processed/variants.db` | 889 MB | `python -I src/data_processing/process_vcf.py` |
| `dataset/annotation_sources/Homo_sapiens.GRCh38.116.chr.gtf.gz` | 141 MB | Downloaded by `python run_annotation.py` |
| `dataset/annotation_sources/clinvar_GRCh38.vcf.gz` | 202 MB | Downloaded by `python run_annotation.py` |
| `dataset/processed/annotations.db` | 543 MB | `python run_annotation.py`, then `python -I src/annotation/extend_vep_labelled.py` |
| `dataset/processed/prioritization.db` | 525 MB | `python -I src/prioritization/run_prioritization.py` (run it after the VEP extension) |
| `dataset/processed/external_cache.db` | under 1 MB | Created automatically when variants are looked up online |
| `node_modules/` | - | `npm install` (only needed for `docs/make_documentation.js`) |

ClinVar is updated regularly, so a fresh download can give slightly different ClinVar counts.
Also left out: `.env` and credential files, virtual environments, `__pycache__/`, the server
logs and the local `docs/backup_*` folders. Install the Python packages with
`pip install -r requirements.txt`. The trained model in `models/` is included.

### Requirements

| Requirement | Status on this machine |
|---|---|
| Python 3.9 or newer | Python 3.14.4 installed |
| Flask | 3.1.3 installed |
| Internet connection | **Not required** — Chart.js is bundled locally in `frontend/vendor/` |

If Flask is ever missing: `pip install flask`

---

## 2. What this project does

The project processes a real genomic dataset and presents the results through a
web application:

1. **Streams** an 18-million-record VCF file without loading it into memory.
2. **Classifies** every variant as an SNV, insertion, deletion, MNV or complex variant.
3. **Computes** variant counts, chromosome distribution, the substitution spectrum,
   the transition/transversion ratio and the indel length profile.
4. **Stores** results in a SQLite database and in JSON/CSV summary files.
5. **Serves** an interactive dashboard and a searchable variant explorer built
   entirely on those processed outputs.

---

## 3. The dataset

| Property | Value |
|---|---|
| Resource | IndiGenomes — IndiGen programme, CSIR–IGIB |
| File | `IndiGenomes_Variants.vcf.gz` (134.9 MB compressed) |
| Source URL | https://hgdownload.soe.ucsc.edu/gbdb/hg38/varFreqs/indigenomes/IndiGenomes_Variants.vcf.gz |
| Official resource | https://clingen.igib.res.in/indigen/ |
| Publication | https://doi.org/10.1093/nar/gkaa923 |
| VCF version | VCFv4.1, dated 2020-01-09 |
| Reference | `GCF_000001405.39` = **GRCh38.p13 (hg38)** |
| BioProject | PRJNA663992 |
| Columns | `CHROM POS ID REF ALT QUAL FILTER INFO` — **8 columns** |
| INFO fields | `VRT` only (dbSNP variation-type code) |

---

## 4. Results produced from the real data

All figures below were computed by the pipeline from the actual file.

| Metric | Value |
|---|---|
| Total variant records | **18,016,257** |
| ALT alleles | 18,016,257 (no multiallelic rows) |
| SNVs | **16,079,000** (89.25%) |
| Insertions | **953,017** (5.29%) |
| Deletions | **984,240** (5.46%) |
| MNVs | 0 |
| Complex | 0 |
| Transitions | 8,854,250 |
| Transversions | 7,224,750 |
| **Ti/Tv ratio** | **1.2255** |
| Records on primary chromosomes (1–22, X, Y) | 17,125,998 (95.06%) |
| Distinct contigs | 630 |
| Malformed / skipped records | 0 |

### Built-in validation check

The pipeline classifies variants **independently**, from the shape of the REF and ALT
strings, without reading the `VRT` field. The two agree exactly:

| | Our classification | dbSNP `VRT` field |
|---|---|---|
| SNV | 16,079,000 | `VRT=1` → 16,079,000 |
| Insertions + deletions | 953,017 + 984,240 = **1,937,257** | `VRT=2` → **1,937,257** |

This is worth showing your faculty: it demonstrates that the classification logic is
correct, verified against the submitter's own annotation.

### Top chromosomes by variant count

| Chromosome | Records | SNV | Insertion | Deletion |
|---|---|---|---|---|
| 1 | 1,552,092 | 1,402,171 | 71,789 | 78,132 |
| 2 | 1,413,883 | 1,258,720 | 77,690 | 77,473 |
| 3 | 1,147,261 | 1,016,210 | 66,869 | 64,182 |
| 4 | 1,077,486 | 947,931 | 67,061 | 62,494 |
| 5 | 1,046,254 | 926,498 | 61,015 | 58,741 |

Full table: `dataset/processed/chromosome_statistics.csv`

---

---

# PHASE 3 — Variant annotation and functional interpretation

Phase 3 adds biological context to the variant catalogue from established reference
databases, while keeping a strict separation between the Indian cohort records and
the external databases used to interpret them.

## 4A. Which tools were evaluated, and why these were chosen

| Tool | Advantages | Limitations for this project | Decision |
|---|---|---|---|
| **Ensembl GTF** (gene/exon/CDS intervals) | Authoritative GRCh38 gene models; single download; fully offline; fast enough to cover every primary-assembly variant | Positional only — yields no amino-acid change or consequence term | **Chosen** — full catalogue |
| **ClinVar VCF** (clinical assertions) | Direct exact-allele join; same assembly and chromosome naming; offline after download; gives significance, review status, accession | Only covers variants somebody submitted; allele representation must match exactly | **Chosen** — full catalogue |
| **Ensembl VEP** via REST API | The standard consequence predictor; transcript consequences, amino-acid changes, SIFT and PolyPhen-2; no installation | 200 variants per request under a shared rate limit, so all 18 M is not feasible; needs internet | **Chosen** — documented subset |
| **VEP installed locally** | Would annotate all 18 M offline with no rate limit | Needs Perl and a multi-gigabyte cache per assembly; setup does not fit the timeline | Not used |
| **SnpEff** | Self-contained Java tool; can annotate a whole VCF offline | Adds a Java dependency and another large database download for information VEP already gives | Not used |
| **Ensembl REST per-variant lookups** | Simple, authoritative | One HTTP request per variant — impossible at this scale | Used only for verification sampling |

**Compatibility check performed before choosing.** The IndiGenomes VCF states
`##reference=GCF_000001405.39` (GRCh38.p13) and names chromosomes `1`, `2`, … `X`, `Y`
with no `chr` prefix. The Ensembl GTF and the ClinVar GRCh38 VCF use the same assembly
and the same naming, so coordinates are directly comparable with no liftover and no
chromosome renaming. This is verified automatically — see section 4E.

## 4B. The three annotation stages

| Stage | Covers | Produces | Evidence type |
|---|---|---|---|
| **Gene & region** | All 17,125,998 primary-assembly variants | Gene symbol, Ensembl gene ID, biotype, coding/non-coding, genomic region | Positional annotation |
| **ClinVar** | Whole catalogue; matches where a record exists | Clinical significance, review status (stars), conditions, ClinVar accession | Database-reported assertion |
| **VEP** | Documented subset | Consequence terms, impact, transcript, amino-acid change, codons, SIFT, PolyPhen-2 | Computational annotation and prediction |

The site labels every annotated value with its evidence type. Those three things are
not interchangeable, and the interface never presents them as one undifferentiated
"annotation".

## 4C. Gene and region annotation results

Computed against Ensembl release 116 (GRCh38):

| Metric | Value |
|---|---|
| Variants gene-annotated | **17,125,998** (95.06% of the catalogue) |
| Genes in the annotation | 78,696 |
| Genes carrying at least one variant | **56,492** |
| Coding exon (CDS) | **165,637** |
| Exonic (UTR or non-coding) | **892,629** |
| Intronic | **9,840,238** |
| Intergenic | **6,227,494** |

The four region counts sum exactly to 17,125,998.

The remaining 890,259 records sit on alt, random, unplaced and HLA contigs whose
UCSC-style names (`1_KI270706v1_random`, `HLA-A*01:02`) have no counterpart in the
Ensembl GTF, so no gene annotation is attempted for them. They are reported as
un-annotated rather than silently dropped.

### What a region class means

| Region | Definition |
|---|---|
| Coding exon (CDS) | Inside an annotated CDS interval of some transcript |
| Exonic (UTR or non-coding) | Inside an annotated exon but outside every CDS — a UTR, or an exon of a non-coding gene |
| Intronic | Within a gene's span but outside all its exons |
| Intergenic | Outside the span of every annotated gene. **No gene is annotated there** — not a statement that the position is unimportant |

## 4D. How the annotation pipeline works

1. **`fetch_sources.py`** resolves the current Ensembl release from the REST API,
   downloads the GTF and the ClinVar VCF with resumable HTTP range requests, and
   writes `sources_provenance.json` recording each file's URL, size, server
   timestamp, stated version and an MD5 fingerprint.
2. **`annotate_genes.py`** reads the GTF once, decomposes each chromosome's
   possibly-overlapping gene intervals into **disjoint segments** so a position maps
   to its exact gene set, merges exon and CDS intervals, then walks the
   position-sorted variants and the position-sorted intervals together in a single
   linear pass per chromosome.
3. **`annotate_clinvar.py`** loads the ClinVar VCF into a working table, indexes it,
   and joins on exact `(CHROM, POS, REF, ALT)`. It also counts positions that matched
   on coordinate but not on allele, so representation differences are visible rather
   than hidden. The working table is dropped afterwards.
4. **`annotate_vep.py`** selects a deterministic subset and queries the Ensembl VEP
   REST API in batches of 200, honouring rate-limit headers.

Results go into **`dataset/processed/annotations.db`**, separate from `variants.db`.
The original VCF and all Phase 1 outputs are untouched.

## 4E. Verification

```bash
python -I src/annotation/verify_annotation.py
```

Three independent checks, written to `results/annotation_verification.json`:

1. **Assembly and naming** — confirms the variant file, the GTF and the ClinVar VCF
   all state GRCh38 and use matching chromosome naming.
2. **Gene assignment** — sends a deterministic sample of annotated variants to the
   Ensembl REST *overlap* endpoint and compares Ensembl's answer with ours. This
   checks our interval logic against Ensembl itself, not against our own code.
3. **ClinVar records** — re-reads sampled records straight out of the downloaded
   ClinVar VCF and compares the stored significance and accession with the source line.

A quick manual check you can repeat during the demonstration: the explorer reports
**BRCA1** at `chr17:43,044,292–43,170,245` on the minus strand and **BRCA2** at
`chr13:32,315,086–32,400,268` on the plus strand, which are the correct GRCh38
coordinates for both genes.

## 4G. Annotation commands

```bash
python run_annotation.py
```

Individual stages, if you need to re-run just one:

```bash
python run_annotation.py --only genes
```

```bash
python run_annotation.py --skip-fetch --skip-vep
```

```bash
python -I src/annotation/verify_annotation.py --n 10
```

Stages 1 (`fetch`) and 4 (`vep`) need internet. Stages 2 and 3 run fully offline once
the sources are downloaded.

---

---

# PHASE 4 — Evidence-based variant prioritisation

Phase 4 turns the annotation evidence into a **transparent research prioritisation**:
a category for every variant, the rule that assigned it, the evidence behind it, and
an explicit record of what evidence was missing.

## 4H. What "priority" means here — and what it does not

**Priority = how much a variant merits further research attention, given the evidence
held.** That is all it means.

It is **not** pathogenicity, **not** disease risk, **not** a clinical classification,
and it describes **no individual** — the source dataset contains no genotypes.

Two consequences worth stating plainly, because they look strange at first:

- A variant can be **High research priority precisely because the evidence is
  unresolved** — for instance when ClinVar submitters disagree. The disagreement *is*
  the research signal.
- A variant can be **Low research priority because it is already well characterised
  as benign**. That is an evidence-based de-prioritisation, not a safety claim.

### The four categories

| Category | Assigned when |
|---|---|
| **High research priority** | A reviewed ClinVar pathogenic assertion, an unresolved ClinVar conflict, or a VEP-predicted high-impact (protein-truncating) consequence in a coding gene |
| **Moderate research priority** | A missense prediction, an Uncertain-significance assertion, an unreviewed pathogenic assertion, or a coding-exon variant nothing has assessed |
| **Low research priority** | A reviewed benign assertion, a low/modifier predicted consequence, or a UTR / non-coding exon position with no other evidence |
| **Insufficient evidence** | Only the variant's position is known. Nothing has assessed it, so no priority can honestly be assigned |

**Most of the catalogue lands in "Insufficient evidence", and that is the correct
result.** ClinVar matched 17,063 variants and the VEP subset covers 9,766. Everything
else has only a genomic position. The engine records that it cannot judge rather than
inventing a ranking — which is the single most important design decision in Phase 4.

## 4I-0. Results

All 18,016,257 variants evaluated, in 256 seconds.

| Category | Variants | Share |
|---|---|---|
| **High research priority** | **1,215** | 0.01% |
| **Moderate research priority** | **160,965** | 0.89% |
| **Low research priority** | **897,665** | 4.98% |
| **Insufficient evidence** | **16,956,412** | 94.12% |

### Evidence availability

| Evidence tier | Variants |
|---|---|
| ClinVar assertion + VEP consequence | 7,939 |
| ClinVar assertion only | 9,124 |
| VEP consequence only | 1,827 |
| Positional annotation only | 17,107,108 |
| No annotation (non-primary contigs) | 890,259 |

These reconcile exactly: 7,939 + 9,124 = **17,063 ClinVar matches**, and
7,939 + 1,827 = **9,766 VEP records**.

> These counts are from the rebuild that followed the Phase 5 VEP expansion. See
> section 5E-3 — extending the annotation changes Phase 4's inputs, so the engine must
> be re-run whenever that happens.

### Which rule assigned each category

| Rule | Variants |
|---|---|
| `H1_clinvar_pathogenic_reviewed` | 435 |
| `H2_clinvar_conflicting_reviewed` | 640 |
| `H3_vep_high_impact` | 140 |
| `M1_clinvar_pathogenic_unreviewed` | 16 |
| `M2_vep_moderate_impact` | 3,262 |
| `M3_clinvar_uncertain_significance` | 8,493 |
| `M4_coding_exon_unassessed` | 149,092 |
| `M5_clinvar_unusable_in_coding_exon` | 102 |
| `L1_clinvar_benign_reviewed` | 4,849 |
| `L2_vep_low_or_modifier_impact` | 846 |
| `L3_utr_or_noncoding_exon` | 891,940 |
| `L4_clinvar_unusable_in_noncoding_exon` | 30 |
| `I1_positional_evidence_only` | 16,066,076 |
| `I2_no_gene_annotation` | 890,259 |
| `I4_clinvar_unusable_elsewhere` | 77 |
| `I3_unclassified` (catch-all) | **0** |

The catch-all firing zero times means every variant was matched by a rule written for
its evidence shape, rather than swept into a default.

18,890 variants received a priority score (range −18 to +107, median 30).

### A fault the tests found, and how it was fixed

The first run left **105 variants in the `I3_unclassified` catch-all**, and an
exhaustive test over every combination of evidence shape found more. Three distinct
gaps, all now closed:

1. **80 variants** had a benign ClinVar assertion with **0 stars**. `L1` requires at
   least one review star, while `M4`/`L3` require *no* ClinVar record — so these fell
   between the two. Rules `M5`, `L4` and `I4` now catch any variant whose ClinVar record
   yields no usable classification, falling back to what its position alone supports.
2. **3 variants** had a VEP **HIGH** impact call while this project's positional gene
   assignment said non-coding — nested genes, where the segment's most-specific gene is
   not the one VEP annotated against. VEP is transcript-aware and is the authority on
   consequence, so `H3` (and `M2`) now trust VEP's impact rather than our gene biotype.
   The rule's stated limitation records this.
3. **224 ClinVar records carry no `CLNSIG` field at all.** The engine was conflating
   "a ClinVar record exists" with "the record classifies this variant". These are now
   tracked separately: the first sets the evidence tier, the second drives the rules.

Worth mentioning in the demonstration: the catch-all rule was not decoration. It made a
real gap visible and measurable instead of letting 105 variants be silently mislabelled.

## 4I. Why rules rather than a single score

A numeric score across all 18 million variants would be misleading, because the
evidence that would drive it exists for under 0.1% of them. Scoring the rest would
manufacture distinctions the data cannot support.

So the engine uses an **ordered rule set**: rules are evaluated in a fixed order and
the **first match assigns the category**. Each rule carries its own rationale and its
own limitation, both in the API data. The interface shows what the matching rule says.

A **score is computed only where ClinVar or VEP evidence exists**, as an ordering aid
*within* a category. Every component that contributed is recorded, so the arithmetic is
shown in full in the variant drawer and the total can be checked by hand. It is not a
probability and not comparable to any published pathogenicity score.

Separately, each variant gets an **evidence tier** recording *how much* evidence
existed. Category and tier are deliberately independent: a confident "Low priority" and
a "we cannot tell" are different outcomes and are never collapsed together.

## 4J. The rule set

| Rule | Category | Matches |
|---|---|---|
| `H1_clinvar_pathogenic_reviewed` | High | ClinVar pathogenic / likely pathogenic **with** review criteria |
| `H2_clinvar_conflicting_reviewed` | High | ClinVar submitters disagree (reviewed) |
| `H3_vep_high_impact_coding` | High | VEP HIGH impact in a protein-coding gene |
| `M1_clinvar_pathogenic_unreviewed` | Moderate | Pathogenic assertion **without** review criteria — deliberately demoted |
| `M2_vep_moderate_impact_coding` | Moderate | Missense or similar in a protein-coding gene |
| `M3_clinvar_uncertain_significance` | Moderate | ClinVar Uncertain significance |
| `M4_coding_exon_unassessed` | Moderate | In a coding exon, but nothing has assessed it |
| `L1_clinvar_benign_reviewed` | Low | Reviewed benign / likely benign |
| `L2_vep_low_or_modifier_impact` | Low | VEP LOW or MODIFIER impact |
| `L3_utr_or_noncoding_exon` | Low | UTR or non-coding exon, no other evidence |
| `I1_positional_evidence_only` | Insufficient | Intronic or intergenic, nothing assessed it |
| `I2_no_gene_annotation` | Insufficient | Not on the primary assembly |
| `I3_unclassified` | Insufficient | Catch-all, so nothing is ever silently dropped |

Three deliberate design choices worth defending in the demonstration:

1. **A high-impact VEP consequence never implies pathogenicity.** `H3` raises research
   priority because a truncating change is worth examining — many such variants sit in
   genes that tolerate loss of function.
2. **Predictions alone never reach High.** A missense change with both SIFT
   "deleterious" and PolyPhen-2 "probably damaging" stays **Moderate**. Computational
   predictions are not strong enough evidence to top the list.
3. **An unreviewed pathogenic assertion is demoted to Moderate** rather than trusted at
   face value. Review level materially changes how much weight an assertion carries.

## 4K. Everything is configurable

All thresholds, weights and rule switches live in **`config/prioritization.json`**.
Change a value, re-run the engine, and the categories, the summary and the website all
follow. No code needs editing. The configuration in force is shown on the Priority
Overview page, and the tests confirm that disabling a rule or raising the review
threshold actually changes the outcome.

## 4L. Commands

```bash
python -I src/prioritization/run_prioritization.py
```

```bash
python -I src/prioritization/test_prioritization.py --api
```

Options: `--config <file>` to use a different rule set, `--limit N` to evaluate only the
first N variants for a quick check.

## 4M. Outputs

| File | Contents |
|---|---|
| `dataset/processed/prioritization.db` | Category, evidence tier, score and applied rule for every variant |
| `dataset/processed/prioritization_summary.json` | All counts, the rule catalogue, the configuration used, limitations |
| `results/prioritized_variants.csv` | Every variant backed by ClinVar or VEP evidence, exported with its full evidence, rule, explanation and missing-evidence list |
| `results/prioritization_test_report.json` | Test results |

Nothing from Phases 1–3 is modified. `variants.db` and `annotations.db` are opened
read-only; prioritisation results go into a database of their own.

---

# PHASE 5 — AI/ML integration, evaluation and explainability

Phase 5 asks one question and answers it honestly: **does a trained classifier add
anything useful over a single rule?**

## 5A. Which ML task the data actually supports

Before writing any model, the available data was measured against each candidate task.

| Option | Verdict | Evidence |
|---|---|---|
| **A — Phenotype prediction** | **Impossible** | No FORMAT column, no sample columns, no participant IDs, no genotypes, no allele frequencies, and no phenotype measurements anywhere in the project. Zero of six requirements met. |
| **B — Variant classification** | **Selected** | 5,944 ClinVar binary labels (457 pathogenic, 5,487 benign) across 2,486 genes. |
| **C — Consequence classification** | **Rejected** | The labels *are* VEP output, computed deterministically from sequence. Predicting them from VEP's own inputs is leakage by construction. |
| **D — Unsupervised** | **Partially possible** | Population-structure PCA needs individual genotypes, which do not exist here. Gene-level clustering remains available as a future secondary analysis. |
| **E — No valid task** | Not needed | B is viable, provided the bias is confronted rather than exploited. |

## 5D. Fixing the annotation coverage first

Phase 3's VEP subset was selected by variant id, and variant id follows genomic order —
so coverage was **100% on chromosome 1, 92% on chromosome 2, and under 3% everywhere
else**. That is unusable for a genome-wide claim, so coverage was extended first:

```bash
python -I src/annotation/extend_vep_labelled.py
```

It **appends only** — existing records are never dropped — and verifies coverage
per chromosome before and after. Report: `dataset/processed/vep_coverage_report.json`.

## 5D-2. Annotation outcome (measured, not assumed)

```bash
python src/ml/annotation_coverage_report.py
```

Validates the **final state on disk** rather than trusting the run log. Report:
`dataset/processed/annotation_validation_report.json`.

| Metric | Result |
|---|---|
| Labelled variants submitted | 5,944 |
| Successfully annotated | **5,944 (100.00%)** |
| Not annotated / failed | **0** |
| Annotated but no consequence term | 0 |
| Usable positives (label + VEP) | **457** |
| Usable negatives (label + VEP) | **5,487** |
| Genes represented | **2,486** (362 carry a positive) |
| Chromosomes with annotation | 23 |
| Failed API chunks | 0 |

**Integrity checks — all pass:** every source is GRCh38 (variant file
`GCF_000001405.39`, Ensembl release 116, ClinVar dated 2026-11-08); zero invalid REF or
ALT alleles; zero invalid positions; zero duplicate coordinates; zero duplicate variant
ids; zero non-primary contigs.

**Missing-data pattern among annotated variants:**

| Field | Missing | % |
|---|---|---|
| Gene / region annotation | 0 | 0.0% |
| VEP consequence | 0 | 0.0% |
| VEP impact | 0 | 0.0% |
| Amino-acid change | 1,842 | 31.0% |
| SIFT | 5,315 | **89.4%** |
| PolyPhen-2 | 5,341 | **89.9%** |

SIFT and PolyPhen-2 apply only to missense substitutions, so ~90% missingness is
expected — and is a second, independent reason to keep them out of the primary feature
set, on top of their circularity.

**What full coverage changed.** On the chromosome 1–2 subset, `stop_gained` was 34
pathogenic / 4 benign and several categories were 100% pure. Genome-wide it is **136
pathogenic / 19 benign**, and `missense_variant` is 108 / 815. The separation is still
strong but no longer perfect — which is why the experiment had to be run on complete
coverage rather than the convenient subset.

## 5E. Validation design

- **`StratifiedGroupKFold` grouped by gene.** 246 genes carry both a pathogenic and a
  benign label, so a random split would place near-identical variants on both sides.
  The experiment asserts zero genes are shared between train and test.
- **A held-out-chromosome check** as a harder generalisation test.
- **The decision threshold is tuned on cross-validated *training* scores only** — never
  on the test set.
- **The test set is evaluated once**, at the end.
- **PR-AUC is the primary metric** given the 12:1 imbalance; ROC-AUC is reported but
  flatters heavily imbalanced problems.
- **Two baselines**, and they matter more than the models: the majority-class baseline
  and the one-rule baseline ("VEP says HIGH ⇒ pathogenic").

## 5E-2. Results

Genome-wide, 5,944 variants, 457 pathogenic. Gene-grouped split: train 4,839 (390
pathogenic), test 1,105 (67 pathogenic), **zero genes shared**. Total runtime 159 s.

### Baselines — the numbers every model must beat

| Baseline | Accuracy | Balanced acc | Precision | Recall | F1 | ROC-AUC | PR-AUC |
|---|---|---|---|---|---|---|---|
| Majority class | 0.9394 | 0.5000 | 0.0000 | **0.0000** | 0.0000 | 0.5000 | 0.0606 |
| **One rule** (VEP HIGH) | 0.9891 | 0.9104 | 1.0000 | 0.8209 | **0.9016** | 0.9746 | **0.8749** |

### Models — test set, threshold tuned on training folds only

| Feature set | Model | Recall | F1 | ROC-AUC | PR-AUC | vs one rule |
|---|---|---|---|---|---|---|
| Context only | decision_tree | 0.2388 | 0.3765 | 0.6082 | 0.2954 | −0.5795 |
| Context only | gradient_boosting | 0.2388 | 0.3636 | 0.5996 | 0.2917 | −0.5832 |
| Context only | svm_rbf | 0.2388 | 0.3516 | 0.6363 | 0.2707 | −0.6042 |
| **+ VEP consequence** | random_forest | 0.8209 | 0.9016 | 0.9868 | **0.8899** | **+0.0151** |
| **+ VEP consequence** | gradient_boosting | 0.8209 | 0.9016 | 0.9867 | 0.8881 | +0.0132 |
| **+ VEP consequence** | decision_tree | 0.8209 | 0.9016 | 0.9806 | 0.8862 | +0.0113 |
| **+ VEP consequence** | logistic_regression | 0.8209 | 0.9016 | 0.9857 | 0.8834 | +0.0085 |
| + VEP consequence | svm_rbf | 0.9701 | 0.5098 | 0.9579 | 0.6679 | −0.2070 |
| *+ circular (SIFT/PolyPhen)* | *logistic_regression* | *0.9254* | *0.8921* | *0.9935* | *0.9532* | *+0.0783* |
| *+ circular* | *random_forest* | *0.9254* | *0.8552* | *0.9916* | *0.9461* | *+0.0712* |

### The answer

**Best gain over the one-rule baseline, excluding circular predictors: +0.0151 PR-AUC.**
That is not a meaningful improvement.

Look closely at the four best models on the primary feature set: every one produces
**recall 0.8209 and F1 0.9016** — *identical, to four decimal places, to the one rule*.
Four different algorithm families, given eight features, converged on reproducing a
single line of domain logic.

Adding SIFT and PolyPhen-2 lifts PR-AUC by a further ~0.07. That gain is **not evidence
the model learned biology** — it is two pathogenicity predictors, themselves trained on
curated variant sets, being used to predict a curated variant set.

### Held-out-chromosome check

Trained on chromosomes 3–X (4,792 variants), tested on chromosomes 1–2 (1,152): random
forest PR-AUC **0.9070** versus one rule **0.8909** — a gain of +0.016, consistent with
the gene-grouped result. The conclusion is not an artefact of one split.

### Interpretation

The models **reproduce dataset construction and submission practice**, not independent
biological signal. The evidence:

1. Context-only features reach PR-AUC 0.29 against a 0.0606 prevalence baseline — some
   signal, but recall of only 0.2388. They cannot carry the task.
2. Adding consequence features jumps PR-AUC to 0.89 — and the one rule already achieves
   0.8749 of that on its own.
3. At the tuned threshold the models output *exactly* the one rule's recall and F1.
4. Permutation importance is led by `vep_impact` (0.7294), then `vep_consequence` (0.0750);
   the other features are close to zero.
5. The only material gain comes from circular predictors.

This is a **negative result, and it is the honest one**. A model scoring 0.9868 ROC-AUC
could have been presented as a success. It would have been a 0.9868 ROC-AUC measurement
of how ClinVar submissions work.

## 5E-3. Phase 4 had to be re-run

Extending VEP changed Phase 4's inputs. The prioritisation engine consumes the `vep`
table, which grew from 4,970 to 9,766 records, so rules `H3_vep_high_impact`,
`M2_vep_moderate_impact` and `L2_vep_low_or_modifier_impact` now apply to variants that
previously fell through to positional rules.

Phase 4 was therefore re-run so the prioritisation shown on the dashboard matches the
annotation it is derived from:

```bash
python -I src/prioritization/run_prioritization.py
```

This coupling is worth remembering: **whenever the annotation layer changes, the
prioritisation must be regenerated.** The Phase 4 test suite catches the mismatch,
because it re-derives a sample of stored categories from the current annotation tables
and fails when they disagree.

## 5F. Commands

```bash
python src/ml/diagnose_features.py
```

```bash
python src/ml/experiment.py
```

```bash
python src/ml/test_ml.py --api
```

Note these use **plain `python`**, not `python -I` — scikit-learn lives in the per-user
site-packages that isolated mode hides. The Phase 1–4 pipelines remain stdlib-only and
keep using `-I`.

No new packages were installed. scikit-learn, numpy, pandas, scipy, matplotlib and
joblib were already present; `xgboost` and `shap` are absent, and sklearn's
`GradientBoostingClassifier` and permutation importance cover the same ground without
risking the environment.

## 5G. Outputs

| File | Contents |
|---|---|
| `results/ml_feature_diagnostics.json` | Pre-training leakage and bias analysis |
| `dataset/processed/vep_coverage_report.json` | Coverage before/after, per chromosome |
| `dataset/processed/ml_experiment_results.json` | Dataset, splits, baselines, all models, curves, explainability, verdict, limitations |
| `models/variant_classifier_v1.joblib` | Serialised pipeline with its metadata and caveat |
| `results/ml_test_report.json` | Test results |

---

# PHASE 6 — Final integration, verification and testing

## 6A. Verifying the whole system

```bash
python src/verify_system.py
```

Runs **105 end-to-end checks** covering source modules, preservation of the original
dataset, processed artefacts, cross-phase reconciliation, provenance, ML result
integrity, all 28 API endpoints, error handling and query performance. Databases are
opened read-only. Report: `results/system_verification_report.json`.

Add `--no-api` to skip the endpoint checks when the website is not running.

## 6B. Full test suite

With the website running in another terminal:

```bash
python src/verify_system.py
```

```bash
python -I src/prioritization/test_prioritization.py --api
```

```bash
python src/ml/test_ml.py --api
```

```bash
python src/make_test_report.py
```

**198 tests, 195 passing** (16 Dec 2026) — 105 system verification, 47 Phase 4, 46 Phase 5.
The 3 failing system checks need the original `IndiGenomes_Variants.vcf.gz`, which is not in
`dataset/raw/`.

`make_test_report.py` regenerates `docs/TEST_REPORT.md` from the JSON files the runs
produced, so the document cannot state a result the tests did not record.

## 6C. Reconciled figures

The verification reads these from the databases and matches them against the published
summary files:

| Quantity | Value |
|---|---|
| Total variants | 18,016,257 |
| Gene-annotated | 17,125,998 |
| ClinVar matched | 17,063 |
| VEP records | 9,766 |
| Prioritised | 18,016,257 |
| ML labelled dataset | 5,944 (457 positive) |

The original `IndiGenomes_Variants.vcf.gz` (141,404,347 bytes) was verified **byte-for-byte
unchanged** on 12 Nov 2026. The file is not in `dataset/raw/` at present, so this check cannot
be repeated until it is put back.

## 6D. Issues found in Phase 6 and fixed

| Issue | Severity | Fix |
|---|---|---|
| `page=0` / `page_size=0` silently coerced to defaults instead of rejected — `arg_int(...) or 1` turns an explicit 0 into the default, so the range check never fired | Medium: validation bypass on 3 endpoints | Absent and zero now distinguished; returns HTTP 400 |
| Gene search took 4.75 s because filtering on the joined gene table made SQLite scan 17 M annotation rows | Medium: user-visible latency | Resolve the symbol to its gene index first, so the partial index is used. **4.75 s → 0.027 s**, same 416 BRCA2 variants returned |
| 24 px horizontal overflow at 375 px — `.grid-2` used `minmax(380px, 1fr)` | Low: mobile usability | `minmax(min(380px,100%),1fr)` on all grid rules; zero overflow on every page |

## 6E. Website finalisation

The site has 6 pages (section 7). They were verified at desktop and 375 px mobile widths: **zero console errors, zero
stuck loading states, zero horizontal overflow**, sidebar collapsing correctly to a menu
button on narrow screens.

Every figure displayed traces to a processed file — verification checks 40–48 reconcile
the published summaries against the databases, and checks 59–64 confirm the ML page
reports what the experiment actually produced.

## 6F. Phase 6 documents

| File | Contents |
|---|---|
| `docs/IMPLEMENTATION_STATUS.md` | What is complete, what is not, issues found and fixed, operational constraints, scientific limitations |
| `docs/TEST_REPORT.md` | All 198 tests with test case, expected, actual and status — generated from the runs |
| `results/system_verification_report.json` | Machine-readable form of the 105 checks |
| `requirements.txt` | Dependencies with pinned versions, and a note on what is deliberately unused |

---

## 5. Project structure

```
5th sem EL/
│
├── run.py                              Start the website (one command)
├── run_annotation.py                   Run the Phase 3 annotation pipeline
├── requirements.txt                    Dependencies with pinned versions
├── docs/
│   ├── IMPLEMENTATION_STATUS.md        Phase 6 verified status report
│   └── TEST_REPORT.md                  Phase 6 test report (198 tests)
├── config/
│   └── prioritization.json             Phase 4 rules, thresholds and weights (editable)
├── models/
│   └── variant_classifier_v1.joblib    Phase 5 serialised model + metadata
├── README.md                           This file
│
├── dataset/
│   ├── raw/                               INDIAN COHORT DATA
│   │   ├── IndiGenomes_Variants.vcf.gz    Original download, never modified
│   │   └── IndiGenomes_Variants.vcf       Uncompressed copy (optional, 846 MB)
│   │
│   ├── annotation_sources/                EXTERNAL REFERENCE DATABASES
│   │   ├── Homo_sapiens.GRCh38.116.chr.gtf.gz   Ensembl gene models (141 MB)
│   │   ├── clinvar_GRCh38.vcf.gz                NCBI ClinVar (202 MB)
│   │   └── sources_provenance.json              Versions, URLs, sizes, checksums
│   │
│   └── processed/
│       ├── variants.db                    Phase 1: 18,016,257 rows, indexed
│       ├── variant_statistics.json        Phase 1 statistics
│       ├── chromosome_statistics.csv      Per-contig breakdown (630 contigs)
│       ├── variants_sample.csv            Readable 1-in-400 extract (45,040 rows)
│       ├── annotations.db                 Phase 3: genes, regions, ClinVar, VEP
│       ├── annotation_gene_summary.json   Phase 3 gene/region statistics
│       ├── annotation_clinvar_summary.json  Phase 3 ClinVar statistics
│       └── annotation_vep_summary.json    Phase 3 VEP statistics
│
├── src/
│   ├── data_processing/
│   │   └── process_vcf.py                 Phase 1 VCF pipeline
│   ├── annotation/                        Phase 3
│   │   ├── fetch_sources.py               Download sources, record provenance
│   │   ├── annotate_genes.py              Gene and genomic region assignment
│   │   ├── annotate_clinvar.py            ClinVar exact-allele matching
│   │   ├── annotate_vep.py                Ensembl VEP over a documented subset
│   │   └── verify_annotation.py           Independent verification against sources
│   ├── verify_system.py                   Phase 6 end-to-end verification (105 checks)
│   ├── make_test_report.py                Phase 6 test-report generator
│   ├── ml/                                Phase 5
│   │   ├── diagnose_features.py           Pre-training leakage and bias analysis
│   │   ├── dataset.py                     Feature sets and exclusion list
│   │   ├── models.py                      Baselines, model zoo, metrics
│   │   ├── experiment.py                  The bias-aware experiment
│   │   └── test_ml.py                     Test suite (42 tests)
│   ├── prioritization/                    Phase 4
│   │   ├── engine.py                      Rule set and scoring (reusable module)
│   │   ├── run_prioritization.py          Apply the engine to the catalogue
│   │   └── test_prioritization.py         Test suite (47 tests)
│   └── api/
│       └── app.py                         Flask backend + JSON API
│
├── frontend/
│   ├── index.html                         Single-page application
│   ├── styles.css                         Stylesheet
│   ├── app.js                             Routing, charts, tables
│   └── vendor/chart.umd.min.js            Chart.js, bundled for offline use
│
├── results/
│   ├── pipeline_log.txt                   Phase 1 run log
│   ├── annotation_pipeline_log.txt        Phase 3 run log
│   ├── annotation_verification.json       Verification report
│   ├── prioritization_log.txt             Phase 4 run log
│   ├── prioritized_variants.csv           Phase 4 exported prioritised variants
│   ├── prioritization_test_report.json    Phase 4 test results
│   ├── ml_feature_diagnostics.json        Phase 5 leakage/bias diagnostics
│   ├── vep_extension_log.txt              Phase 5 VEP extension log
│   ├── ml_test_report.json                Phase 5 test results
│   └── server_log.txt                     Server log
│
└── notebooks/                             (empty, for later analysis)
```

**The folder layout keeps the separation explicit.** `dataset/raw/` holds Indian cohort
data. `dataset/annotation_sources/` holds external reference databases. They are never
merged into one table: annotation results live in their own database, keyed back to the
variant records by row id.

### A note on `variants.csv`

The original plan called for `variants.csv`. Writing all 18,016,257 records to CSV would
produce an unusable file of roughly 1 GB that no spreadsheet could open and that the web
app could not query.

Instead the records go into **`variants.db`** (SQLite, indexed on chromosome and position),
which the Variant Explorer queries directly — any filtered page returns in well under a
second. A readable **`variants_sample.csv`** (45,040 rows) is also written for inspection.
This is a deliberate design decision, not an omission.

---

## 6. Technology stack and why

| Layer | Choice | Reason |
|---|---|---|
| Processing | Python standard library (`gzip`, `sqlite3`, `csv`, `json`) | No installation needed; streams in constant memory |
| Storage | SQLite | Handles 18 M rows with fast indexed queries; a single file, no server to run |
| Backend | Flask | Already installed and working on this machine; small enough to read in one sitting |
| Frontend | Plain HTML/CSS/JavaScript | No build step, no `npm install`, nothing to break before a demonstration |
| Charts | Chart.js (bundled locally) | Interactive charts that work with **no internet connection** |

**Note on FastAPI:** FastAPI 0.125 is installed on this machine but is broken here —
it requires pydantic v2 while pydantic 1.10.26 is installed, so it fails on import.
Flask was chosen rather than modifying your Python environment the night before the
demonstration. If you ever want FastAPI, run `pip install -U pydantic` first.

---

## 7. Website pages

Listed in sidebar order.

| Page | Contents |
|---|---|
| **Dashboard** | Project introduction with buttons to Machine Learning and Variant Investigation, recent investigations, charts of variant types and variants per chromosome, and a dataset summary |
| **Machine Learning** | The classification task, dataset size and gene-grouped split, model comparison table (5 models + 2 baselines) on the held-out test set with a ROC-AUC / PR-AUC chart, shaded confusion matrix of the saved model, held-out-chromosome check, and a **Try the model** form that scores a feature combination with the saved model (`/api/ml/inspect`) |
| **Variant Investigation** | Look up one variant: ML prediction, research priority with score breakdown, annotation (gene, region, consequence, VEP impact, SIFT / PolyPhen-2, gnomAD frequency), ClinVar significance and PubMed papers, with PDF download and pin-to-report. A second tab searches PubMed. Gene and region searches from the top bar open a filterable variant list here |
| **Reports** | Compile pinned variants, gene dossiers and investigator notes into Markdown or PDF reports |
| **Evidence Analysis** | Short summary: annotated, ClinVar-matched and VEP-covered variant counts, a chart of the ten most common VEP consequences, and ClinVar significance and review-star tables |
| **Methodology** | Dataset source and structure, processing, annotation, prioritisation and ML pipeline with a pipeline diagram, variant classification rules |

The interface uses a plain light theme by default (white panels, one blue accent, no
gradients) so it reads cleanly on a projector during a demo. The **Dark mode** /
**Light mode** button in the top bar switches theme on every page, and the choice is
remembered in that browser. Printed pages always use the light colours.

Opening a pinned variant on the Reports page shows a **variant detail drawer** with, in clearly
separated blocks: what the source dataset holds, what this pipeline derived, what the
external annotation databases say (gene, region, ClinVar, VEP, SIFT/PolyPhen — each with
its evidence-type badge) and the annotation source versions.

---

## 8. API reference

The backend exposes a JSON API; the website is just a client of it.

| Endpoint | Returns |
|---|---|
| `GET /api/health` | Whether processed outputs exist |
| `GET /api/summary` | Headline numbers for the dashboard |
| `GET /api/dataset` | Provenance, header, data model, limitations |
| `GET /api/stats` | The complete statistics document |
| `GET /api/variant-types` | Counts, definitions, VRT codes, SNV and indel detail |
| `GET /api/chromosomes?contig_class=primary` | Per-contig counts |
| `GET /api/chromosome-list` | Contigs for the explorer dropdown |
| `GET /api/variants?chrom=1&vtype=SNV&page=1&page_size=25` | Paginated variant records |
| `GET /api/variant?chrom=1&pos=10190&ref=C&alt=A` | One variant in full, including its annotation block |

Phase 3 annotation endpoints:

| Endpoint | Returns |
|---|---|
| `GET /api/annotation/status` | Which annotation stages have been run |
| `GET /api/annotation/summary` | Everything on the Annotation Overview page |
| `GET /api/annotation/genes?q=BRCA` | Gene search with variant counts |
| `GET /api/annotation/variants?gene=BRCA2&region=cds` | Paginated annotated variants |
| `GET /api/annotation/variant?chrom=13&pos=32315410&ref=C&alt=G` | Full annotation for one variant |

Phase 4 prioritisation endpoints:

| Endpoint | Returns |
|---|---|
| `GET /api/priority/status` | Whether the engine has been run, and its metadata |
| `GET /api/priority/summary` | All counts, rule catalogue, configuration, limitations |
| `GET /api/priority/rules` | The rule book and the active configuration |
| `GET /api/priority/variants?category=high&sort=score` | Paginated prioritised variants |
| `GET /api/priority/variant?chrom=1&pos=1045487&ref=C&alt=T` | Full evidence, rule, score breakdown and traceability for one variant |

Phase 5 machine-learning endpoints:

| Endpoint | Returns |
|---|---|
| `GET /api/ml/status` | Which Phase 5 artefacts exist |
| `GET /api/ml/results` | The full experiment record |
| `GET /api/ml/diagnostics` | The pre-training leakage and bias analysis |
| `GET /api/ml/vep-coverage` | Annotation coverage before and after extension |
| `GET /api/ml/inspect?vep_impact=HIGH&...` | What the model outputs for given feature values, beside the one-rule answer |

Useful filters on `/api/annotation/variants`: `chrom`, `pos_min`, `pos_max`, `gene`,
`region` (`cds`, `exonic`, `intronic`, `intergenic`), `clinsig`, `has_clinvar=1`,
`has_vep=1`, `page`, `page_size`.

Example you can run in a browser while demonstrating:

```bash
curl "http://127.0.0.1:8000/api/variants?chrom=7&vtype=Insertion&pos_min=1000000&pos_max=2000000"
```

---

## 9. Data integrity rules followed

1. Every statistic displayed is computed from the actual file by `process_vcf.py`.
2. No statistic is hardcoded anywhere in the front end.
3. No sample IDs or genotype values are invented — the site states plainly that none exist.
4. No phenotype labels are invented; none are present in this dataset.
5. No individual-level disease or trait prediction is performed or claimed.
6. No machine-learning results are shown, because no model was trained at this stage.
7. Unavailable fields are labelled "not present in file" rather than left blank or filled in.
8. The original `.vcf.gz` is opened read-only and never modified.
9. No external annotation data is mixed into the Indian source dataset.
10. The 846 MB file is streamed line by line; memory use stays flat.
11. Re-running the pipeline on the same input reproduces identical outputs.

Phase 3 adds:

13. No annotation value is invented. A field absent from the source is shown as absent.
14. Database absence is never presented as evidence of safety — the interface says so
    wherever a ClinVar record is missing.
15. Experimentally established information, database-reported assertions and
    computational predictions carry distinct labels and are never merged.
16. External annotation databases are stored in their own folder and their own database,
    and are never written into the Indian cohort variant table.
17. The exact version, URL, size, timestamp and checksum of every external source is
    recorded in `sources_provenance.json` and shown in the interface.
18. Variant matching is exact on chromosome, position, REF and ALT. Positions that match
    on coordinate but not on allele are counted and reported rather than force-matched.
19. Assembly compatibility is verified rather than assumed, by an automated check.
20. No claim is made that any annotation proves a variant causes disease, and no
    clinical diagnosis or treatment recommendation is produced anywhere.

Phase 4 adds:

21. Priority is research prioritisation and is never equated with pathogenicity; the
    interface says so on every prioritisation page and in every variant detail view.
22. Every result records the single rule that produced it, and the drawer re-derives
    that result live from the same evidence to prove it is traceable.
23. A score is computed only where ClinVar or VEP evidence exists; a test enforces that
    no score may exist without evidence.
24. Missing evidence is listed explicitly for every variant rather than left blank.
25. All thresholds and weights live in config/prioritization.json, and tests confirm
    that changing them changes the outcome.
26. Phases 1-3 outputs are opened read-only; prioritisation writes to its own database.
27. The catch-all rule's firing count is reported, so gaps in the rule set are visible
    rather than hidden.

Phase 5 adds:

28. No genotype, phenotype or label was invented, and no synthetic data was used.
29. Cohort-level variant records are never treated as an individual genotype matrix;
    phenotype prediction was ruled out explicitly for that reason.
30. Fields that ship inside the ClinVar record alongside the label (MC, CLNVC,
    review status, conditions) are excluded from every feature set, and a test
    enforces it.
31. Gene identity is used only to group the splits, never as a feature.
32. SIFT and PolyPhen-2 are isolated in a feature set labelled circular, and the
    headline comparison excludes them.
33. Splits are grouped by gene and asserted disjoint; the decision threshold is tuned
    on training folds only; the test set is evaluated once.
34. The reported verdict is recomputed from the comparison table by a test, so the
    prose cannot drift from the numbers.
35. A negative result is reported as a finding rather than tuned away.
36. No clinical validity, diagnosis or disease prediction is claimed anywhere, and a
    test scans the results file for unqualified clinical language.

---

## 10. Troubleshooting

**"ERROR: the processed dataset is missing"**
Run step 1 first: `python -I src/data_processing/process_vcf.py`

**"No module named flask"**
Run `pip install flask`

**Port 8000 already in use**
Another copy of the server is running. Close that terminal window, or edit `PORT` in `run.py`.

**The page shows "API unreachable"**
The server is not running. Start it with `python run.py` and keep that window open.

**Browser shows an old version of the page**
Press `Ctrl+F5` to force a reload.

**Queries stall, or the database seems to change size / lose tables**
This project folder is inside OneDrive, and the databases are large (848 MB + 537 MB).
While OneDrive is syncing them, reads can briefly see a partially materialised file.
It settles on its own, but before the demonstration it is worth right-clicking the
`5th sem EL` folder in File Explorer and choosing **"Always keep on this device"**, so
Windows never has to fetch the databases back from the cloud mid-query.

**"annotations.db not found" on the annotation pages**
The Phase 3 pipeline has not been run. Run `python run_annotation.py`. Phase 1 and 2
features keep working without it.

**The annotation pipeline stops partway**
Stages are independent and completed ones do not need repeating:
`python run_annotation.py --only clinvar` resumes at that stage. Downloads resume from
where they stopped, so a dropped connection costs only the remaining bytes.

**VEP stage fails with a network error**
It needs internet and the public Ensembl API. Everything else works without it; run
`python run_annotation.py --skip-fetch --skip-vep` to build the rest.

**"prioritization.db not found" on the prioritisation pages**
Run `python -I src/prioritization/run_prioritization.py`. Phases 1-3 keep working without it.

**I changed config/prioritization.json and nothing changed**
The engine must be re-run for the new rules to take effect:
`python -I src/prioritization/run_prioritization.py`. The Priority Overview page shows
the configuration version actually in force.

**"The experiment has not been run yet" on the ML page**
Run `python -I src/annotation/extend_vep_labelled.py` then `python src/ml/experiment.py`.
Phases 1-4 keep working without them.

**ModuleNotFoundError: sklearn when running the ML scripts**
You used `python -I`. The ML scripts need site-packages, so run them with plain `python`.

**Why `python -I` for the pipeline but plain `python` for the server?**
`-I` is isolated mode: it uses only the standard library, which proves the pipeline has
no hidden dependencies and protects it from anything unexpected on the Python path.
The server needs Flask from site-packages, so it runs in normal mode.

---

## 11. Reclaiming disk space (optional)

`dataset/raw/` holds both the compressed and uncompressed copies of the VCF.
The pipeline reads the `.gz` file, so the 846 MB uncompressed copy is not needed:

```bash
del "dataset\raw\IndiGenomes_Variants.vcf"
```

**Keep `IndiGenomes_Variants.vcf.gz`** — it is the original dataset.

---

## 12. Current scope and next stages

**Completed — Phase 1 and 2:** dataset inspection and validation, VCF processing
pipeline, statistical outputs, interactive website connected to real processed results.

**Completed — Phase 3:** gene and genomic-region annotation of the whole primary
assembly, ClinVar clinical-assertion matching, Ensembl VEP consequences over a
documented subset, annotation provenance and versioning, independent verification
against the source databases, annotation dashboard pages and variant detail views.

**Completed — Phase 4:** evidence-based prioritisation engine with a configurable,
documented rule set; category, evidence tier, score and applied rule for all 18,016,257
variants; per-variant explanations and missing-evidence records; exported prioritised
dataset; prioritisation dashboard pages and variant evidence details; a 47-test suite
covering rule logic, database integrity, traceability, configurability, performance and
API integration.

**Completed — Phase 5:** ML feasibility assessment across options A-E; pre-training
leakage and bias diagnostics; VEP coverage extended from chromosomes 1-2 to all labelled
variants; a bias-aware supervised experiment with gene-grouped validation, two baselines,
three feature sets and full metrics; permutation-importance explainability; a serialised
model with metadata; a model inspector; and a 42-test suite including leakage guards.

**Deliberately not implemented yet:** phenotype prediction (impossible without matched
genotype-phenotype data), unsupervised gene-profile clustering, deployment and the final
academic documentation phase.

The prediction component of GenomePredict India requires a dataset with individual-level
genotypes **and** measured phenotypes for the same participants. The IndiGenomes variant
catalogue does not provide that, and this application is careful never to imply otherwise.

---

## Changelog

**16 Dec 2026 — demo clean-up (Sustain X 2026)**
- Added a **Machine Learning** page (`#/ml`): task, split, model comparison, confusion
  matrix, held-out-chromosome check and a live "Try the model" form.
- Restyled the site to a plain light theme; removed gradients, glow effects, page
  animations and decorative icons; shortened page subtitles and sidebar labels.
- Removed clutter: the "Recently Generated Reports" dashboard panel, the
  limitations / caveats / provenance lists (dashboard, investigation view, variant
  drawer, Methodology page, report preview, Markdown and PDF exports) and the rule
  "limitation" line in the variant drawer.
- README: removed the sections describing the removed panels and updated the
  website pages table.
- Dashboard: the "Gene & Region Overlap" and "Local ClinVar" pipeline stages now show
  Ready when finished (the page was reading the stage status in the wrong format).
- Removed the "Limitation" line from each rule in the Recommendations rulebook and the
  "Does not mean" notes on Evidence Analysis (rule limitations stay in the API data).
- Fixed cut-off last columns in "Rules Driving Assignments" and the evidence
  completeness table; long text now wraps.
- Fixed the "Gene ID & Biotype" label, which displayed a stray `&amp;`.
- Added a **Dark mode / Light mode** button in the top bar. Light is the default, the
  choice is saved in the browser, and printing always uses the light colours.
- Added simple charts, drawn with the local Chart.js file so they work offline: variant
  types and variants per chromosome (Dashboard), ROC-AUC / PR-AUC by model (Machine
  Learning) and the ten most common VEP consequences (Evidence Analysis).
- Machine Learning: the confusion matrix is now a shaded 2x2 grid. Each cell is shaded by
  its share of the actual class.
- Methodology: added a pipeline diagram.
- Simplified **Variant Investigation**: removed the Batch Screening and Catalogue Browser
  tabs, workflow trail, provenance key, database status cards, evidence-completeness and
  missing-evidence panels, suggestions and nearby variants. Added the ML prediction for
  the variant. Gene and region searches still open the variant list.
- Simplified **Evidence Analysis** to three summary cards, the VEP chart and two ClinVar
  tables. The old ClinVar table listed classes alphabetically and left out "Uncertain
  significance", the largest class; it is now sorted by size.
- Removed the **Recommendations** page. Old links to it open the Dashboard. The priority
  category and score still appear on each variant, and the API is unchanged.
- Sidebar order is now Dashboard, Machine Learning, Variant Investigation, Reports,
  Evidence Analysis, Methodology. The Dashboard leads with the Machine Learning button.
- Dashboard: removed the "Start Variant Investigation" form, the row of dataset chips under
  the heading, the "External Database Connections" panel and the "Pipeline Status" panel.
  Variants are looked up on the Variant Investigation page or from the search box at the top
  of every page. The API endpoints behind these panels are unchanged.
- Predictions on the website now use the model's tuned decision threshold (0.93), the one
  behind the reported test metrics. The "Try the model" form previously used 0.5, where
  precision on the test set is only 0.35.
- Updated the PPT (`GenomePredict_India_Updated_Phase1.pptx`) to match the current website: new
  light-mode screenshots, 6 pages, 16 rules, 38 API endpoints and 195 of 198 tests passing. The
  slide order and design are unchanged. The old copy is in `docs/backup_2026-12-16_ppt/`.
- Evidence Analysis: fixed the "Top 10 VEP Consequences" chart. It read an old summary file with
  4,970 records; `/api/evidence/summary` now counts all 9,766 records in the database (missense
  3,869, not 3,096). The other numbers on the page were checked and already matched.
- Rewrote the PPT text in short, easy sentences that describe the updated project (Machine
  Learning page, live prediction, new charts, light and dark mode). Slide 5 no longer says the
  project predicts a cognitive phenotype. Slide order and design are unchanged.
- Updated the PPT content to the current project: introduction, problem, objectives, methodology,
  outcomes and conclusion. Redrew the pipeline diagram (it now includes the machine learning flow)
  and the architecture diagram with `docs/make_slide_diagrams.py`. The outline now matches the slides.
- No pipeline, rule engine, model training or database content was changed.
- Checked the README and PPT numbers against the saved results. README: corrected the four
  priority category counts, the one-rule baseline ROC-AUC (0.9746) and precision (1.0000), the
  VEP coverage and the page count. PPT: feature importance now also names VEP consequence.
- `run.py` now lets devices on the same network open the site and prints the address to share.
  Set `GP_HOST=127.0.0.1` to keep it on this PC only. `start.bat` works as before.
- Added `docs/papers/`: a draft review paper (`GenomePredict_India_Draft_Paper.docx`, IEEE
  conference two-column format) and an IEEE Access paper (`GenomePredict_India_IEEE_Access.docx`),
  each with a PDF preview. All figures were drawn from the saved results; the papers include the
  leakage controls, limitations and the one-rule comparison. No code or data was changed.
- Added `docs/report/GenomePredict_India_EL_Report.docx` (Experiential Learning report in the RVCE
  report format, with a PDF preview) and `docs/poster/GenomePredict_India_Poster.pptx` (A2 poster
  in the RVCE poster format, with a PDF preview). Cluster name, evaluators, cluster head, personal
  reflections and QR codes are left as placeholders to fill in. No code or data was changed.
- Prepared the project for GitHub: added a `.gitignore` and the "Files not in the GitHub
  repository" section, which lists what is left out and how to rebuild it.
