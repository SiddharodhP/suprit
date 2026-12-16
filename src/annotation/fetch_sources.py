"""
GenomePredict India - Phase 3, step 1: download external annotation sources.

Downloads the reference resources used to annotate the IndiGenomes variants and
records exactly which version of each was obtained, so the annotation run is
reproducible and its provenance is auditable.

The downloaded files are external annotation databases, NOT Indian cohort data.
They are kept in dataset/annotation_sources/ specifically so that this
distinction stays visible in the folder layout.

Sources
-------
Ensembl GTF   gene, transcript, exon and CDS coordinates for GRCh38
              https://ftp.ensembl.org/pub/release-<N>/gtf/homo_sapiens/
ClinVar VCF   clinical significance assertions mapped to GRCh38
              https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/

Usage:
    python -I src/annotation/fetch_sources.py
    python -I src/annotation/fetch_sources.py --force     (re-download)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCES_DIR = os.path.join(PROJECT_ROOT, "dataset", "annotation_sources")
PROVENANCE_PATH = os.path.join(SOURCES_DIR, "sources_provenance.json")

ENSEMBL_REST = "https://rest.ensembl.org"
CLINVAR_URL = "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar.vcf.gz"
CLINVAR_README = "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar.vcf.gz.md5"

USER_AGENT = "GenomePredictIndia-AcademicProject/1.0"


def http_get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def ensembl_release() -> int:
    """Ask the Ensembl REST API which release is current."""
    data = json.loads(http_get(f"{ENSEMBL_REST}/info/data?content-type=application/json"))
    releases = data.get("releases") or []
    if not releases:
        raise SystemExit("ERROR: could not determine the current Ensembl release.")
    return int(releases[0])


def remote_size(url: str) -> tuple[int, str | None]:
    """Ask the server how large the file is, without downloading it."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return int(resp.headers.get("Content-Length") or 0), resp.headers.get("Last-Modified")


def download(url: str, dest: str, force: bool = False, attempts: int = 8) -> dict:
    """
    Download url to dest.

    Large files over long-haul links drop often enough that a plain single-shot
    download is unreliable, so this resumes from a partial .part file using HTTP
    Range requests and retries on timeouts rather than starting again.
    """
    name = os.path.basename(dest)
    tmp = dest + ".part"

    if os.path.exists(dest) and not force:
        size = os.path.getsize(dest)
        print(f"      {name}: already present ({size / 1e6:,.1f} MB), skipping")
        return {
            "url": url,
            "path": os.path.relpath(dest, PROJECT_ROOT).replace("\\", "/"),
            "size_bytes": size,
            "downloaded": False,
        }

    if force and os.path.exists(tmp):
        os.remove(tmp)

    total, last_modified = remote_size(url)
    start = time.time()

    for attempt in range(1, attempts + 1):
        have = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        if total and have >= total:
            break

        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
            print(f"      {name}: resuming at {have / 1e6:,.0f} MB "
                  f"(attempt {attempt}/{attempts})")

        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=180) as resp:
                # If the server ignored Range it restarts the file, so rewrite.
                mode = "ab" if (have and resp.status == 206) else "wb"
                if mode == "wb":
                    have = 0
                got = have
                with open(tmp, mode) as fh:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        fh.write(chunk)
                        got += len(chunk)
                        if total and got % (20 << 20) < (1 << 20):
                            print(f"      {name}: {got / 1e6:,.0f} / "
                                  f"{total / 1e6:,.0f} MB ({got / total * 100:.0f}%)")
            if not total or os.path.getsize(tmp) >= total:
                break
        except Exception as exc:                      # noqa: BLE001 - report and retry
            print(f"      {name}: {type(exc).__name__} - {exc}; retrying")
            time.sleep(min(5 * attempt, 20))
    else:
        raise SystemExit(f"ERROR: could not download {name} after {attempts} attempts.")

    got = os.path.getsize(tmp)
    if total and got != total:
        raise SystemExit(
            f"ERROR: {name} is {got:,} bytes but the server reports {total:,}. "
            f"Delete {tmp} and run again."
        )

    os.replace(tmp, dest)
    size = os.path.getsize(dest)
    print(f"      {name}: done, {size / 1e6:,.1f} MB in {time.time() - start:,.0f}s")

    return {
        "url": url,
        "path": os.path.relpath(dest, PROJECT_ROOT).replace("\\", "/"),
        "size_bytes": size,
        "server_last_modified": last_modified,
        "downloaded": True,
    }


def md5_head(path: str, nbytes: int = 1 << 20) -> str:
    """MD5 of the first megabyte - a cheap fingerprint for change detection."""
    h = hashlib.md5()
    with open(path, "rb") as fh:
        h.update(fh.read(nbytes))
    return h.hexdigest()


def clinvar_version(path: str) -> dict:
    """Read the ClinVar VCF header for its stated version and reference."""
    import gzip
    info: dict[str, str] = {}
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.startswith("#"):
                break
            if line.startswith("##fileDate="):
                info["file_date"] = line.strip().split("=", 1)[1]
            elif line.startswith("##source="):
                info["source"] = line.strip().split("=", 1)[1]
            elif line.startswith("##reference="):
                info["reference"] = line.strip().split("=", 1)[1]
            elif line.startswith("##ID="):
                info.setdefault("id_line", line.strip())
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description="Download external annotation sources.")
    ap.add_argument("--force", action="store_true", help="re-download even if present")
    args = ap.parse_args()

    os.makedirs(SOURCES_DIR, exist_ok=True)

    print("[1/3] Resolving current Ensembl release ...")
    release = ensembl_release()
    print(f"      Ensembl release {release}")

    gtf_url = (f"https://ftp.ensembl.org/pub/release-{release}/gtf/homo_sapiens/"
               f"Homo_sapiens.GRCh38.{release}.chr.gtf.gz")
    gtf_path = os.path.join(SOURCES_DIR, f"Homo_sapiens.GRCh38.{release}.chr.gtf.gz")

    print("[2/3] Downloading Ensembl GTF (gene / transcript / exon / CDS coordinates) ...")
    gtf_meta = download(gtf_url, gtf_path, args.force)

    print("[3/3] Downloading ClinVar GRCh38 VCF (clinical significance assertions) ...")
    clinvar_path = os.path.join(SOURCES_DIR, "clinvar_GRCh38.vcf.gz")
    cv_meta = download(CLINVAR_URL, clinvar_path, args.force)

    print()
    print("      Reading ClinVar header for version information ...")
    cv_header = clinvar_version(clinvar_path)
    for k, v in cv_header.items():
        print(f"        {k}: {v}")

    provenance = {
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": (
            "These are EXTERNAL annotation databases, not Indian cohort data. "
            "They are used only to look up information about variant positions "
            "and alleles; no records from them are merged into the IndiGenomes "
            "variant table itself."
        ),
        "target_assembly": "GRCh38",
        "sources": {
            "ensembl_gtf": {
                "name": "Ensembl Homo sapiens GTF",
                "release": release,
                "assembly": "GRCh38",
                "provides": ["gene_id", "gene_name", "gene_biotype",
                             "transcript coordinates", "exon coordinates", "CDS coordinates"],
                "chromosome_naming": "1..22, X, Y, MT (no 'chr' prefix)",
                "file_md5_first_1mb": md5_head(gtf_path),
                **gtf_meta,
            },
            "clinvar": {
                "name": "NCBI ClinVar VCF (GRCh38)",
                "assembly": "GRCh38",
                "provides": ["CLNSIG", "CLNREVSTAT", "CLNDN", "CLNVC", "MC",
                             "GENEINFO", "ALLELEID", "variation id"],
                "chromosome_naming": "1..22, X, Y, MT (no 'chr' prefix)",
                "header": cv_header,
                "file_md5_first_1mb": md5_head(clinvar_path),
                **cv_meta,
            },
        },
    }

    with open(PROVENANCE_PATH, "w", encoding="utf-8") as fh:
        json.dump(provenance, fh, indent=2)

    print()
    print(f"      Provenance written to {os.path.relpath(PROVENANCE_PATH, PROJECT_ROOT)}")
    print("      Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
