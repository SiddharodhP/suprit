"""
GenomePredict India - Phase 3 annotation pipeline, one command.

    python run_annotation.py

Runs the annotation stages in order:

    1. fetch_sources    download the Ensembl GTF and ClinVar VCF, record versions
    2. annotate_genes   assign gene and genomic region to every primary-assembly variant
    3. annotate_clinvar match the catalogue against ClinVar clinical assertions
    4. annotate_vep     run Ensembl VEP over a documented subset

Each stage is also runnable on its own; see README.md. Stages 1 and 4 need an
internet connection, stages 2 and 3 work entirely offline once stage 1 has run.

Options:
    --skip-fetch     reuse already-downloaded sources
    --skip-vep       stop after ClinVar (no internet needed beyond stage 1)
    --only <stage>   run just one of: fetch, genes, clinvar, vep
"""

import argparse
import os
import subprocess
import sys
import time

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
ANNOT_DIR = os.path.join(PROJECT_ROOT, "src", "annotation")
VARIANTS_DB = os.path.join(PROJECT_ROOT, "dataset", "processed", "variants.db")

STAGES = [
    ("fetch", "fetch_sources.py", "Download annotation sources", True),
    ("genes", "annotate_genes.py", "Gene and genomic region assignment", False),
    ("clinvar", "annotate_clinvar.py", "ClinVar clinical assertions", False),
    ("vep", "annotate_vep.py", "Ensembl VEP consequences (subset)", True),
]


def run_stage(script: str, title: str) -> bool:
    path = os.path.join(ANNOT_DIR, script)
    print()
    print("=" * 70)
    print(f"  {title}")
    print(f"  {script}")
    print("=" * 70)
    start = time.time()
    # -I keeps these stages on the standard library only, so they cannot be
    # affected by anything unexpected on the Python path.
    result = subprocess.run([sys.executable, "-I", "-u", path], cwd=PROJECT_ROOT)
    elapsed = time.time() - start
    if result.returncode != 0:
        print(f"\n  STAGE FAILED ({script}) after {elapsed:,.0f}s")
        return False
    print(f"\n  Stage complete in {elapsed:,.0f}s")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the Phase 3 annotation pipeline.")
    ap.add_argument("--skip-fetch", action="store_true", help="reuse downloaded sources")
    ap.add_argument("--skip-vep", action="store_true", help="stop after ClinVar")
    ap.add_argument("--only", choices=[s[0] for s in STAGES], help="run one stage only")
    args = ap.parse_args()

    if not os.path.exists(VARIANTS_DB):
        print("ERROR: dataset/processed/variants.db not found.")
        print("Run the Phase 1 pipeline first:")
        print("   python -I src/data_processing/process_vcf.py")
        return 1

    if args.only:
        stage = next(s for s in STAGES if s[0] == args.only)
        return 0 if run_stage(stage[1], stage[2]) else 1

    overall = time.time()
    for key, script, title, _needs_net in STAGES:
        if key == "fetch" and args.skip_fetch:
            print(f"\n  Skipping: {title}")
            continue
        if key == "vep" and args.skip_vep:
            print(f"\n  Skipping: {title}")
            continue
        if not run_stage(script, title):
            print("\nPipeline stopped. Fix the error above and run again;")
            print("completed stages do not need to be repeated "
                  "(use --only <stage> to resume).")
            return 1

    print()
    print("=" * 70)
    print(f"  Annotation pipeline finished in {time.time() - overall:,.0f}s")
    print("  Start the website with:  python run.py")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
