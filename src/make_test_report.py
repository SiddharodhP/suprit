"""
GenomePredict India - Phase 6: generate the functional test report.

Builds docs/TEST_REPORT.md from the JSON files the test runs actually produced,
so the document cannot claim a result the tests did not record. Re-run it after
any test run and the report follows.

Sources:
    results/system_verification_report.json   105 end-to-end system checks
    results/prioritization_test_report.json   Phase 4 suite
    results/ml_test_report.json               Phase 5 suite
    results/annotation_verification.json      Phase 3 source verification

Run:
    python src/make_test_report.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(PROJECT_ROOT, "results")
DOCS = os.path.join(PROJECT_ROOT, "docs")
OUT = os.path.join(DOCS, "TEST_REPORT.md")


def load(name: str):
    p = os.path.join(RESULTS, name)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def esc(v) -> str:
    return str(v).replace("|", "\\|").replace("\n", " ")


def main() -> int:
    sysrep = load("system_verification_report.json")
    pri = load("prioritization_test_report.json")
    ml = load("ml_test_report.json")
    ann = load("annotation_verification.json")

    if sysrep is None:
        raise SystemExit("ERROR: run `python src/verify_system.py` first.")

    os.makedirs(DOCS, exist_ok=True)
    L: list[str] = []
    w = L.append

    total = sysrep["totals"]["checks"]
    passed = sysrep["totals"]["passed"]
    failed = sysrep["totals"]["failed"]
    skipped = sysrep["totals"]["skipped"]

    suite_total = total + (pri["tests_run"] if pri else 0) + (ml["tests_run"] if ml else 0)
    suite_pass = passed + (pri["passed"] if pri else 0) + (ml["passed"] if ml else 0)
    suite_fail = failed + (pri["failures"] + pri["errors"] if pri else 0) \
                        + (ml["failures"] + ml["errors"] if ml else 0)

    w("# GenomePredict India — Functional Test Report")
    w("")
    w(f"*Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} UTC "
      f"from the recorded test runs. This file is produced by "
      f"`src/make_test_report.py` and is not written by hand — every row below "
      f"comes from a JSON result file emitted by an actual execution.*")
    w("")
    w("## Summary")
    w("")
    w("| Suite | Tests | Passed | Failed | Skipped |")
    w("|---|---|---|---|---|")
    w(f"| System verification (end-to-end) | {total} | {passed} | {failed} | {skipped} |")
    if pri:
        w(f"| Phase 4 prioritisation suite | {pri['tests_run']} | {pri['passed']} | "
          f"{pri['failures'] + pri['errors']} | {pri['skipped']} |")
    if ml:
        w(f"| Phase 5 machine-learning suite | {ml['tests_run']} | {ml['passed']} | "
          f"{ml['failures'] + ml['errors']} | {ml['skipped']} |")
    w(f"| **Total** | **{suite_total}** | **{suite_pass}** | **{suite_fail}** | — |")
    w("")
    if suite_fail == 0:
        w(f"**All {suite_total} tests pass.**")
    else:
        w(f"**{suite_fail} test(s) failing — see the detail tables below.**")
    w("")
    w("### How to reproduce")
    w("")
    w("Start the website in one terminal:")
    w("")
    w("```bash")
    w("python run.py")
    w("```")
    w("")
    w("Then in a second terminal:")
    w("")
    w("```bash")
    w("python src/verify_system.py")
    w("```")
    w("")
    w("```bash")
    w("python -I src/prioritization/test_prioritization.py --api")
    w("```")
    w("")
    w("```bash")
    w("python src/ml/test_ml.py --api")
    w("```")
    w("")
    w("```bash")
    w("python src/make_test_report.py")
    w("```")
    w("")

    # ---- system verification, grouped by section -------------------------
    w("---")
    w("")
    w("## 1. System verification — end-to-end")
    w("")
    w("Every check records the test case, what was expected, what was actually "
      "observed, and the status. Databases are opened read-only.")
    w("")
    sections: dict[str, list] = {}
    for c in sysrep["cases"]:
        sections.setdefault(c["section"], []).append(c)

    for name, items in sections.items():
        p = sum(1 for c in items if c["status"] == "PASS")
        w(f"### {name}")
        w("")
        w(f"*{p}/{len(items)} passed*")
        w("")
        w("| # | Test case | Expected | Actual | Status |")
        w("|---|---|---|---|---|")
        for c in items:
            mark = {"PASS": "PASS", "FAIL": "**FAIL**", "SKIP": "skip"}[c["status"]]
            w(f"| {c['id']} | {esc(c['test_case'])} | {esc(c['expected'])} | "
              f"{esc(c['actual'])} | {mark} |")
        w("")
        notes = [c for c in items if c.get("note")]
        if notes:
            for c in notes:
                w(f"> **{c['id']}.** {esc(c['note'])}")
            w("")

    # ---- key facts --------------------------------------------------------
    facts = sysrep.get("key_facts", {})
    if facts:
        w("### Reconciled figures")
        w("")
        w("These numbers were read from the databases during verification and "
          "matched against the published summary files.")
        w("")
        w("| Quantity | Value |")
        w("|---|---|")
        for k, v in facts.items():
            w(f"| {k.replace('_', ' ')} | {v:,} |")
        w("")

    # ---- unit suites ------------------------------------------------------
    for title, rep, cmd in (
        ("2. Phase 4 — prioritisation suite", pri,
         "python -I src/prioritization/test_prioritization.py --api"),
        ("3. Phase 5 — machine-learning suite", ml,
         "python src/ml/test_ml.py --api"),
    ):
        if not rep:
            continue
        w("---")
        w("")
        w(f"## {title}")
        w("")
        w(f"Run with `{cmd}` on "
          f"{rep.get('generated_at_utc', 'unknown date')}.")
        w("")
        w("| Result | Count |")
        w("|---|---|")
        w(f"| Tests run | {rep['tests_run']} |")
        w(f"| Passed | {rep['passed']} |")
        w(f"| Failed | {rep['failures']} |")
        w(f"| Errors | {rep['errors']} |")
        w(f"| Skipped | {rep['skipped']} |")
        w("")
        if rep.get("failure_details"):
            w("**Failures:**")
            w("")
            for f in rep["failure_details"]:
                w(f"- `{esc(f['test'])}` — {esc(f['message'])}")
            w("")
        if rep.get("query_timings_seconds"):
            w("**Query timings:**")
            w("")
            w("| Query | Seconds |")
            w("|---|---|")
            for k, v in rep["query_timings_seconds"].items():
                w(f"| {esc(k)} | {v} |")
            w("")

    # ---- annotation verification -----------------------------------------
    if ann:
        w("---")
        w("")
        w("## 4. Phase 3 — annotation verified against its sources")
        w("")
        w("Run with `python -I src/annotation/verify_annotation.py`. This checks "
          "our annotations against the original databases, independently of the "
          "code that produced them.")
        w("")
        a = ann.get("assembly_check", {})
        w("| Check | Result |")
        w("|---|---|")
        w(f"| Variant file assembly | {esc(a.get('variant_assembly'))} |")
        w(f"| ClinVar reference | {esc(a.get('clinvar_reference'))} |")
        w(f"| Annotation assembly | {esc(a.get('annotation_assembly'))} |")
        w(f"| Ensembl release | {esc(a.get('ensembl_release'))} |")
        w(f"| Chromosome naming consistent | {esc(a.get('chromosome_naming_consistent'))} |")
        w(f"| **Assembly check** | **{'PASS' if a.get('passed') else 'FAIL'}** |")
        w("")
        g = ann.get("gene_check", {})
        if g and not g.get("skipped"):
            w(f"**Gene assignment vs the Ensembl REST API:** "
              f"{g.get('agree')}/{g.get('checked')} agreed "
              f"({g.get('agreement_percent')}%), with "
              f"{g.get('request_failures', 0)} requests failing on timeouts or rate "
              f"limits. Failed requests are transient API problems, not "
              f"disagreements, and are reported rather than hidden.")
            w("")
        c = ann.get("clinvar_check", {})
        if c and not c.get("skipped"):
            w(f"**ClinVar records vs the source VCF:** {c.get('agree')}/"
              f"{c.get('checked')} matched exactly on clinical significance and "
              f"accession.")
            w("")

    # ---- known limitations ------------------------------------------------
    w("---")
    w("")
    w("## 5. What these tests do not cover")
    w("")
    for line in [
        "They verify that the software does what it claims with the data it has. "
        "They cannot verify the biology.",
        "ClinVar labels are submitted assertions, so a passing test says the "
        "pipeline handled them correctly, not that they are correct.",
        "The machine-learning result is a negative one: the tests confirm it was "
        "measured properly, not that a useful model exists.",
        "No test covers deployment, concurrent users, or long-running stability — "
        "the application is a single-user local research tool.",
        "Browser testing was performed manually in the built-in browser at desktop "
        "and 375px mobile widths; there is no automated UI test suite.",
    ]:
        w(f"- {line}")
    w("")

    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")

    print(f"Wrote {os.path.relpath(OUT, PROJECT_ROOT)}")
    print(f"  {suite_total} tests, {suite_pass} passed, {suite_fail} failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
