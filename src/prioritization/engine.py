"""
GenomePredict India - Phase 4: the variant prioritisation engine.

A reusable, dependency-free module that turns the annotation evidence available
for one variant into a **research priority category**, an explanation of how it
got there, and a record of what evidence was missing.

READ THIS FIRST
---------------
"Priority" here means **how much a variant merits further research attention**,
given the evidence we hold. It is NOT pathogenicity, NOT disease risk, and NOT a
clinical classification of any kind.

A variant can be High research priority precisely because the evidence is
unresolved (for example ClinVar submitters disagree). A variant can be Low
research priority because it is already well characterised as benign. Neither
statement says anything about any person: the source dataset contains no
genotypes.

How the engine works
--------------------
Rules are evaluated in a fixed order and the **first matching rule assigns the
category**. Every rule carries its own rationale and its own limitation, both of
which are shown in the interface, so a result can always be traced back to the
rule that produced it and to the evidence that rule examined.

Separately from the category, each variant gets an **evidence tier** recording
*how much* evidence existed. The two are deliberately independent: a confident
"Low priority" and a "we cannot tell" are different outcomes and are never
collapsed into one.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config", "prioritization.json")

# --------------------------------------------------------------------------
# Categories and tiers
# --------------------------------------------------------------------------

CATEGORY_INSUFFICIENT = 0
CATEGORY_LOW = 1
CATEGORY_MODERATE = 2
CATEGORY_HIGH = 3

CATEGORY_LABELS = {
    CATEGORY_HIGH: "High research priority",
    CATEGORY_MODERATE: "Moderate research priority",
    CATEGORY_LOW: "Low research priority",
    CATEGORY_INSUFFICIENT: "Insufficient evidence",
}

CATEGORY_MEANINGS = {
    "High research priority":
        "Specific, reviewed evidence marks this variant out for further study - either "
        "a reviewed ClinVar assertion of pathogenicity, an unresolved conflict between "
        "submitters, or a predicted protein-truncating consequence in a coding gene. "
        "This is a research flag, not a clinical finding.",
    "Moderate research priority":
        "There is real evidence worth following up, but it is weaker, unreviewed or "
        "ambiguous - a missense prediction, an Uncertain-significance assertion, or a "
        "coding-region variant that nothing has assessed yet.",
    "Low research priority":
        "Evidence exists and points away from further study: a reviewed benign "
        "assertion, or a predicted consequence with little expected effect. This is "
        "an evidence-based de-prioritisation, not a safety statement.",
    "Insufficient evidence":
        "We hold only the variant's position. Nothing has assessed it, so no priority "
        "can be assigned. This is the honest default and covers most of the catalogue. "
        "It does NOT mean the variant is unimportant.",
}

TIER_NONE = 0
TIER_POSITIONAL = 1
TIER_VEP_ONLY = 2
TIER_CLINVAR_ONLY = 3
TIER_CLINVAR_AND_VEP = 4

TIER_LABELS = {
    TIER_CLINVAR_AND_VEP: "ClinVar assertion + VEP consequence",
    TIER_CLINVAR_ONLY: "ClinVar assertion only",
    TIER_VEP_ONLY: "VEP consequence only",
    TIER_POSITIONAL: "Positional annotation only (gene / region)",
    TIER_NONE: "No annotation (not on the primary assembly)",
}

# Region codes, matching the Phase 3 annotation database.
REGION_INTERGENIC = 0
REGION_INTRONIC = 1
REGION_EXON_NONCODING = 2
REGION_CDS = 3

REGION_LABELS = {
    REGION_INTERGENIC: "Intergenic",
    REGION_INTRONIC: "Intronic",
    REGION_EXON_NONCODING: "Exonic (UTR or non-coding)",
    REGION_CDS: "Coding exon (CDS)",
}


# --------------------------------------------------------------------------
# Evidence
# --------------------------------------------------------------------------

@dataclass
class Evidence:
    """Everything the engine is allowed to look at for one variant."""
    vid: int = 0
    region: Optional[int] = None          # None when not on the primary assembly
    gene_biotype: Optional[str] = None
    gene_name: Optional[str] = None
    n_genes: int = 0

    # A ClinVar record can exist while carrying no CLNSIG at all (224 do in this
    # dataset). "A record exists" and "the record classifies the variant" are
    # therefore tracked separately: the first drives the evidence tier, the
    # second drives the classification rules.
    clinvar_present: bool = False
    clinvar_class: Optional[str] = None   # pathogenic | conflicting | uncertain | benign | other
    clinvar_raw: Optional[str] = None
    review_stars: Optional[int] = None

    vep_impact: Optional[str] = None      # HIGH | MODERATE | LOW | MODIFIER
    vep_consequence: Optional[str] = None
    sift: Optional[str] = None
    polyphen: Optional[str] = None

    @property
    def has_clinvar(self) -> bool:
        """True when ClinVar holds a record, classified or not."""
        return self.clinvar_present or self.clinvar_class is not None

    @property
    def has_vep(self) -> bool:
        return self.vep_impact is not None

    @property
    def is_protein_coding(self) -> bool:
        return self.gene_biotype == "protein_coding"

    @property
    def tier(self) -> int:
        if self.has_clinvar and self.has_vep:
            return TIER_CLINVAR_AND_VEP
        if self.has_clinvar:
            return TIER_CLINVAR_ONLY
        if self.has_vep:
            return TIER_VEP_ONLY
        if self.region is not None:
            return TIER_POSITIONAL
        return TIER_NONE


def classify_clinvar(clnsig: Optional[str]) -> Optional[str]:
    """
    Reduce a raw ClinVar CLNSIG string to one of five classes.

    Order matters. 'Conflicting_classifications_of_pathogenicity' contains the
    substring 'pathogenic', so conflicting must be tested first or every
    conflicting record would be misread as a pathogenic assertion.
    """
    if not clnsig:
        return None
    s = str(clnsig).lower().replace("_", " ").strip()
    if not s:
        return None
    if "conflict" in s:
        return "conflicting"
    if "pathogenic" in s:
        return "pathogenic"
    if "benign" in s:
        return "benign"
    if "uncertain" in s or "vus" in s:
        return "uncertain"
    return "other"


# --------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------

@dataclass
class Rule:
    id: str
    category: int
    summary: str
    rationale: str
    limitation: str
    test: Callable[[Evidence, dict], bool] = field(repr=False)

    def explain(self, e: Evidence) -> str:
        """A sentence naming the actual evidence that made this rule fire."""
        bits = []
        if e.clinvar_raw:
            stars = "unknown" if e.review_stars is None else f"{e.review_stars}-star"
            bits.append(f"ClinVar reports '{e.clinvar_raw}' ({stars} review)")
        if e.vep_impact:
            csq = (e.vep_consequence or "").replace("_", " ")
            bits.append(f"VEP predicts {csq or 'a consequence'} ({e.vep_impact} impact)")
        if e.sift:
            bits.append(f"SIFT: {e.sift}")
        if e.polyphen:
            bits.append(f"PolyPhen-2: {e.polyphen}")
        if e.region is not None:
            where = REGION_LABELS.get(e.region, "unknown region")
            if e.gene_name:
                bits.append(f"{where} of {e.gene_name}"
                            + (f" ({e.gene_biotype})" if e.gene_biotype else ""))
            else:
                bits.append(where)
        return self.summary + ("; based on: " + "; ".join(bits) if bits else "")


def _stars(e: Evidence) -> int:
    return e.review_stars if e.review_stars is not None else -1


RULES: list[Rule] = [
    # ---------------- High ----------------
    Rule(
        id="H1_clinvar_pathogenic_reviewed",
        category=CATEGORY_HIGH,
        summary="ClinVar reports a pathogenic or likely pathogenic classification that "
                "carries review criteria",
        rationale="A reviewed assertion is the strongest evidence this project holds. "
                  "Variants other researchers have assessed and classified are the "
                  "clearest candidates for follow-up study.",
        limitation="A ClinVar classification is a submitted assertion, not proof, and it "
                   "describes the variant, not any individual. The catalogue contains no "
                   "genotypes, so nothing here says anyone carries it.",
        test=lambda e, c: (e.clinvar_class == "pathogenic"
                           and _stars(e) >= c["thresholds"]["min_review_stars_for_high"]),
    ),
    Rule(
        id="H2_clinvar_conflicting_reviewed",
        category=CATEGORY_HIGH,
        summary="ClinVar submitters disagree about this variant's classification",
        rationale="An unresolved conflict is a strong reason to study a variant further. "
                  "The disagreement itself is the research signal.",
        limitation="A conflict means submitters disagree. It is not evidence that the "
                   "variant is pathogenic, and it must not be read that way.",
        test=lambda e, c: (e.clinvar_class == "conflicting"
                           and _stars(e) >= c["thresholds"]["min_review_stars_for_high"]),
    ),
    Rule(
        id="H3_vep_high_impact",
        category=CATEGORY_HIGH,
        summary="VEP predicts a high-impact consequence (stop gained, frameshift, "
                "splice site or start lost)",
        rationale="Consequences VEP rates HIGH are predicted to disrupt the protein "
                  "product, which makes the variant worth examining.",
        limitation="This is a computational prediction about a transcript model. A "
                   "high-impact consequence does NOT make a variant pathogenic: many fall "
                   "in genes that tolerate loss of function, or in transcripts that are "
                   "not used. VEP works from the transcript it annotated, which can "
                   "differ from the gene this project assigned by positional overlap "
                   "when genes are nested; VEP's call is used because it is the "
                   "transcript-aware one. No clinical meaning is implied.",
        test=lambda e, c: (e.vep_impact == "HIGH"),
    ),

    # ---------------- Moderate ----------------
    Rule(
        id="M1_clinvar_pathogenic_unreviewed",
        category=CATEGORY_MODERATE,
        summary="ClinVar reports a pathogenic classification, but without review criteria",
        rationale="The assertion exists but carries no stated review criteria, so it is "
                  "held at Moderate rather than High until better-supported.",
        limitation="An unreviewed assertion is weak evidence. It is recorded here for "
                   "transparency, not endorsed.",
        test=lambda e, c: (e.clinvar_class == "pathogenic"
                           and _stars(e) < c["thresholds"]["min_review_stars_for_high"]),
    ),
    Rule(
        id="M2_vep_moderate_impact",
        category=CATEGORY_MODERATE,
        summary="VEP predicts a moderate-impact consequence, such as a missense change",
        rationale="A missense change alters the protein sequence and may matter, so it "
                  "merits attention - but far less confidently than a truncating change.",
        limitation="Most missense variants have little or no effect. SIFT and PolyPhen-2 "
                   "scores shown alongside are computational predictions and are not "
                   "sufficient on their own to raise the category. As with high-impact "
                   "consequences, VEP's transcript-aware call is used even where this "
                   "project's positional gene assignment differs.",
        test=lambda e, c: (e.vep_impact == "MODERATE"),
    ),
    Rule(
        id="M3_clinvar_uncertain_significance",
        category=CATEGORY_MODERATE,
        summary="ClinVar records this variant as being of uncertain significance",
        rationale="Someone assessed the variant and could not reach a conclusion. That is "
                  "exactly the kind of open question research can address.",
        limitation="Uncertain significance means unknown. It leans neither towards nor "
                   "away from any clinical interpretation.",
        test=lambda e, c: (e.clinvar_class == "uncertain"
                           and _stars(e) >= c["thresholds"]["min_review_stars_for_moderate"]),
    ),
    Rule(
        id="M4_coding_exon_unassessed",
        category=CATEGORY_MODERATE,
        summary="The variant sits in a coding exon but nothing has assessed it",
        rationale="A change inside protein-coding sequence is more likely to be "
                  "functionally relevant than one outside it, and the absence of any "
                  "assessment is itself a reason to look.",
        limitation="Position inside a coding exon says nothing about the effect. Many "
                   "coding variants are synonymous or harmless. This category reflects "
                   "an evidence gap, not a suspicion.",
        test=lambda e, c: (e.region == REGION_CDS and not e.has_vep and not e.has_clinvar),
    ),

    # ---------------- Low ----------------
    Rule(
        id="L1_clinvar_benign_reviewed",
        category=CATEGORY_LOW,
        summary="ClinVar reports a benign or likely benign classification with review "
                "criteria",
        rationale="The variant has been assessed and found unremarkable, so it is "
                  "de-prioritised for further study.",
        limitation="This is a de-prioritisation for research purposes based on others' "
                   "assertions. It is not a safety claim about the variant.",
        test=lambda e, c: (e.clinvar_class == "benign"
                           and _stars(e) >= c["thresholds"]["min_review_stars_for_low"]),
    ),
    Rule(
        id="L2_vep_low_or_modifier_impact",
        category=CATEGORY_LOW,
        summary="VEP predicts a low or modifier consequence",
        rationale="Synonymous changes and variants outside functional elements are "
                  "predicted to have little effect, so they rank below coding changes.",
        limitation="A MODIFIER rating often means VEP had nothing specific to say, "
                   "particularly for non-coding variants. Regulatory effects are not "
                   "captured here.",
        test=lambda e, c: (e.vep_impact in ("LOW", "MODIFIER")),
    ),
    Rule(
        id="L3_utr_or_noncoding_exon",
        category=CATEGORY_LOW,
        summary="The variant sits in a UTR or in an exon of a non-coding gene",
        rationale="Exonic but non-coding positions can matter for regulation and "
                  "stability, so they rank above intronic and intergenic positions, but "
                  "below coding sequence.",
        limitation="No functional assessment was made. This ordering reflects genomic "
                   "context only.",
        test=lambda e, c: (e.region == REGION_EXON_NONCODING
                           and not e.has_vep and not e.has_clinvar),
    ),

    # ---- ClinVar record present, but it yields no usable classification ----
    # These three catch records whose assertion is not a pathogenicity call at all
    # (drug response, "not provided", association) or whose classification sits
    # below the configured review threshold. Because the first matching rule wins,
    # anything reaching here has already failed every classification rule above,
    # so the variant falls back to what its genomic position alone supports.
    Rule(
        id="M5_clinvar_unusable_in_coding_exon",
        category=CATEGORY_MODERATE,
        summary="A ClinVar record exists but gives no usable classification, and the "
                "variant is in a coding exon",
        rationale="The assertion is either not about pathogenicity (for example a drug "
                  "response record) or falls below the configured review threshold, so "
                  "it cannot drive the category. The variant is treated as an "
                  "unassessed coding-exon change, which is worth a look.",
        limitation="The ClinVar record is shown alongside, but it carries no weight in "
                   "this category. Position inside coding sequence says nothing about "
                   "effect.",
        test=lambda e, c: (e.has_clinvar and e.region == REGION_CDS),
    ),
    Rule(
        id="L4_clinvar_unusable_in_noncoding_exon",
        category=CATEGORY_LOW,
        summary="A ClinVar record exists but gives no usable classification, and the "
                "variant is in a UTR or non-coding exon",
        rationale="As above, but the position carries less expected functional weight, "
                  "so it ranks lower.",
        limitation="The ClinVar record is displayed but did not determine this category.",
        test=lambda e, c: (e.has_clinvar and e.region == REGION_EXON_NONCODING),
    ),
    Rule(
        id="I4_clinvar_unusable_elsewhere",
        category=CATEGORY_INSUFFICIENT,
        summary="A ClinVar record exists but gives no usable classification, and the "
                "variant is intronic, intergenic or unannotated",
        rationale="Neither the record nor the position supports a priority judgement.",
        limitation="A ClinVar record being present is not itself evidence of anything "
                   "about pathogenicity.",
        test=lambda e, c: (e.has_clinvar),
    ),

    # ---------------- Insufficient ----------------
    Rule(
        id="I1_positional_evidence_only",
        category=CATEGORY_INSUFFICIENT,
        summary="Only the variant's genomic position is known; nothing has assessed it",
        rationale="Intronic and intergenic variants with no ClinVar record and no VEP "
                  "result carry no evidence on which a priority could honestly be based.",
        limitation="This is the most common outcome and is the honest one. It does NOT "
                   "mean the variant is unimportant - regulatory and intronic variants "
                   "can matter, and this project simply has no evidence either way.",
        test=lambda e, c: (e.region in (REGION_INTRONIC, REGION_INTERGENIC)
                           and not e.has_vep and not e.has_clinvar),
    ),
    Rule(
        id="I2_no_gene_annotation",
        category=CATEGORY_INSUFFICIENT,
        summary="The variant is not on the primary assembly, so no annotation exists",
        rationale="Records on alt, random, unplaced and HLA contigs have UCSC-style names "
                  "with no counterpart in the Ensembl annotation, so no evidence was "
                  "gathered for them.",
        limitation="These variants are unevaluated, not evaluated and dismissed.",
        test=lambda e, c: (e.region is None),
    ),
    Rule(
        id="I3_unclassified",
        category=CATEGORY_INSUFFICIENT,
        summary="The available evidence did not match any configured rule",
        rationale="A catch-all so that every variant receives an explicit, recorded "
                  "outcome and nothing is silently dropped.",
        limitation="If variants land here in quantity, the rule set needs extending; the "
                   "count is reported in the summary so this is visible.",
        test=lambda e, c: True,
    ),
]

RULES_BY_ID = {r.id: r for r in RULES}
RULE_BIT = {r.id: 1 << i for i, r in enumerate(RULES)}
BIT_RULE = {bit: rid for rid, bit in RULE_BIT.items()}


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

def score_components(e: Evidence, cfg: dict) -> Optional[list[tuple[str, int]]]:
    """
    Transparent additive score, returned as the list of named contributions.

    Returns None when the variant has neither ClinVar nor VEP evidence: scoring
    a variant we know nothing about would invent a distinction that the data
    does not support.
    """
    sc = cfg.get("score", {})
    if not sc.get("enabled", True):
        return None
    if not (e.has_clinvar or e.has_vep):
        return None

    parts: list[tuple[str, int]] = []

    if e.clinvar_class:
        w = sc["clinvar_class"].get(e.clinvar_class, 0)
        if w:
            parts.append((f"ClinVar class '{e.clinvar_class}'", w))
        if e.review_stars:
            parts.append((f"ClinVar review ({e.review_stars} star)",
                          e.review_stars * sc["per_review_star"]))

    if e.vep_impact:
        w = sc["vep_impact"].get(e.vep_impact, 0)
        if w:
            parts.append((f"VEP impact {e.vep_impact}", w))

    if e.sift:
        key = e.sift.lower().replace(" ", "_")
        w = sc["sift"].get(key, 0)
        if w:
            parts.append((f"SIFT {e.sift}", w))

    if e.polyphen:
        key = e.polyphen.lower().replace(" ", "_")
        w = sc["polyphen"].get(key, 0)
        if w:
            parts.append((f"PolyPhen-2 {e.polyphen}", w))

    ctx = sc["context"]
    if e.is_protein_coding and ctx.get("protein_coding_gene"):
        parts.append(("Protein-coding gene", ctx["protein_coding_gene"]))
    region_key = {
        REGION_CDS: "region_cds",
        REGION_EXON_NONCODING: "region_exonic_noncoding_or_utr",
        REGION_INTRONIC: "region_intronic",
        REGION_INTERGENIC: "region_intergenic",
    }.get(e.region if e.region is not None else -1)
    if region_key and ctx.get(region_key):
        parts.append((REGION_LABELS[e.region], ctx[region_key]))

    return parts


def missing_evidence(e: Evidence) -> list[str]:
    """What the engine would have used but did not have."""
    missing = []
    if e.region is None:
        missing.append("Gene and region annotation (not on the primary assembly)")
    elif e.gene_biotype is None:
        missing.append("Overlapping gene (position is intergenic)")
    if not e.has_clinvar:
        missing.append("ClinVar clinical assertion (no record for this exact allele)")
    if not e.has_vep:
        missing.append("VEP consequence (variant was not in the VEP subset)")
    else:
        if e.sift is None:
            missing.append("SIFT prediction (not applicable or not returned)")
        if e.polyphen is None:
            missing.append("PolyPhen-2 prediction (not applicable or not returned)")
    missing.append("Allele frequency (absent from the source VCF)")
    missing.append("Individual genotypes (absent from the source VCF)")
    return missing


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

@dataclass
class Result:
    category: int
    rule_id: str
    rulemask: int
    tier: int
    score: Optional[int]
    components: Optional[list[tuple[str, int]]]

    @property
    def category_label(self) -> str:
        return CATEGORY_LABELS[self.category]

    @property
    def tier_label(self) -> str:
        return TIER_LABELS[self.tier]


def load_config(path: str = DEFAULT_CONFIG_PATH) -> dict:
    """Load the rule configuration, falling back to built-in defaults."""
    if not os.path.exists(path):
        return {
            "version": "built-in",
            "thresholds": {"min_review_stars_for_high": 1,
                           "min_review_stars_for_low": 1,
                           "min_review_stars_for_moderate": 0},
            "score": {"enabled": False},
            "rules_enabled": {r.id: True for r in RULES},
        }
    with open(path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg.setdefault("rules_enabled", {})
    return cfg


def evaluate(e: Evidence, cfg: dict) -> Result:
    """Apply the rules in order; the first match assigns the category."""
    enabled = cfg.get("rules_enabled", {})
    for rule in RULES:
        if enabled.get(rule.id, True) is False:
            continue
        if rule.test(e, cfg):
            comps = score_components(e, cfg)
            total = sum(w for _, w in comps) if comps else None
            return Result(
                category=rule.category,
                rule_id=rule.id,
                rulemask=RULE_BIT[rule.id],
                tier=e.tier,
                score=total,
                components=comps,
            )
    # I3 is a catch-all, so this is unreachable unless every rule is disabled.
    return Result(CATEGORY_INSUFFICIENT, "I3_unclassified",
                  RULE_BIT["I3_unclassified"], e.tier, None, None)


def describe_rules() -> list[dict[str, Any]]:
    """The full rule catalogue, for the API and the documentation."""
    return [
        {
            "id": r.id,
            "category": CATEGORY_LABELS[r.category],
            "category_code": r.category,
            "summary": r.summary,
            "rationale": r.rationale,
            "limitation": r.limitation,
            "order": i + 1,
        }
        for i, r in enumerate(RULES)
    ]
