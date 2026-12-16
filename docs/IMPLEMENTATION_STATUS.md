# GenomePredict India — Implementation Status Report

**Phase 6 verification.** Every claim below was checked by running the code, not by
reading it. The evidence is in `results/system_verification_report.json` (105 checks)
and `docs/TEST_REPORT.md` (198 tests).

**Verified state: 198/198 tests passing.**

---

## 1. Completed and verified

| Module | What it does | Verified by |
|---|---|---|
| **Phase 1** — `src/data_processing/process_vcf.py` | Streams the 18,016,257-record IndiGenomes VCF, classifies every variant, writes SQLite + JSON + CSV | Checks 40, 21–26 |
| **Phase 3a** — `src/annotation/fetch_sources.py` | Downloads Ensembl GTF 116 and ClinVar (GRCh38), records URL, size, timestamp and checksum | Checks 53–55 |
| **Phase 3b** — `src/annotation/annotate_genes.py` | Assigns gene, biotype and genomic region to all 17,125,998 primary-assembly variants | Check 41 |
| **Phase 3c** — `src/annotation/annotate_clinvar.py` | Exact-allele match against ClinVar; 17,063 matched | Check 42 |
| **Phase 3d** — `src/annotation/annotate_vep.py` | Ensembl VEP consequences via REST | Check 43 |
| **Phase 3e** — `src/annotation/verify_annotation.py` | Independent verification against the source databases | Executed; 12/12 ClinVar, 5/5 gene calls agree |
| **Phase 4** — `src/prioritization/` | Rule-based research prioritisation of all 18,016,257 variants | Checks 44–46, 47-test suite |
| **Phase 5a** — `src/ml/diagnose_features.py` | Pre-training leakage and bias diagnostics | `results/ml_feature_diagnostics.json` |
| **Phase 5b** — `src/annotation/extend_vep_labelled.py` | VEP coverage of labelled variants from 19.3% to 100% | `vep_coverage_report.json` |
| **Phase 5c** — `src/ml/annotation_coverage_report.py` | Final-state annotation validation | Checks 56–58 |
| **Phase 5d** — `src/ml/experiment.py` | Bias-aware supervised experiment, 5 model families × 3 feature sets | Checks 59–66, 46-test suite |
| **Backend** — `src/api/app.py` | 25 JSON API endpoints over the processed data (plus 2 static routes) | Checks 67–93 |
| **Front end** — `frontend/` | 12-page single-page dashboard | Manual browser verification, desktop and 375 px |

### Data flow, verified end to end

```
IndiGenomes VCF (141,404,347 bytes, unchanged)
   → variants.db           18,016,257 records
   → annotations.db        17,125,998 gene-annotated · 17,063 ClinVar · 9,766 VEP
   → prioritization.db     18,016,257 prioritised
   → ml_experiment_results.json   5,944 labelled · 457 positive
   → dashboard
```

Every arrow was reconciled numerically (checks 40–48). The published summary JSON files
agree with the databases they describe.

---

## 2. Issues found in Phase 6 and fixed

| # | Issue | Severity | Status |
|---|---|---|---|
| 1 | `page=0` and `page_size=0` were silently coerced to defaults instead of rejected — `arg_int(...) or 1` turns an explicit 0 into the default, so the range check never fired | Medium — input validation bypass on 3 endpoints | **Fixed** — absent and zero are now distinguished; returns HTTP 400 |
| 2 | Gene search took 4.75 s — filtering on the joined gene table made SQLite scan all 17 M annotation rows | Medium — user-visible latency | **Fixed** — the symbol is resolved to its index first, so the partial index does the work. **4.75 s → 0.027 s (175× faster)**, verified to return the same 416 BRCA2 variants |
| 3 | 24 px horizontal overflow on a 375 px viewport — `.grid-2` used `minmax(380px, 1fr)`, wider than the screen | Low — mobile usability | **Fixed** — `minmax(min(380px,100%),1fr)` on all three grid rules; zero overflow across all pages |

---

## 3. Incomplete or not implemented

Stated plainly rather than presented as finished.

| Item | Status | Why |
|---|---|---|
| **Phenotype prediction** | **Not possible** | The IndiGenomes catalogue has no FORMAT column, no sample columns, no participant IDs, no genotypes and no phenotypes. Ruled out on measured evidence in Phase 5, not abandoned |
| **Unsupervised gene-profile clustering** | **Proposed, not implemented** | Offered as a secondary Phase 5 analysis; never approved, so never built |
| **XGBoost** | **Not used** | Not installed. `GradientBoostingClassifier` substitutes; both are gradient-boosted tree ensembles and the difference is far smaller than the gap between any model and the baseline. Recorded in `ml_experiment_results.json` |
| **SHAP explainability** | **Not used** | Not installed. Permutation importance used instead, which answers the same question for this model |
| **Automated UI tests** | **Not implemented** | Browser checks were performed manually. The API beneath the UI has 27 automated endpoint checks |
| **Deployment / hosting** | **Not implemented** | The application is a single-user local research tool. Flask's development server is used and is not suitable for public hosting |
| **Academic report, slides, viva questions, demo script** | **Not yet produced** | Specified in an earlier draft of Phase 6, then removed from the detailed requirements. Not started |

---

## 4. Known operational constraints

- **Storage.** `dataset/` and `models/` total about **2.9 GB**, inside a OneDrive-synced
  folder. During sync, reads can briefly see a partially materialised database. Before a
  demonstration, right-click the project folder in File Explorer and choose
  **"Always keep on this device"**.
- **Phase coupling.** Changing the annotation layer invalidates Phase 4. The VEP
  extension grew the `vep` table from 4,970 to 9,766 rows, so
  `run_prioritization.py` was re-run. Verification check 46 detects this mismatch.
- **Two Python invocation styles.** Phases 1–4 are standard-library only and run with
  `python -I` (isolated). The ML scripts need scikit-learn from per-user site-packages
  and must run with plain `python`. Using `-I` for them gives `ModuleNotFoundError`.
- **Internet.** Needed only for `fetch_sources.py`, `annotate_vep.py` and
  `extend_vep_labelled.py`. Everything else, including the whole website, runs offline —
  Chart.js is bundled locally.

---

## 5. Scientific limitations

These are properties of the data, not defects in the software.

**The source dataset**
- It is a **cohort-level catalogue of unique variant sites**, not individual genotypes.
  No row describes a person.
- No allele frequencies: the only INFO field is `VRT`.
- 890,259 records sit on alt, random, unplaced and HLA contigs with no Ensembl
  counterpart, so they carry no gene annotation.

**Annotation**
- Gene assignment is positional overlap. It says where a variant sits, not what it does.
- **Absence from ClinVar is not evidence of benignity.** Only 0.09% of the catalogue has
  a ClinVar record.
- ClinVar entries are submitted assertions with a review level, not proof.
- SIFT and PolyPhen-2 are computational predictions, and apply only to missense
  substitutions (~90% missing).

**Prioritisation**
- Research prioritisation, not pathogenicity. 94.12% of variants land in "Insufficient
  evidence" — the honest outcome, since most variants have no assessment.

**Machine learning**
- The result is **negative and reported as such**. The best model beats a one-rule
  baseline by **+0.0151 PR-AUC**, which is not meaningful.
- Four model families reproduced the one rule's recall (0.8209) and F1 (0.9016) exactly.
- The labels largely re-encode consequence class through ClinVar submission practice.
  Models learn how variants get submitted, not what makes them pathogenic.
- Variants of uncertain significance (10,229) and conflicting assertions (640) were
  excluded, so nothing here applies to them.
- **No clinical validity. No disease prediction. No diagnostic use.**

---

## 6. Documentation status

| Document | Status |
|---|---|
| `README.md` | Complete — all five phases, commands, troubleshooting, 36 data-integrity rules |
| `docs/TEST_REPORT.md` | Generated from actual runs by `src/make_test_report.py` |
| `docs/IMPLEMENTATION_STATUS.md` | This file |
| `requirements.txt` | Dependency list with versions |
| In-code documentation | Every module carries a docstring explaining purpose, method and limitations |
| Academic report / slides / viva / demo script | **Not produced** |

---

## 7. Verdict

The system is **complete, internally consistent and reproducible** for the scope that
was actually built. Every module runs, every number on the website traces to a processed
file, the original dataset is byte-for-byte unchanged, and the negative machine-learning
finding is reported rather than concealed.

The honest gaps are listed in section 3. The largest — phenotype prediction — is a
property of the available data, and closing it would require matched individual-level
genotype and phenotype data such as the GenomeIndia cohort (9,330 matched participants,
controlled access), not more code.
