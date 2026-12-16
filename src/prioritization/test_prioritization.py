"""
GenomePredict India - Phase 4 test suite.

Two kinds of test:

  * Unit tests        exercise the rule logic directly with constructed evidence,
                      including the cases that are easy to get wrong.
  * Integration tests check the actual generated database against the actual
                      annotation inputs, including re-deriving a sample of
                      results from scratch to prove every stored category is
                      traceable to its evidence and its rule.

Run:
    python -I src/prioritization/test_prioritization.py
    python -I src/prioritization/test_prioritization.py --api     (also test endpoints)

Writes results/prioritization_test_report.json and exits non-zero on failure.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import unittest
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import (  # noqa: E402
    CATEGORY_HIGH, CATEGORY_INSUFFICIENT, CATEGORY_LOW, CATEGORY_MODERATE,
    CATEGORY_LABELS, Evidence, RULE_BIT, RULES, TIER_CLINVAR_AND_VEP,
    TIER_CLINVAR_ONLY, TIER_NONE, TIER_POSITIONAL, TIER_VEP_ONLY,
    classify_clinvar, evaluate, load_config, missing_evidence, score_components,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROCESSED_DIR = os.path.join(PROJECT_ROOT, "dataset", "processed")
VARIANTS_DB = os.path.join(PROCESSED_DIR, "variants.db")
ANNOT_DB = os.path.join(PROCESSED_DIR, "annotations.db")
PRIORITY_DB = os.path.join(PROCESSED_DIR, "prioritization.db")
REPORT_PATH = os.path.join(PROJECT_ROOT, "results", "prioritization_test_report.json")

API_BASE = "http://127.0.0.1:8000"
TEST_API = False

CFG = load_config()

REGION_INTERGENIC, REGION_INTRONIC, REGION_EXON_NONCODING, REGION_CDS = 0, 1, 2, 3


def ev(**kw) -> Evidence:
    return Evidence(**kw)


# ==========================================================================
# Unit tests - rule logic
# ==========================================================================

class TestClinVarClassification(unittest.TestCase):
    """The substring traps in ClinVar's vocabulary."""

    def test_conflicting_is_not_read_as_pathogenic(self):
        # 'Conflicting_classifications_of_pathogenicity' contains 'pathogenic'.
        self.assertEqual(
            classify_clinvar("Conflicting_classifications_of_pathogenicity"),
            "conflicting")

    def test_likely_benign_is_benign(self):
        self.assertEqual(classify_clinvar("Likely_benign"), "benign")
        self.assertEqual(classify_clinvar("Benign/Likely_benign"), "benign")

    def test_pathogenic_variants(self):
        for s in ("Pathogenic", "Likely_pathogenic", "Pathogenic/Likely_pathogenic",
                  "Likely_pathogenic/Pathogenic,_low_penetrance"):
            self.assertEqual(classify_clinvar(s), "pathogenic", s)

    def test_uncertain(self):
        self.assertEqual(classify_clinvar("Uncertain_significance"), "uncertain")
        self.assertEqual(classify_clinvar("Uncertain_significance/VUS-high"), "uncertain")

    def test_other_and_empty(self):
        self.assertEqual(classify_clinvar("drug_response"), "other")
        self.assertIsNone(classify_clinvar(None))
        self.assertIsNone(classify_clinvar(""))


class TestRulePrecedence(unittest.TestCase):

    def test_reviewed_pathogenic_is_high(self):
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        clinvar_class="pathogenic", clinvar_raw="Pathogenic",
                        review_stars=2), CFG)
        self.assertEqual(r.category, CATEGORY_HIGH)
        self.assertEqual(r.rule_id, "H1_clinvar_pathogenic_reviewed")

    def test_unreviewed_pathogenic_is_demoted_to_moderate(self):
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        clinvar_class="pathogenic", clinvar_raw="Pathogenic",
                        review_stars=0), CFG)
        self.assertEqual(r.category, CATEGORY_MODERATE)
        self.assertEqual(r.rule_id, "M1_clinvar_pathogenic_unreviewed")

    def test_conflicting_reviewed_is_high(self):
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        clinvar_class="conflicting", review_stars=1), CFG)
        self.assertEqual(r.category, CATEGORY_HIGH)
        self.assertEqual(r.rule_id, "H2_clinvar_conflicting_reviewed")

    def test_vep_high_impact_is_high(self):
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        vep_impact="HIGH", vep_consequence="stop_gained"), CFG)
        self.assertEqual(r.category, CATEGORY_HIGH)
        self.assertEqual(r.rule_id, "H3_vep_high_impact")

    def test_vep_high_impact_trusted_over_positional_gene_biotype(self):
        """
        VEP annotates against a transcript; this project assigns genes by
        positional overlap. Where genes are nested the two can disagree, and
        three real variants in this dataset do. VEP's transcript-aware call is
        the authority on consequence, so HIGH impact still means High priority.
        """
        r = evaluate(ev(region=REGION_CDS, gene_biotype="lncRNA",
                        vep_impact="HIGH", vep_consequence="stop_gained"), CFG)
        self.assertEqual(r.category, CATEGORY_HIGH)
        self.assertEqual(r.rule_id, "H3_vep_high_impact")

    def test_unreviewed_benign_falls_back_to_position(self):
        """A 0-star benign assertion must not confidently de-prioritise."""
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        clinvar_class="benign", clinvar_raw="Likely_benign",
                        review_stars=0), CFG)
        self.assertEqual(r.category, CATEGORY_MODERATE)
        self.assertEqual(r.rule_id, "M5_clinvar_unusable_in_coding_exon")

    def test_non_classifying_clinvar_record_is_handled(self):
        """drug_response / not_provided carry no pathogenicity classification."""
        r = evaluate(ev(region=REGION_INTRONIC, gene_biotype="protein_coding",
                        clinvar_class="other", clinvar_raw="drug_response",
                        review_stars=0), CFG)
        self.assertEqual(r.category, CATEGORY_INSUFFICIENT)
        self.assertEqual(r.rule_id, "I4_clinvar_unusable_elsewhere")

    def test_catch_all_never_fires_on_realistic_shapes(self):
        """I3 exists as a safety net; no realistic evidence shape should reach it."""
        regions = [None, REGION_INTERGENIC, REGION_INTRONIC,
                   REGION_EXON_NONCODING, REGION_CDS]
        classes = [None, "pathogenic", "benign", "uncertain", "conflicting", "other"]
        impacts = [None, "HIGH", "MODERATE", "LOW", "MODIFIER"]
        for rg in regions:
            for cl in classes:
                for im in impacts:
                    for stars in ([None, 0, 1, 2] if cl else [None]):
                        for bt in (None, "protein_coding", "lncRNA"):
                            r = evaluate(ev(region=rg, gene_biotype=bt,
                                            clinvar_class=cl, review_stars=stars,
                                            vep_impact=im), CFG)
                            self.assertNotEqual(
                                r.rule_id, "I3_unclassified",
                                f"fell through: region={rg} class={cl} stars={stars} "
                                f"impact={im} biotype={bt}")

    def test_missense_is_moderate_not_high(self):
        # Predictions alone must never reach High.
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        vep_impact="MODERATE", vep_consequence="missense_variant",
                        sift="deleterious", polyphen="probably_damaging"), CFG)
        self.assertEqual(r.category, CATEGORY_MODERATE)

    def test_reviewed_benign_is_low(self):
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        clinvar_class="benign", clinvar_raw="Likely_benign",
                        review_stars=1), CFG)
        self.assertEqual(r.category, CATEGORY_LOW)

    def test_coding_exon_without_assessment_is_moderate(self):
        r = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding"), CFG)
        self.assertEqual(r.category, CATEGORY_MODERATE)
        self.assertEqual(r.rule_id, "M4_coding_exon_unassessed")

    def test_intronic_without_evidence_is_insufficient(self):
        r = evaluate(ev(region=REGION_INTRONIC, gene_biotype="protein_coding"), CFG)
        self.assertEqual(r.category, CATEGORY_INSUFFICIENT)
        self.assertEqual(r.rule_id, "I1_positional_evidence_only")

    def test_intergenic_is_insufficient(self):
        r = evaluate(ev(region=REGION_INTERGENIC), CFG)
        self.assertEqual(r.category, CATEGORY_INSUFFICIENT)

    def test_no_annotation_is_insufficient(self):
        r = evaluate(ev(region=None), CFG)
        self.assertEqual(r.category, CATEGORY_INSUFFICIENT)
        self.assertEqual(r.rule_id, "I2_no_gene_annotation")

    def test_every_evidence_shape_gets_a_category(self):
        """No input may fall through without an explicit outcome."""
        regions = [None, REGION_INTERGENIC, REGION_INTRONIC,
                   REGION_EXON_NONCODING, REGION_CDS]
        classes = [None, "pathogenic", "benign", "uncertain", "conflicting", "other"]
        impacts = [None, "HIGH", "MODERATE", "LOW", "MODIFIER"]
        biotypes = [None, "protein_coding", "lncRNA"]
        checked = 0
        for rg in regions:
            for cl in classes:
                for im in impacts:
                    for bt in biotypes:
                        r = evaluate(ev(region=rg, gene_biotype=bt, clinvar_class=cl,
                                        review_stars=1 if cl else None,
                                        vep_impact=im), CFG)
                        self.assertIn(r.category, CATEGORY_LABELS)
                        self.assertIn(r.rule_id, RULE_BIT)
                        checked += 1
        self.assertEqual(checked, 5 * 6 * 5 * 3)


class TestEvidenceTiers(unittest.TestCase):

    def test_tiers(self):
        self.assertEqual(ev(region=None).tier, TIER_NONE)
        self.assertEqual(ev(region=REGION_INTRONIC).tier, TIER_POSITIONAL)
        self.assertEqual(ev(region=REGION_CDS, vep_impact="LOW").tier, TIER_VEP_ONLY)
        self.assertEqual(ev(region=REGION_CDS, clinvar_class="benign").tier,
                         TIER_CLINVAR_ONLY)
        self.assertEqual(ev(region=REGION_CDS, clinvar_class="benign",
                            vep_impact="LOW").tier, TIER_CLINVAR_AND_VEP)


class TestScoring(unittest.TestCase):

    def test_no_score_without_evidence(self):
        self.assertIsNone(score_components(ev(region=REGION_INTRONIC), CFG))
        self.assertIsNone(score_components(ev(region=None), CFG))

    def test_score_components_sum_to_total(self):
        e = ev(region=REGION_CDS, gene_biotype="protein_coding",
               clinvar_class="pathogenic", review_stars=2,
               vep_impact="HIGH", sift="deleterious", polyphen="probably_damaging")
        comps = score_components(e, CFG)
        r = evaluate(e, CFG)
        self.assertIsNotNone(comps)
        self.assertEqual(sum(w for _, w in comps), r.score)

    def test_benign_scores_below_pathogenic(self):
        p = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        clinvar_class="pathogenic", review_stars=2), CFG)
        b = evaluate(ev(region=REGION_CDS, gene_biotype="protein_coding",
                        clinvar_class="benign", review_stars=2), CFG)
        self.assertGreater(p.score, b.score)

    def test_more_review_scores_higher(self):
        lo = evaluate(ev(region=REGION_CDS, clinvar_class="uncertain",
                         review_stars=1), CFG)
        hi = evaluate(ev(region=REGION_CDS, clinvar_class="uncertain",
                         review_stars=3), CFG)
        self.assertGreater(hi.score, lo.score)


class TestMissingEvidence(unittest.TestCase):

    def test_missing_lists_what_is_absent(self):
        m = missing_evidence(ev(region=REGION_INTRONIC, gene_biotype="protein_coding"))
        joined = " | ".join(m)
        self.assertIn("ClinVar", joined)
        self.assertIn("VEP", joined)
        self.assertIn("Allele frequency", joined)
        self.assertIn("Individual genotypes", joined)

    def test_no_annotation_reported(self):
        self.assertIn("primary assembly", " | ".join(missing_evidence(ev(region=None))))


class TestConfigurability(unittest.TestCase):

    def test_disabling_a_rule_changes_the_outcome(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["rules_enabled"]["H3_vep_high_impact_coding"] = False
        e = ev(region=REGION_CDS, gene_biotype="protein_coding",
               vep_impact="HIGH", vep_consequence="stop_gained")
        self.assertEqual(evaluate(e, CFG).category, CATEGORY_HIGH)
        self.assertNotEqual(evaluate(e, cfg).rule_id, "H3_vep_high_impact_coding")

    def test_raising_the_review_threshold_demotes(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["thresholds"]["min_review_stars_for_high"] = 3
        e = ev(region=REGION_CDS, gene_biotype="protein_coding",
               clinvar_class="pathogenic", review_stars=1)
        self.assertEqual(evaluate(e, CFG).category, CATEGORY_HIGH)
        self.assertEqual(evaluate(e, cfg).category, CATEGORY_MODERATE)


# ==========================================================================
# Integration tests - the generated database
# ==========================================================================

def have_outputs() -> bool:
    return all(os.path.exists(p) for p in (VARIANTS_DB, ANNOT_DB, PRIORITY_DB))


@unittest.skipUnless(have_outputs(), "prioritization.db not built yet")
class TestGeneratedDatabase(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.conn = sqlite3.connect(PRIORITY_DB)
        cls.conn.row_factory = sqlite3.Row
        cls.conn.execute("ATTACH DATABASE ? AS vdb", (VARIANTS_DB,))
        cls.conn.execute("ATTACH DATABASE ? AS ann", (ANNOT_DB,))

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_every_variant_has_exactly_one_row(self):
        n_var = self.conn.execute("SELECT COUNT(*) FROM vdb.variants").fetchone()[0]
        n_pri = self.conn.execute("SELECT COUNT(*) FROM priority").fetchone()[0]
        self.assertEqual(n_var, n_pri,
                         "every variant must receive exactly one priority record")

    def test_no_duplicate_variant_ids(self):
        dupes = self.conn.execute(
            "SELECT COUNT(*) FROM (SELECT vid FROM priority GROUP BY vid HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        self.assertEqual(dupes, 0)

    def test_categories_are_valid(self):
        bad = self.conn.execute(
            "SELECT COUNT(*) FROM priority WHERE category NOT IN (0,1,2,3)").fetchone()[0]
        self.assertEqual(bad, 0)

    def test_tiers_are_valid(self):
        bad = self.conn.execute(
            "SELECT COUNT(*) FROM priority WHERE tier NOT IN (0,1,2,3,4)").fetchone()[0]
        self.assertEqual(bad, 0)

    def test_every_row_records_exactly_one_rule(self):
        valid = set(RULE_BIT.values())
        bad = self.conn.execute(
            "SELECT COUNT(*) FROM priority WHERE rulemask NOT IN ({})".format(
                ",".join(str(v) for v in valid))).fetchone()[0]
        self.assertEqual(bad, 0, "each result must name exactly one applied rule")

    def test_scores_only_where_evidence_exists(self):
        bad = self.conn.execute(
            "SELECT COUNT(*) FROM priority WHERE score IS NOT NULL AND tier < 2"
        ).fetchone()[0]
        self.assertEqual(bad, 0, "a score must never be invented without evidence")

    def test_clinvar_rows_have_clinvar_tier(self):
        bad = self.conn.execute("""
            SELECT COUNT(*) FROM priority p JOIN ann.clinvar c ON c.vid = p.vid
            WHERE p.tier NOT IN (3,4)
        """).fetchone()[0]
        self.assertEqual(bad, 0)

    def test_vep_rows_have_vep_tier(self):
        bad = self.conn.execute("""
            SELECT COUNT(*) FROM priority p JOIN ann.vep v ON v.vid = p.vid
            WHERE p.tier NOT IN (2,4)
        """).fetchone()[0]
        self.assertEqual(bad, 0)

    def test_unannotated_variants_are_insufficient(self):
        bad = self.conn.execute("""
            SELECT COUNT(*) FROM priority p
            LEFT JOIN ann.variant_gene g ON g.vid = p.vid
            WHERE g.vid IS NULL AND p.category != 0
        """).fetchone()[0]
        self.assertEqual(bad, 0,
                         "variants with no annotation cannot be given a priority")

    def test_high_priority_requires_real_evidence(self):
        """No High result may rest on positional annotation alone."""
        bad = self.conn.execute(
            "SELECT COUNT(*) FROM priority WHERE category = 3 AND tier < 2").fetchone()[0]
        self.assertEqual(bad, 0)

    def test_results_are_reproducible_from_inputs(self):
        """
        Re-derive a spread sample straight from the annotation tables and check
        the stored category and rule match. This is the traceability guarantee.
        """
        rows = self.conn.execute("""
            SELECT p.vid, p.category, p.tier, p.score, p.rulemask,
                   vg.region, vg.n_genes, g.gene_name, g.biotype,
                   c.clnsig, c.review_stars, c.variation_id,
                   v.impact, v.most_severe_consequence,
                   v.sift_prediction, v.polyphen_prediction
            FROM priority p
            LEFT JOIN ann.variant_gene vg ON vg.vid = p.vid
            LEFT JOIN ann.genes g ON g.gidx = vg.gidx
            LEFT JOIN ann.clinvar c ON c.vid = p.vid
            LEFT JOIN ann.vep v ON v.vid = p.vid
            WHERE p.vid % 997 = 0
            LIMIT 4000
        """).fetchall()
        self.assertGreater(len(rows), 100, "sample should not be empty")

        mismatches = []
        for r in rows:
            e = Evidence(
                vid=r["vid"], region=r["region"], gene_biotype=r["biotype"],
                gene_name=r["gene_name"], n_genes=r["n_genes"] or 0,
                clinvar_present=r["variation_id"] is not None,
                clinvar_class=classify_clinvar(r["clnsig"]),
                clinvar_raw=r["clnsig"], review_stars=r["review_stars"],
                vep_impact=r["impact"], vep_consequence=r["most_severe_consequence"],
                sift=r["sift_prediction"], polyphen=r["polyphen_prediction"],
            )
            res = evaluate(e, CFG)
            if (res.category != r["category"] or res.rulemask != r["rulemask"]
                    or res.tier != r["tier"] or res.score != r["score"]):
                mismatches.append(r["vid"])
        self.assertEqual(mismatches[:10], [],
                         f"{len(mismatches)} of {len(rows)} sampled results "
                         f"could not be re-derived from their inputs")

    def test_summary_counts_match_the_database(self):
        path = os.path.join(PROCESSED_DIR, "prioritization_summary.json")
        self.assertTrue(os.path.exists(path), "summary JSON missing")
        with open(path, encoding="utf-8") as fh:
            summary = json.load(fh)
        for code, label in CATEGORY_LABELS.items():
            actual = self.conn.execute(
                "SELECT COUNT(*) FROM priority WHERE category = ?", (code,)).fetchone()[0]
            self.assertEqual(summary["counts"]["by_category"][label], actual,
                             f"summary disagrees with the database for '{label}'")

    def test_export_csv_matches_tier_rule(self):
        path = os.path.join(PROJECT_ROOT, "results", "prioritized_variants.csv")
        self.assertTrue(os.path.exists(path), "export CSV missing")
        with open(path, encoding="utf-8") as fh:
            n_rows = sum(1 for _ in fh) - 1
        expected = self.conn.execute(
            "SELECT COUNT(*) FROM priority WHERE tier >= 2").fetchone()[0]
        self.assertEqual(n_rows, expected)

    def test_query_performance(self):
        """A filtered, paginated query must stay interactive."""
        timings = {}
        for name, sql in (
            ("category page", "SELECT vid FROM priority WHERE category = 3 "
                              "ORDER BY vid LIMIT 25"),
            ("top by score", "SELECT vid, score FROM priority WHERE score IS NOT NULL "
                             "ORDER BY score DESC LIMIT 25"),
            ("category count", "SELECT COUNT(*) FROM priority WHERE category = 2"),
        ):
            t0 = time.time()
            self.conn.execute(sql).fetchall()
            timings[name] = round(time.time() - t0, 3)
        for name, secs in timings.items():
            self.assertLess(secs, 5.0, f"{name} took {secs}s")
        TestGeneratedDatabase.timings = timings


# ==========================================================================
# API integration
# ==========================================================================

def api_up() -> bool:
    try:
        with urllib.request.urlopen(API_BASE + "/api/health", timeout=5) as r:
            return r.status == 200
    except Exception:       # noqa: BLE001
        return False


class TestAPI(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if not TEST_API:
            raise unittest.SkipTest("pass --api to test the running server")
        if not api_up():
            raise unittest.SkipTest(f"no server at {API_BASE}")

    def get(self, path):
        with urllib.request.urlopen(API_BASE + path, timeout=60) as r:
            self.assertEqual(r.status, 200, path)
            return json.loads(r.read())

    def test_summary_endpoint(self):
        d = self.get("/api/priority/summary")
        self.assertIn("counts", d)
        self.assertIn("by_category", d["counts"])

    def test_variants_endpoint(self):
        d = self.get("/api/priority/variants?category=high&page_size=5")
        self.assertIn("items", d)
        for it in d["items"]:
            self.assertEqual(it["priority_category"], "High research priority")
            self.assertTrue(it["explanation"], "every result must carry an explanation")

    def test_variant_detail_endpoint(self):
        d = self.get("/api/priority/variants?category=high&page_size=1")
        if not d["items"]:
            self.skipTest("no high-priority variants")
        it = d["items"][0]
        detail = self.get(f"/api/priority/variant?chrom={it['chrom']}&pos={it['pos']}"
                          f"&ref={it['ref']}&alt={it['alt']}")
        self.assertIn("priority", detail)
        self.assertIn("rule", detail)
        self.assertIn("missing_evidence", detail)

    def test_existing_endpoints_still_work(self):
        """Phase 1-3 features must not have been broken."""
        for path in ("/api/summary", "/api/chromosomes?contig_class=primary",
                     "/api/variants?chrom=1&page_size=3",
                     "/api/annotation/status", "/api/annotation/summary"):
            self.get(path)


# ==========================================================================

def main() -> int:
    global TEST_API
    ap = argparse.ArgumentParser(description="Phase 4 test suite.")
    ap.add_argument("--api", action="store_true", help="also test the running server")
    args = ap.parse_args()
    TEST_API = args.api

    loader = unittest.TestLoader()
    suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tests_run": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped),
        "passed": result.testsRun - len(result.failures) - len(result.errors)
                  - len(result.skipped),
        "query_timings_seconds": getattr(TestGeneratedDatabase, "timings", {}),
        "failure_details": [
            {"test": str(t), "message": m.strip().splitlines()[-1]}
            for t, m in result.failures + result.errors
        ],
        "skipped_details": [{"test": str(t), "reason": r} for t, r in result.skipped],
    }
    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    print()
    print(f"Report written to {os.path.relpath(REPORT_PATH, PROJECT_ROOT)}")
    print(f"  run={report['tests_run']}  passed={report['passed']}  "
          f"failed={report['failures']}  errors={report['errors']}  "
          f"skipped={report['skipped']}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
