"""
GenomePredict India - real-time external genomic database integrations.

Provides reusable, fault-isolated service modules with SQLite response caching:
  - normalize     GRCh38 validation & parsimonious left-aligned normalization
  - cache         dedicated SQLite cache (dataset/processed/external_cache.db)
  - ensembl_vep   Ensembl VEP & Overlap REST integration
  - clinvar_api   NCBI ClinVar E-utilities integration
  - gnomad_api    gnomAD v4 GraphQL API integration
  - pubmed_api    NCBI PubMed E-utilities literature integration
  - orchestrator  parallel execution with timeouts & fault isolation
"""
