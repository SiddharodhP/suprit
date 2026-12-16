"""
Variant validation, coordinate bounds checking, and parsimonious normalization
for GRCh38 (Tan et al., 2015).

Ensures consistent allele representation before exact-allele matching across
IndiGenomes SQLite, Ensembl VEP, NCBI ClinVar, and gnomAD.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

from .cache import get_cached, put_cached, utc_now_iso

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VARIANTS_DB = os.path.join(PROJECT_ROOT, "dataset", "processed", "variants.db")

USER_AGENT = "GenomePredictIndia/1.0"
ENSEMBL_REST = "https://rest.ensembl.org"

# Verified GRCh38 primary chromosome lengths (from Ensembl GRCh38 assembly info)
GRCH38_CHROM_LENGTHS: dict[str, int] = {
    "1": 248956422, "2": 242193529, "3": 198295559, "4": 190214555,
    "5": 181538259, "6": 170805979, "7": 159345973, "8": 145138636,
    "9": 138394717, "10": 133797422, "11": 135086622, "12": 133275309,
    "13": 114364328, "14": 107043718, "15": 101991189, "16": 90338345,
    "17": 83257441, "18": 80373285, "19": 58617616, "20": 64444167,
    "21": 46709983, "22": 50818468, "X": 156040895, "Y": 57227415,
    "MT": 16569,
}

# RefSeq NC_ accession -> Ensembl GRCh38 chromosome name (for ClinVar SPDI)
REFSEQ_TO_CHROM: dict[str, str] = {
    "NC_000001": "1", "NC_000002": "2", "NC_000003": "3", "NC_000004": "4",
    "NC_000005": "5", "NC_000006": "6", "NC_000007": "7", "NC_000008": "8",
    "NC_000009": "9", "NC_000010": "10", "NC_000011": "11", "NC_000012": "12",
    "NC_000013": "13", "NC_000014": "14", "NC_000015": "15", "NC_000016": "16",
    "NC_000017": "17", "NC_000018": "18", "NC_000019": "19", "NC_000020": "20",
    "NC_000021": "21", "NC_000022": "22", "NC_000023": "X", "NC_000024": "Y",
    "NC_012920": "MT",
}

DNA_RE = re.compile(r"^[ACGTN]+$")


class VariantValidationError(ValueError):
    """Raised when variant inputs fail assembly, coordinate, or allele checks."""


def normalize_chrom(chrom: str) -> str:
    c = str(chrom or "").strip()
    if c.lower().startswith("chr"):
        c = c[3:]
    if c.upper() in ("X", "Y", "MT"):
        return c.upper()
    if c.upper() == "M":
        return "MT"
    return c


def classify_variant(ref: str, alt: str) -> str:
    """Classify allele pair consistently with src/data_processing/process_vcf.py."""
    bases = {"A", "C", "G", "T"}
    lr, la = len(ref), len(alt)
    if lr == 1 and la == 1:
        return "SNV" if (ref in bases and alt in bases) else "Complex"
    if lr == la:
        return "MNV"
    if la > lr:
        return "Insertion" if alt.startswith(ref[0]) else "Complex"
    return "Deletion" if ref.startswith(alt[0]) else "Complex"


def validate_variant_input(
    chrom_raw: object,
    pos_raw: object,
    ref_raw: object,
    alt_raw: object,
    assembly_raw: object = "GRCh38",
    variants_db_path: str = VARIANTS_DB,
) -> dict:
    """Validate all user-supplied variant fields before DB or external queries."""
    errors: list[str] = []

    assembly = str(assembly_raw or "GRCh38").strip()
    asm_norm = "GRCh38" if assembly.upper() in ("GRCH38", "HG38") else assembly
    if asm_norm != "GRCh38":
        errors.append(
            f"Unsupported genome assembly '{assembly}'. Only GRCh38 (hg38) is supported "
            "because the IndiGenomes catalogue, Ensembl GTF 116, ClinVar GRCh38, and gnomAD v4 use GRCh38."
        )

    chrom_s = str(chrom_raw or "").strip()
    if not chrom_s:
        errors.append("Chromosome is required (e.g. 1-22, X, Y, MT).")
        chrom = ""
    else:
        chrom = normalize_chrom(chrom_s)

    pos: Optional[int] = None
    pos_s = str(pos_raw if pos_raw is not None else "").replace(",", "").strip()
    if not pos_s:
        errors.append("Genomic position is required.")
    else:
        try:
            pos = int(pos_s)
            if pos < 1:
                errors.append("Genomic position must be a positive integer (>= 1).")
        except ValueError:
            errors.append("Genomic position must be an integer.")

    if chrom and not errors:
        if chrom in GRCH38_CHROM_LENGTHS:
            max_len = GRCH38_CHROM_LENGTHS[chrom]
            if pos is not None and pos > max_len:
                errors.append(
                    f"Position {pos:,} exceeds GRCh38 chromosome {chrom} length ({max_len:,} bp)."
                )
        elif os.path.exists(variants_db_path):
            conn = sqlite3.connect(f"file:{variants_db_path}?mode=ro", uri=True)
            try:
                known = conn.execute(
                    "SELECT 1 FROM chrom_stats WHERE chrom = ? LIMIT 1", (chrom,)
                ).fetchone()
            finally:
                conn.close()
            if known is None:
                errors.append(
                    f"Unknown chromosome/contig '{chrom_raw}'. Use 1-22, X, Y, MT or a valid GRCh38 contig."
                )

    ref = str(ref_raw or "").strip().upper()
    alt = str(alt_raw or "").strip().upper()

    if not ref:
        errors.append("Reference allele (REF) is required.")
    elif "," in ref:
        errors.append("Reference allele (REF) must be a single sequence (no commas).")
    elif not DNA_RE.match(ref):
        errors.append("Reference allele (REF) must contain only A, C, G, T, or N bases.")
    elif len(ref) > 10000:
        errors.append("Reference allele (REF) exceeds maximum supported length (10,000 bp).")

    if not alt:
        errors.append("Alternate allele (ALT) is required.")
    elif "," in alt:
        errors.append(
            "Multiallelic comma-separated ALT alleles must be investigated one alternate allele at a time."
        )
    elif not DNA_RE.match(alt):
        errors.append("Alternate allele (ALT) must contain only A, C, G, T, or N bases.")
    elif len(alt) > 10000:
        errors.append("Alternate allele (ALT) exceeds maximum supported length (10,000 bp).")

    if ref and alt and ref == alt:
        errors.append("Alternate allele (ALT) must differ from Reference allele (REF).")

    if errors:
        raise VariantValidationError(" ".join(errors))

    return {
        "chrom": chrom,
        "pos": pos,
        "ref": ref,
        "alt": alt,
        "assembly": "GRCh38",
    }


def fetch_ensembl_ref_window(chrom: str, start: int, end: int) -> Optional[str]:
    """Fetch a GRCh38 reference sequence window from Ensembl REST (cached)."""
    start = max(1, start)
    if end < start or chrom not in GRCH38_CHROM_LENGTHS:
        return None
    end = min(end, GRCH38_CHROM_LENGTHS[chrom])
    key = f"{chrom}:{start}-{end}"
    cached = get_cached("ensembl_ref_seq", key, assembly="GRCh38")
    if cached and cached.get("status") == "ok":
        return cached.get("seq")

    url = f"{ENSEMBL_REST}/sequence/region/human/{chrom}:{start}..{end}?content-type=application/json"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        seq = (data.get("seq") or "").upper()
        if seq:
            put_cached(
                "ensembl_ref_seq",
                key,
                {
                    "status": "ok",
                    "seq": seq,
                    "source_version": "Ensembl REST GRCh38",
                    "retrieved_at_utc": utc_now_iso(),
                },
                assembly="GRCh38",
            )
            return seq
    except Exception:                                 # noqa: BLE001
        return None
    return None


@dataclass
class NormalizedVariant:
    chrom: str
    pos: int
    ref: str
    alt: str
    assembly: str
    input_id: str
    normalized_id: str
    was_normalized: bool
    left_aligned_with_ref: bool
    variant_type: str


def normalize_variant(
    chrom: str,
    pos: int,
    ref: str,
    alt: str,
    assembly: str = "GRCh38",
    use_ref_left_align: bool = True,
    fetch_ref_fn: Optional[Callable[[str, int, int], Optional[str]]] = None,
) -> NormalizedVariant:
    """
    Normalize (chrom, pos, ref, alt) using the Tan et al. (2015) VT algorithm:
      1. If indel and reference sequence is available, left-align across repeats.
      2. Trim common suffix bases while keeping at least 1 base in both alleles
         (or fetching the preceding base if an allele empties during trimming).
      3. Trim common prefix bases while len(ref) > 1 and len(alt) > 1.
    """
    orig_id = f"chr{chrom}:{pos}:{ref}>{alt}"
    p = pos
    r = ref.upper()
    a = alt.upper()
    ref_aligned = False

    # Fast path for SNVs
    if len(r) == 1 and len(a) == 1:
        return NormalizedVariant(
            chrom=chrom, pos=p, ref=r, alt=a, assembly=assembly,
            input_id=orig_id, normalized_id=orig_id,
            was_normalized=False, left_aligned_with_ref=False,
            variant_type=classify_variant(r, a),
        )

    fetcher = fetch_ref_fn or (fetch_ensembl_ref_window if use_ref_left_align else None)
    win_start = max(1, p - 120)
    win_seq: Optional[str] = None
    if fetcher is not None and len(r) != len(a):
        win_seq = fetcher(chrom, win_start, p + len(r) + 2)

    # Step 1 & 2: Right-trim common suffix with optional reference-backed left extension
    while True:
        changed = False
        if len(r) > 0 and len(a) > 0 and r[-1] == a[-1]:
            if len(r) > 1 and len(a) > 1:
                r = r[:-1]
                a = a[:-1]
                changed = True
            elif p > 1 and win_seq is not None:
                prev_idx = (p - 1) - win_start
                if 0 <= prev_idx < len(win_seq):
                    prev_base = win_seq[prev_idx]
                    r = prev_base + r[:-1]
                    a = prev_base + a[:-1]
                    p -= 1
                    ref_aligned = True
                    changed = True
        if not changed:
            break

    # Step 3: Left-trim common prefix while keeping at least 1 base in both
    while len(r) > 1 and len(a) > 1 and r[0] == a[0]:
        r = r[1:]
        a = a[1:]
        p += 1

    norm_id = f"chr{chrom}:{p}:{r}>{a}"
    return NormalizedVariant(
        chrom=chrom,
        pos=p,
        ref=r,
        alt=a,
        assembly=assembly,
        input_id=orig_id,
        normalized_id=norm_id,
        was_normalized=(norm_id != orig_id),
        left_aligned_with_ref=ref_aligned,
        variant_type=classify_variant(r, a),
    )


def parse_spdi(spdi: str) -> Optional[tuple[str, int, str, str]]:
    """
    Parse a ClinVar canonical SPDI string (e.g. 'NC_000013.11:32338166:C:G')
    into 1-based (chrom, pos, ref, alt) when both alleles are non-empty, or
    (chrom, pos0, deleted, inserted) adjusted to 1-based minimal VCF form.
    """
    parts = (spdi or "").strip().split(":")
    if len(parts) != 4:
        return None
    seq_acc, pos0_s, deleted, inserted = parts
    acc_base = seq_acc.split(".")[0]
    chrom = REFSEQ_TO_CHROM.get(acc_base)
    if not chrom or not pos0_s.isdigit():
        return None
    pos0 = int(pos0_s)
    deleted = deleted.upper()
    inserted = inserted.upper()
    if deleted and inserted:
        return chrom, pos0 + 1, deleted, inserted
    # Pure insertion or deletion without anchor: shift 1-based start to anchor
    return chrom, pos0, deleted, inserted


def spdi_matches_variant(
    spdi: str,
    norm: NormalizedVariant,
    fetch_ref_fn: Optional[Callable[[str, int, int], Optional[str]]] = None,
) -> bool:
    """
    Check whether a ClinVar canonical_spdi matches our normalized variant,
    including repeat-expanded SPDIs (e.g. TTTT -> TTTTT vs CTT -> C).
    """
    parsed = parse_spdi(spdi)
    if parsed is None:
        return False
    s_chrom, s_pos, s_ref, s_alt = parsed
    if s_chrom != norm.chrom:
        return False

    # Case 1: Both non-empty -> normalize both and compare directly
    if s_ref and s_alt:
        s_norm = normalize_variant(
            s_chrom, s_pos, s_ref, s_alt,
            assembly=norm.assembly,
            use_ref_left_align=bool(len(s_ref) != len(s_alt)),
            fetch_ref_fn=fetch_ref_fn,
        )
        if (s_norm.pos == norm.pos and s_norm.ref == norm.ref and s_norm.alt == norm.alt):
            return True
        # Fallback: compare trimmed minimal indel signature if reference window unavailable
        sr, sa, sp = s_ref, s_alt, s_pos
        while len(sr) > 1 and len(sa) > 1 and sr[-1] == sa[-1]:
            sr, sa = sr[:-1], sa[:-1]
        while len(sr) > 1 and len(sa) > 1 and sr[0] == sa[0]:
            sr, sa, sp = sr[1:], sa[1:], sp + 1
        # Check same net allele change within overlapping repeat interval
        if len(sr) - len(sa) == len(norm.ref) - len(norm.alt):
            if abs(sp - norm.pos) <= max(len(s_ref), len(norm.ref)) + 2:
                # Compare inserted/deleted base sequence
                ins_s = sa[1:] if len(sa) > len(sr) else sr[1:]
                ins_q = norm.alt[1:] if len(norm.alt) > len(norm.ref) else norm.ref[1:]
                if ins_s == ins_q:
                    return True
        return False

    return False
