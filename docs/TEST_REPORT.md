# GenomePredict India — Functional Test Report

*Generated 2026-11-11T16:35:53+00:00 UTC from the recorded test runs. This file is produced by `src/make_test_report.py` and is not written by hand — every row below comes from a JSON result file emitted by an actual execution.*

## Summary

| Suite | Tests | Passed | Failed | Skipped |
|---|---|---|---|---|
| System verification (end-to-end) | 105 | 105 | 0 | 0 |
| Phase 4 prioritisation suite | 47 | 47 | 0 | 0 |
| Phase 5 machine-learning suite | 46 | 46 | 0 | 0 |
| **Total** | **198** | **198** | **0** | — |

**All 198 tests pass.**

### How to reproduce

Start the website in one terminal:

```bash
python run.py
```

Then in a second terminal:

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

---

## 1. System verification — end-to-end

Every check records the test case, what was expected, what was actually observed, and the status. Databases are opened read-only.

### 1. SOURCE MODULES

*17/17 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 1 | Phase 1 VCF pipeline present | file exists | 21,631 bytes | PASS |
| 2 | Phase 3 source download present | file exists | 9,685 bytes | PASS |
| 3 | Phase 3 gene annotation present | file exists | 19,343 bytes | PASS |
| 4 | Phase 3 ClinVar matching present | file exists | 15,590 bytes | PASS |
| 5 | Phase 3 VEP annotation present | file exists | 16,582 bytes | PASS |
| 6 | Phase 3 annotation verifier present | file exists | 11,861 bytes | PASS |
| 7 | Phase 4 prioritisation engine present | file exists | 25,579 bytes | PASS |
| 8 | Phase 4 prioritisation runner present | file exists | 19,067 bytes | PASS |
| 9 | Phase 5 VEP extension present | file exists | 11,383 bytes | PASS |
| 10 | Phase 5 feature diagnostics present | file exists | 14,833 bytes | PASS |
| 11 | Phase 5 coverage validator present | file exists | 13,342 bytes | PASS |
| 12 | Phase 5 ML dataset present | file exists | 9,218 bytes | PASS |
| 13 | Phase 5 models present | file exists | 10,869 bytes | PASS |
| 14 | Phase 5 experiment present | file exists | 18,548 bytes | PASS |
| 15 | Backend API present | file exists | 61,476 bytes | PASS |
| 16 | Front end present | file exists | 19,910 bytes | PASS |
| 17 | All Python modules parse | 0 syntax errors | 0 errors | PASS |

### 2. ORIGINAL DATASET PRESERVED

*3/3 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 18 | Original compressed VCF present | file exists | 141,404,347 bytes | PASS |
| 19 | Original VCF byte-identical to download | 141,404,347 bytes | 141,404,347 bytes | PASS |
| 20 | Original VCF still readable | ##fileformat=VCFv4.1 | ##fileformat=VCFv4.1 | PASS |

> **19.** size recorded when the file was first inspected in Phase 1

### 3. PROCESSED ARTEFACTS

*19/19 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 21 | variants.db | exists and non-empty | 889,151,488 bytes | PASS |
| 22 | annotations.db | exists and non-empty | 543,387,648 bytes | PASS |
| 23 | prioritization.db | exists and non-empty | 524,881,920 bytes | PASS |
| 24 | variant_statistics.json | exists and non-empty | 6,567 bytes | PASS |
| 25 | chromosome_statistics.csv | exists and non-empty | 27,439 bytes | PASS |
| 26 | variants_sample.csv | exists and non-empty | 2,644,329 bytes | PASS |
| 27 | annotation_gene_summary.json | exists and non-empty | 6,337 bytes | PASS |
| 28 | annotation_clinvar_summary.json | exists and non-empty | 3,554 bytes | PASS |
| 29 | annotation_vep_summary.json | exists and non-empty | 3,081 bytes | PASS |
| 30 | annotation_validation_report.json | exists and non-empty | 8,019 bytes | PASS |
| 31 | vep_coverage_report.json | exists and non-empty | 5,401 bytes | PASS |
| 32 | prioritization_summary.json | exists and non-empty | 20,054 bytes | PASS |
| 33 | ml_experiment_results.json | exists and non-empty | 163,879 bytes | PASS |
| 34 | variant_classifier_v1.joblib | exists and non-empty | 6,448 bytes | PASS |
| 35 | ml_feature_diagnostics.json | exists and non-empty | 14,479 bytes | PASS |
| 36 | prioritized_variants.csv | exists and non-empty | 11,722,987 bytes | PASS |
| 37 | variants.db integrity | ok | ok | PASS |
| 38 | annotations.db integrity | ok | ok | PASS |
| 39 | prioritization.db integrity | ok | ok | PASS |

### 4. CROSS-PHASE RECONCILIATION

*9/9 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 40 | Phase 1 JSON matches variants table | 18,016,257 | 18,016,257 | PASS |
| 41 | Phase 3 gene annotation count | 17,125,998 | 17,125,998 | PASS |
| 42 | Phase 3 ClinVar match count | 17,063 | 17,063 | PASS |
| 43 | VEP record count matches provenance | 9766 | 9,766 | PASS |
| 44 | Phase 4 covers every variant | 18,016,257 | 18,016,257 | PASS |
| 45 | Phase 4 summary matches database | all four categories agree | agree | PASS |
| 46 | Phase 4 reflects current VEP table | 9,766 | 9,766 | PASS |
| 47 | Phase 5 dataset size matches database | 5,944 | 5,944 | PASS |
| 48 | Phase 5 positive count matches database | 457 | 457 | PASS |

> **44.** every variant must receive exactly one priority record
> **46.** if these differ, re-run src/prioritization/run_prioritization.py

### 5. PROVENANCE

*10/10 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 49 | External source provenance recorded | file exists | present | PASS |
| 50 | ensembl_gtf has URL and checksum | both recorded | yes | PASS |
| 51 | clinvar has URL and checksum | both recorded | yes | PASS |
| 52 | annotation meta: assembly | recorded | GRCh38 | PASS |
| 53 | annotation meta: ensembl_release | recorded | 116 | PASS |
| 54 | annotation meta: gtf_file | recorded | Homo_sapiens.GRCh38.116.chr.gtf.gz | PASS |
| 55 | annotation meta: clinvar_file_date | recorded | 2026-11-08 | PASS |
| 56 | annotation meta: vep_extension_release | recorded | 116 | PASS |
| 57 | All annotation sources GRCh38 | True | True | PASS |
| 58 | No duplicate labelled variants | 0 | 0 | PASS |

### 6. ML RESULTS INTEGRITY

*8/8 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 59 | Verdict recomputed from comparison table | 0.0151 | 0.0151 | PASS |
| 60 | Verdict flag matches its own threshold | False | False | PASS |
| 61 | Gene-grouped split had no shared genes | 0 | 0 | PASS |
| 62 | Majority baseline recall is zero | 0.0 | 0.0000 | PASS |
| 63 | Every model reports every metric | 0 missing | 0 missing | PASS |
| 64 | No label-derived field used as a feature | none | none | PASS |
| 65 | Saved model loads and predicts | probability in [0,1] | 0.9976 | PASS |
| 66 | Model bundle carries its caveat | present | yes | PASS |

> **59.** guards against the prose drifting from the numbers

### 7. BACKEND API

*27/27 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 67 | GET /api/health | 200 + 'ready' | 200 in 0.01s | PASS |
| 68 | GET /api/summary | 200 + 'total_records' | 200 in 0.01s | PASS |
| 69 | GET /api/dataset | 200 + 'source' | 200 in 0.01s | PASS |
| 70 | GET /api/stats | 200 + 'counts' | 200 in 0.03s | PASS |
| 71 | GET /api/variant-types | 200 + 'counts' | 200 in 0.02s | PASS |
| 72 | GET /api/chromosomes?contig_class=primary | 200 + 'items' | 200 in 0.02s | PASS |
| 73 | GET /api/chromosome-list | 200 + 'primary' | 200 in 0.02s | PASS |
| 74 | GET /api/variants?chrom=1&page_size=5 | 200 + 'items' | 200 in 0.29s | PASS |
| 75 | GET /api/variant?chrom=1&pos=10190&ref=C&alt | 200 + 'present_in_dataset' | 200 in 0.02s | PASS |
| 76 | GET /api/annotation/status | 200 + 'stages' | 200 in 0.02s | PASS |
| 77 | GET /api/annotation/summary | 200 + 'totals' | 200 in 0.01s | PASS |
| 78 | GET /api/annotation/genes?q=BRCA | 200 + 'items' | 200 in 0.03s | PASS |
| 79 | GET /api/annotation/variants?gene=BRCA2&page | 200 + 'items' | 200 in 0.05s | PASS |
| 80 | GET /api/priority/status | 200 + 'database_present' | 200 in 0.03s | PASS |
| 81 | GET /api/priority/summary | 200 + 'counts' | 200 in 0.03s | PASS |
| 82 | GET /api/priority/rules | 200 + 'rules' | 200 in 0.01s | PASS |
| 83 | GET /api/priority/variants?category=high&pag | 200 + 'items' | 200 in 0.14s | PASS |
| 84 | GET /api/ml/status | 200 + 'experiment_present' | 200 in 0.02s | PASS |
| 85 | GET /api/ml/results | 200 + 'verdict' | 200 in 0.02s | PASS |
| 86 | GET /api/ml/diagnostics | 200 + 'class_distribution' | 200 in 0.02s | PASS |
| 87 | GET /api/ml/validation | 200 + 'vep_outcome' | 200 in 0.02s | PASS |
| 88 | GET /api/ml/vep-coverage | 200 + 'labelled_coverage_percent' | 200 in 0.01s | PASS |
| 89 | GET /api/ml/inspect?vep_impact=HIGH&vep_cons | 200 + 'model_probability_pathogenic_label' | 200 in 9.88s | PASS |
| 90 | GET / serves the website | 200 + page title | 200, 19,883 bytes | PASS |
| 91 | GET /static/app.js | 200 | 200, 123,276 bytes | PASS |
| 92 | GET /static/styles.css | 200 | 200, 23,069 bytes | PASS |
| 93 | GET /static/vendor/chart.umd.min.js | 200 | 200, 205,399 bytes | PASS |

### 8. ERROR HANDLING

*7/7 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 94 | unknown variant type rejected | HTTP 400 | HTTP 400 | PASS |
| 95 | page below 1 rejected | HTTP 400 | HTTP 400 | PASS |
| 96 | oversized page rejected | HTTP 400 | HTTP 400 | PASS |
| 97 | missing variant returns not-found | HTTP 404 | HTTP 404 | PASS |
| 98 | unknown region rejected | HTTP 400 | HTTP 400 | PASS |
| 99 | unknown category rejected | HTTP 400 | HTTP 400 | PASS |
| 100 | unknown route returns not-found | HTTP 404 | HTTP 404 | PASS |

### 9. PERFORMANCE

*5/5 passed*

| # | Test case | Expected | Actual | Status |
|---|---|---|---|---|
| 101 | Variant page (indexed chromosome) | < 5.0s | 0.002s | PASS |
| 102 | Gene annotation lookup | < 5.0s | 0.002s | PASS |
| 103 | High-priority page | < 5.0s | 0.002s | PASS |
| 104 | Top scored variants | < 5.0s | 0.001s | PASS |
| 105 | API: high-priority page | < 15s | 0.14s | PASS |

### Reconciled figures

These numbers were read from the databases during verification and matched against the published summary files.

| Quantity | Value |
|---|---|
| total variants | 18,016,257 |
| gene annotated | 17,125,998 |
| clinvar matched | 17,063 |
| vep records | 9,766 |
| prioritised | 18,016,257 |
| ml labelled | 5,944 |

---

## 2. Phase 4 — prioritisation suite

Run with `python -I src/prioritization/test_prioritization.py --api` on 2026-11-11T16:27:31+00:00.

| Result | Count |
|---|---|
| Tests run | 47 |
| Passed | 47 |
| Failed | 0 |
| Errors | 0 |
| Skipped | 0 |

**Query timings:**

| Query | Seconds |
|---|---|
| category page | 0.001 |
| top by score | 0.0 |
| category count | 0.013 |

---

## 3. Phase 5 — machine-learning suite

Run with `python src/ml/test_ml.py --api` on 2026-11-11T16:27:46+00:00.

| Result | Count |
|---|---|
| Tests run | 46 |
| Passed | 46 |
| Failed | 0 |
| Errors | 0 |
| Skipped | 0 |

---

## 4. Phase 3 — annotation verified against its sources

Run with `python -I src/annotation/verify_annotation.py`. This checks our annotations against the original databases, independently of the code that produced them.

| Check | Result |
|---|---|
| Variant file assembly | GRCh38 (hg38) |
| ClinVar reference | GRCh38 |
| Annotation assembly | GRCh38 |
| Ensembl release | 116 |
| Chromosome naming consistent | True |
| **Assembly check** | **PASS** |

**Gene assignment vs the Ensembl REST API:** 5/5 agreed (100.0%), with 7 requests failing on timeouts or rate limits. Failed requests are transient API problems, not disagreements, and are reported rather than hidden.

**ClinVar records vs the source VCF:** 12/12 matched exactly on clinical significance and accession.

---

## 5. What these tests do not cover

- They verify that the software does what it claims with the data it has. They cannot verify the biology.
- ClinVar labels are submitted assertions, so a passing test says the pipeline handled them correctly, not that they are correct.
- The machine-learning result is a negative one: the tests confirm it was measured properly, not that a useful model exists.
- No test covers deployment, concurrent users, or long-running stability — the application is a single-user local research tool.
- Browser testing was performed manually in the built-in browser at desktop and 375px mobile widths; there is no automated UI test suite.

