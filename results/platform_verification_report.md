# GenomePredict India — Automated Verification Report

- **Generated (UTC):** 2026-12-07T09:24:23+00:00
- **Summary:** 16/16 passed (0 failed)

| # | Category | Test Name | Expected Result | Actual Result | Status | Error Details |
|---:|---|---|---|---|---|---|
| 1 | Startup & Health | Server startup and health readiness | HTTP 200 with ready=True | GET / HTTP 200; /api/health ready=True (889,151,488 B) | **PASS** | — |
| 2 | Input Validation | Reject invalid REF/ALT, multiallelic, out-of-bounds & GRCh37 | All 7 invalid payloads return HTTP 400 | Non-DNA REF->400; Numeric ALT->400; Identical REF==ALT->400; Multiallelic ALT comma->400; Unsupported GRCh37->400; Out-of-bounds pos->400; Unknown contig->400 | **PASS** | — |
| 3 | Catalogue & ClinVar | Catalogued variant with ClinVar evidence (BRCA2 chr13:32338167 C>G) | IndiGenomes match=True, Gene=BRCA2, ClinVar assertion returned | Matched IndiGenomes (VID=12671412), Gene=BRCA2, ClinVar=Pathogenic | **PASS** | — |
| 4 | Variant Normalization | Indel left-alignment/trimming (chr17:43093856 CTTT>CT) | Normalized to chr17:43093856:CTT>C & matched in IndiGenomes | Normalized chr17:43093856:CTTT>CT -> chr17:43093856:CTT>C; matched=True; functional_evidence=unsupported | **PASS** | — |
| 5 | Uncatalogued & Live APIs | Valid variant absent from catalogue (BRAF chr7:140753336 A>T) | IndiGenomes matched=False; all 4 external APIs return verified data | IndiGenomes matched=False; 4 live APIs status=ok; ClinVar=Pathogenic; freqs=10; pubmed=8 | **PASS** | — |
| 6 | Missing Evidence & Recommendations | Variant without ClinVar match & unavailable annotations | Explicit unavailable/not_searched states; recommendations reflect actual gaps | chr1:10190 ClinVar=unavailable (not benign); chr1:555555 offline: 8 not_searched, 6 data-driven recommendations | **PASS** | — |
| 7 | External APIs | Live endpoint reachability check (/api/external/status?probe=1) | All 4 official APIs reachable with HTTP 200 | ensembl_vep:200(1481.9ms), ncbi_clinvar:200(922.3ms), gnomad_v4:200(846.2ms), ncbi_pubmed:200(1629.0ms) | **PASS** | — |
| 8 | Fault Isolation | External API timeout does not crash application | HTTP 200 returned; failed API flagged unavailable while others succeed | gnomAD timeout isolated cleanly; VEP, ClinVar, PubMed & IndiGenomes SQLite succeeded | **PASS** | — |
| 9 | Evidence Analysis | Evidence summary & annotation metrics match SQLite DBs | Exact totals reconciled cleanly | 17,125,998 gene-annotated; 17,063 ClinVar matches; 18,016,257 priority-evaluated | **PASS** | — |
| 10 | Literature Search | PubMed search with gene, variant, year & relevance filters | Returns real abstracts, scopes, and non-causality disclaimer | BRAF V600E: 7 direct variant papers w/ abstracts; BRCA2: 5 gene-associated papers | **PASS** | — |
| 11 | PDF Generation | ReportLab PDF embeds actual investigation findings | Valid PDF containing actual variant, VEP, ClinVar, gnomAD, PubMed & disclaimer | Generated 23,441 B PDF containing real BRAF results, disclaimer & timestamps | **PASS** | — |
| 12 | Performance | Indexed SQLite endpoint latency (< 500 ms each) | All 5 core SQLite queries return HTTP 200 under 500 ms | GET /api/variants=21.9ms; GET /api/annotation/variants=12.0ms; GET /api/priority/variants=50.1ms; GET /api/variant exact lookup=17.0ms; POST /api/investigate/query offline=17.1ms | **PASS** | — |
| 13 | UI & Navigation (Chromium) | End-to-end Playwright test across all 6 navigation sections | All 6 sections render, interactive forms & PDF download succeed with 0 JS errors | All 6 nav routes, Dashboard search, BRCA2 PDF download, PubMed tab, Reports citation, History refresh, 0 JS errors | **PASS** | — |
| 14 | Regression Suite | verify_system backend API and error handling (34 checks) | 34/34 checks pass | 34/34 legacy API & error checks passed | **PASS** | — |
| 15 | Regression Suite | test_prioritization + test_ml full offline & API suites | All unit & API tests pass | 93/93 offline + API unit tests passed | **PASS** | — |
| 16 | Database Integrity | Core IndiGenomes SQLite DBs remain unmodified | Zero writes or schema changes to core DBs | variants.db, annotations.db, and prioritization.db byte-size, mtime, and schemas strictly unchanged | **PASS** | — |
