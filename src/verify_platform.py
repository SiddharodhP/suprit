"""
Complete End-to-End Verification Suite for GenomePredict India.

Covers:
  1. Server startup & Playwright Chromium UI across all 6 navigation sections
  2. Read-only integrity verification of core SQLite databases
  3. Variant validation (REF, ALT, coordinates, multiallelic, assembly)
  4. Variant investigation (catalogued, indel normalization, uncatalogued,
     with ClinVar, without ClinVar, unavailable annotations)
  5. Live external genomic API integrations (VEP, ClinVar, gnomAD v4, PubMed)
     + cache verification + API timeout/failure fault isolation
  6. Evidence Analysis, Missing Evidence Discovery & Research Recommendations
  7. Scientific Literature Discovery (filters, abstracts, scopes, citations)
  8. ReportLab PDF Report generation & download verification
  9. Indexed database query latency benchmarks
 10. Regression suites (verify_system API/Errors, test_prioritization, test_ml)

Outputs:
  - results/platform_verification_report.json
  - results/platform_verification_report.md
"""

from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
import zlib
from datetime import datetime, timezone
from typing import Any, Callable
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(PROJECT_ROOT, "src")
API_DIR = os.path.join(SRC_DIR, "api")
PRI_DIR = os.path.join(SRC_DIR, "prioritization")
ML_DIR = os.path.join(SRC_DIR, "ml")
RESULTS_DIR = os.path.join(PROJECT_ROOT, "results")

for p in (PROJECT_ROOT, SRC_DIR, API_DIR, PRI_DIR, ML_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as api_mod  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

PORT = 8052
BASE_URL = f"http://127.0.0.1:{PORT}"

CORE_DBS = {
    "variants.db": os.path.join(PROJECT_ROOT, "dataset", "processed", "variants.db"),
    "annotations.db": os.path.join(PROJECT_ROOT, "dataset", "processed", "annotations.db"),
    "prioritization.db": os.path.join(PROJECT_ROOT, "dataset", "processed", "prioritization.db"),
}

REPORT_JSON = os.path.join(RESULTS_DIR, "platform_verification_report.json")
REPORT_MD = os.path.join(RESULTS_DIR, "platform_verification_report.md")


def snapshot_core_dbs() -> dict[str, dict[str, Any]]:
    snap: dict[str, dict[str, Any]] = {}
    for name, path in CORE_DBS.items():
        st = os.stat(path)
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            tables = [
                r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
            ]
        finally:
            conn.close()
        snap[name] = {
            "size_bytes": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "tables": tables,
        }
    return snap


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Decompress ASCII85 + FlateDecode PDF streams via stdlib."""
    chunks: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, re.S):
        raw = m.group(1).strip(b"\r\n")
        dec = raw
        try:
            a85 = base64.a85decode(raw.split(b"~>", 1)[0], adobe=False, ignorechars=b" \t\r\n")
            dec = zlib.decompress(a85)
        except Exception:
            try:
                dec = zlib.decompress(raw)
            except Exception:
                pass
        for tm in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", dec):
            txt = tm.group(1).replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\")
            chunks.append(txt.decode("latin-1", errors="ignore"))
    chunks.append(pdf_bytes.decode("latin-1", errors="ignore"))
    return " ".join(chunks)


def http_json(method: str, path: str, body: Any = None, timeout: int = 30) -> tuple[int, Any]:
    url = BASE_URL + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, (json.loads(raw) if "json" in ctype else raw)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, raw.decode("utf-8", errors="replace")


class ReportRunner:
    def __init__(self) -> None:
        self.results: list[dict[str, Any]] = []

    def run_case(self, category: str, name: str, expected: str, fn: Callable[[], str]) -> bool:
        t0 = time.perf_counter()
        try:
            actual = fn()
            dt = round((time.perf_counter() - t0) * 1000, 1)
            self.results.append({
                "id": len(self.results) + 1,
                "category": category,
                "test_name": name,
                "expected_result": expected,
                "actual_result": actual,
                "status": "PASS",
                "duration_ms": dt,
                "error_details": None,
            })
            print(f"  [PASS] ({dt:6.1f} ms) {category}: {name} -> {actual}")
            return True
        except Exception as exc:                      # noqa: BLE001
            dt = round((time.perf_counter() - t0) * 1000, 1)
            err = f"{type(exc).__name__}: {exc}"
            self.results.append({
                "id": len(self.results) + 1,
                "category": category,
                "test_name": name,
                "expected_result": expected,
                "actual_result": f"Failed: {err}",
                "status": "FAIL",
                "duration_ms": dt,
                "error_details": err,
            })
            print(f"  [FAIL] ({dt:6.1f} ms) {category}: {name} -> {err}")
            return False


def main() -> int:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    db_before = snapshot_core_dbs()

    srv = make_server("127.0.0.1", PORT, api_mod.app)
    srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
    srv_thread.start()

    rr = ReportRunner()

    try:
        # ------------------------------------------------------------------
        # 1. Server startup & core health
        # ------------------------------------------------------------------
        def t_startup():
            st, d = http_json("GET", "/api/health")
            assert st == 200 and d.get("ready") is True, (st, d)
            st_html, _ = http_json("GET", "/")
            assert st_html == 200
            return f"GET / HTTP 200; /api/health ready=True ({d.get('database_size_bytes'):,} B)"

        rr.run_case("Startup & Health", "Server startup and health readiness", "HTTP 200 with ready=True", t_startup)

        # ------------------------------------------------------------------
        # 2. Validation guardrails (REF, ALT, coords, assembly, multiallelic)
        # ------------------------------------------------------------------
        def t_invalid_inputs():
            cases = [
                ("Non-DNA REF", {"chrom": "1", "pos": 10190, "ref": "Z", "alt": "A"}),
                ("Numeric ALT", {"chrom": "1", "pos": 10190, "ref": "C", "alt": "123"}),
                ("Identical REF==ALT", {"chrom": "1", "pos": 10190, "ref": "A", "alt": "A"}),
                ("Multiallelic ALT comma", {"chrom": "7", "pos": 117665565, "ref": "G", "alt": "A,T"}),
                ("Unsupported GRCh37", {"chrom": "1", "pos": 10190, "ref": "C", "alt": "A", "assembly": "GRCh37"}),
                ("Out-of-bounds pos", {"chrom": "1", "pos": 999999999, "ref": "C", "alt": "A"}),
                ("Unknown contig", {"chrom": "99", "pos": 100, "ref": "C", "alt": "A"}),
            ]
            details = []
            for label, payload in cases:
                st, d = http_json("POST", "/api/investigate/query", payload)
                assert st == 400 and "detail" in d, (label, st, d)
                details.append(f"{label}->400")
            return "; ".join(details)

        rr.run_case("Input Validation", "Reject invalid REF/ALT, multiallelic, out-of-bounds & GRCh37", "All 7 invalid payloads return HTTP 400", t_invalid_inputs)

        # ------------------------------------------------------------------
        # 3. Variant investigation: catalogued + ClinVar + external live
        # ------------------------------------------------------------------
        brca2_payload: dict[str, Any] = {}

        def t_catalogued_clinvar():
            nonlocal brca2_payload
            st, d = http_json("POST", "/api/investigate/query", {
                "chrom": "13", "pos": 32338167, "ref": "C", "alt": "G", "fetch_external": True
            })
            assert st == 200, (st, d)
            brca2_payload = d
            assert d["A_variant_identification"]["indigenomes_match"]["matched"] is True
            assert d["B_gene_information"]["gene_symbol"]["value"] == "BRCA2"
            assert d["C_clinical_evidence"]["clinvar_local"] is not None
            assert len(d["evidence_completeness_report"]["dimensions"]) == 8
            return (
                f"Matched IndiGenomes (VID={d['A_variant_identification']['indigenomes_match']['vid']}), "
                f"Gene=BRCA2, ClinVar={d['C_clinical_evidence']['clinvar_local']['clinical_significance']}"
            )

        rr.run_case("Catalogue & ClinVar", "Catalogued variant with ClinVar evidence (BRCA2 chr13:32338167 C>G)", "IndiGenomes match=True, Gene=BRCA2, ClinVar assertion returned", t_catalogued_clinvar)

        # ------------------------------------------------------------------
        # 4. Variant normalization + catalogue match
        # ------------------------------------------------------------------
        def t_indel_norm():
            st, d = http_json("POST", "/api/investigate/query", {
                "chrom": "chr17", "pos": 43093856, "ref": "CTTT", "alt": "CT", "fetch_external": True
            })
            assert st == 200, (st, d)
            norm = d["normalization"]
            assert norm["was_normalized"] is True and norm["normalized_id"] == "chr17:43093856:CTT>C", norm
            assert d["A_variant_identification"]["indigenomes_match"]["matched"] is True
            dims = {x["key"]: x["availability_state"] for x in d["evidence_completeness_report"]["dimensions"]}
            assert dims["functional_evidence"] == "unsupported", dims
            return f"Normalized {norm['input_id']} -> {norm['normalized_id']}; matched=True; functional_evidence=unsupported"

        rr.run_case("Variant Normalization", "Indel left-alignment/trimming (chr17:43093856 CTTT>CT)", "Normalized to chr17:43093856:CTT>C & matched in IndiGenomes", t_indel_norm)

        # ------------------------------------------------------------------
        # 5. Valid variant NOT in catalogue + live VEP/ClinVar/gnomAD/PubMed
        # ------------------------------------------------------------------
        braf_payload: dict[str, Any] = {}

        def t_uncatalogued_live():
            nonlocal braf_payload
            st, d = http_json("POST", "/api/investigate/query", {
                "chrom": "7", "pos": 140753336, "ref": "A", "alt": "T", "fetch_external": True
            })
            assert st == 200, (st, d)
            braf_payload = d
            assert d["A_variant_identification"]["indigenomes_match"]["matched"] is False
            ext = d["external_services_status"]
            assert ext["ensembl_vep"]["status"] == "ok"
            assert ext["ncbi_clinvar"]["status"] == "ok"
            assert ext["gnomad_v4"]["status"] == "ok"
            assert ext["ncbi_pubmed"]["status"] == "ok"
            assert d["B_gene_information"]["gene_symbol"]["value"] == "BRAF"
            assert len(d["E_population_evidence"]["external_frequencies"]) > 0
            assert len(d["H_scientific_literature"]["articles"]) > 0
            assert d["evidence_completeness_report"]["counts"]["available"] == 7
            return (
                f"IndiGenomes matched=False; 4 live APIs status=ok; "
                f"ClinVar={d['C_clinical_evidence']['clinvar_live']['clinical_significance']}; "
                f"freqs={len(d['E_population_evidence']['external_frequencies'])}; "
                f"pubmed={len(d['H_scientific_literature']['articles'])}"
            )

        rr.run_case("Uncatalogued & Live APIs", "Valid variant absent from catalogue (BRAF chr7:140753336 A>T)", "IndiGenomes matched=False; all 4 external APIs return verified data", t_uncatalogued_live)

        # ------------------------------------------------------------------
        # 6. Variant WITHOUT ClinVar match & unavailable annotation handling
        # ------------------------------------------------------------------
        def t_no_clinvar_missing_ann():
            # Catalogued non-coding/intergenic locus chr1:10190 C>A (no ClinVar match)
            st1, d1 = http_json("POST", "/api/investigate/query", {
                "chrom": "1", "pos": 10190, "ref": "C", "alt": "A", "fetch_external": True
            })
            assert st1 == 200, (st1, d1)
            assert d1["C_clinical_evidence"]["clinvar_local"] is None
            assert d1["C_clinical_evidence"]["clinvar_live"] is None
            assert "not evidence of benignity" in d1["C_clinical_evidence"]["note"].lower()
            dims1 = {x["key"]: x for x in d1["evidence_completeness_report"]["dimensions"]}
            assert dims1["clinvar_match"]["availability_state"] == "unavailable"

            # Offline query on novel locus (fetch_external=False -> not_searched & recommendations generated)
            st2, d2 = http_json("POST", "/api/investigate/query", {
                "chrom": "1", "pos": 555555, "ref": "A", "alt": "G", "fetch_external": False
            })
            assert st2 == 200, (st2, d2)
            assert d2["evidence_completeness_report"]["counts"]["not_searched"] == 8
            rec_titles = " | ".join(r["title"] for r in d2["research_recommendations"])
            assert "ClinVar" in rec_titles and "VEP" in rec_titles
            return (
                f"chr1:10190 ClinVar=unavailable (not benign); "
                f"chr1:555555 offline: 8 not_searched, {len(d2['research_recommendations'])} data-driven recommendations"
            )

        rr.run_case("Missing Evidence & Recommendations", "Variant without ClinVar match & unavailable annotations", "Explicit unavailable/not_searched states; recommendations reflect actual gaps", t_no_clinvar_missing_ann)

        # ------------------------------------------------------------------
        # 7. External API live connectivity probe
        # ------------------------------------------------------------------
        def t_ext_probe():
            st, d = http_json("GET", "/api/external/status?probe=1", timeout=20)
            assert st == 200 and d["probe_performed"] is True
            summary = []
            for r in d["resources"]:
                p = r["live_probe"]
                assert p["reachable"] is True and p["http_status"] == 200, (r["id"], p)
                summary.append(f"{r['id']}:{p['http_status']}({p['latency_ms']}ms)")
            return ", ".join(summary)

        rr.run_case("External APIs", "Live endpoint reachability check (/api/external/status?probe=1)", "All 4 official APIs reachable with HTTP 200", t_ext_probe)

        # ------------------------------------------------------------------
        # 8. External API timeout fault isolation
        # ------------------------------------------------------------------
        def t_timeout_isolation():
            def _timeout(*args, **kwargs):
                raise TimeoutError("Simulated 15s network timeout")

            with patch("external.orchestrator.query_gnomad", side_effect=_timeout):
                st, d = http_json("POST", "/api/investigate/query", {
                    "chrom": "7", "pos": 117665565, "ref": "G", "alt": "A", "fetch_external": True
                })
            assert st == 200, (st, d)
            es = d["external_services_status"]
            assert es["gnomad_v4"]["status"] == "unavailable"
            assert "Simulated 15s network timeout" in es["gnomad_v4"]["error"]
            assert es["ensembl_vep"]["status"] == "ok"
            assert es["ncbi_clinvar"]["status"] == "ok"
            assert es["ncbi_pubmed"]["status"] == "ok"
            return "gnomAD timeout isolated cleanly; VEP, ClinVar, PubMed & IndiGenomes SQLite succeeded"

        rr.run_case("Fault Isolation", "External API timeout does not crash application", "HTTP 200 returned; failed API flagged unavailable while others succeed", t_timeout_isolation)

        # ------------------------------------------------------------------
        # 9. Evidence Analysis endpoint verification
        # ------------------------------------------------------------------
        def t_evidence_analysis():
            st, d = http_json("GET", "/api/evidence/summary")
            assert st == 200
            assert d["gene_stage"]["counts"]["variants_annotated"] == 17125998
            assert d["clinvar_stage"]["matching"]["indigenomes_variants_matched"] == 17063
            assert d["priority_summary"]["counts"]["variants_evaluated"] == 18016257
            return "17,125,998 gene-annotated; 17,063 ClinVar matches; 18,016,257 priority-evaluated"

        rr.run_case("Evidence Analysis", "Evidence summary & annotation metrics match SQLite DBs", "Exact totals reconciled cleanly", t_evidence_analysis)

        # ------------------------------------------------------------------
        # 10. Literature Search endpoint + filters + scope classification
        # ------------------------------------------------------------------
        def t_literature_search():
            st, d = http_json("POST", "/api/literature/search", {
                "gene": "BRAF", "variant": "V600E", "year_from": 2020, "sort": "relevance", "limit": 8
            })
            assert st == 200 and d["status"] == "ok", (st, d)
            arts = d["articles"]
            assert len(arts) > 0 and any(a.get("abstract") for a in arts)
            assert d["counts_by_scope"]["variant_direct"] > 0
            assert "does NOT establish pathogenicity" in d["disclaimer"]

            st_b, d_b = http_json("POST", "/api/literature/search", {
                "gene": "BRCA2", "year_from": 2023, "year_to": 2026, "sort": "pub_date", "limit": 5
            })
            assert st_b == 200 and len(d_b["articles"]) > 0
            assert d_b["counts_by_scope"]["gene_associated"] > 0
            return f"BRAF V600E: {len(arts)} direct variant papers w/ abstracts; BRCA2: {len(d_b['articles'])} gene-associated papers"

        rr.run_case("Literature Search", "PubMed search with gene, variant, year & relevance filters", "Returns real abstracts, scopes, and non-causality disclaimer", t_literature_search)

        # ------------------------------------------------------------------
        # 11. PDF Report Generation contains actual investigation data
        # ------------------------------------------------------------------
        def t_pdf_report():
            assert braf_payload, "Missing BRAF payload"
            req = urllib.request.Request(
                BASE_URL + "/api/investigate/pdf",
                data=json.dumps({
                    "investigation": braf_payload,
                    "investigator": "Platform Verifier",
                    "note": "Automated audit check",
                }).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                assert resp.status == 200 and resp.headers.get("Content-Type") == "application/pdf"
                pdf_bytes = resp.read()
            assert pdf_bytes.startswith(b"%PDF-1.") and pdf_bytes.rstrip().endswith(b"%%EOF")
            txt = extract_pdf_text(pdf_bytes).lower().replace(" ", "")
            for tok in ("genomepredictindia", "chr7:140753336:a>t", "braf", "missense_variant", "pathogenic", "notaclinicaldiagnosis", "platformverifier"):
                assert tok in txt, f"Missing {tok} in PDF"
            return f"Generated {len(pdf_bytes):,} B PDF containing real BRAF results, disclaimer & timestamps"

        rr.run_case("PDF Generation", "ReportLab PDF embeds actual investigation findings", "Valid PDF containing actual variant, VEP, ClinVar, gnomAD, PubMed & disclaimer", t_pdf_report)

        # ------------------------------------------------------------------
        # 12. Database query performance benchmarks
        # ------------------------------------------------------------------
        def t_db_perf():
            queries = [
                ("GET /api/variants?chrom=1&page_size=25", "GET", "/api/variants?chrom=1&page_size=25", None),
                ("GET /api/annotation/variants?gene=BRCA2", "GET", "/api/annotation/variants?gene=BRCA2&page_size=25", None),
                ("GET /api/priority/variants?category=high", "GET", "/api/priority/variants?category=high&page_size=25", None),
                ("GET /api/variant exact lookup", "GET", "/api/variant?chrom=13&pos=32338167&ref=C&alt=G", None),
                ("POST /api/investigate/query offline", "POST", "/api/investigate/query", {"chrom": "13", "pos": 32338167, "ref": "C", "alt": "G", "fetch_external": False}),
            ]
            timings = []
            for label, meth, path, body in queries:
                t0 = time.perf_counter()
                st, _ = http_json(meth, path, body)
                dt = (time.perf_counter() - t0) * 1000
                assert st == 200 and dt < 500.0, f"{label} slow/failed: {st}, {dt:.1f}ms"
                timings.append(f"{label.split('?')[0]}={dt:.1f}ms")
            return "; ".join(timings)

        rr.run_case("Performance", "Indexed SQLite endpoint latency (< 500 ms each)", "All 5 core SQLite queries return HTTP 200 under 500 ms", t_db_perf)

        # ------------------------------------------------------------------
        # 13. Real Headless Chromium (Playwright) UI verification of all 6 sections
        # ------------------------------------------------------------------
        def t_playwright_ui():
            from playwright.sync_api import sync_playwright

            console_errs: list[str] = []
            page_errs: list[str] = []
            dl_dir = os.path.join(RESULTS_DIR, "_pw_tmp_downloads")
            os.makedirs(dl_dir, exist_ok=True)

            with sync_playwright() as p:
                browser = None
                for kwargs in ({"headless": True}, {"channel": "msedge", "headless": True}, {"channel": "chrome", "headless": True}):
                    try:
                        browser = p.chromium.launch(**kwargs)
                        break
                    except Exception:
                        continue
                if browser is None:
                    raise RuntimeError("No Playwright Chromium, Edge, or Chrome browser binary available")
                context = browser.new_context(accept_downloads=True)
                page = context.new_page()
                page.on("console", lambda msg: console_errs.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errs.append(str(err)))

                # A) Dashboard loads cleanly with 0 console errors & shows real dataset info
                page.goto(BASE_URL + "/#/", wait_until="networkidle")
                page.wait_for_selector("#dash-dataset-info .deflist", timeout=10000)
                page.wait_for_selector("#dash-pipeline-status .data-table", timeout=10000)
                dash_txt = page.inner_text("#view-\\/")
                assert "18,016,257" in dash_txt and "Investigate a Variant" in dash_txt
                assert "No variant investigations recorded" in page.inner_text("#dash-recent-investigations")

                # Verify invalid client input on Dashboard form shows #dash-qv-validation error
                page.fill("#dash-chrom", "1")
                page.fill("#dash-pos", "10190")
                page.fill("#dash-ref", "A")
                page.fill("#dash-alt", "A")
                page.click("#dash-qv-submit")
                page.wait_for_selector("#dash-qv-validation:not([hidden])", timeout=5000)
                assert "differ" in page.inner_text("#dash-qv-validation").lower()

                # B) Submit real BRCA2 investigation from Dashboard -> navigates to #/investigate & renders A-H + PDF btn
                page.fill("#dash-chrom", "13")
                page.fill("#dash-pos", "32338167")
                page.fill("#dash-ref", "C")
                page.fill("#dash-alt", "G")
                page.click("#dash-qv-submit")
                page.wait_for_selector("#qv-pdf-btn", timeout=25000)
                inv_txt = page.inner_text("#qv-result")
                assert "Observed in IndiGenomes" in inv_txt and "BRCA2" in inv_txt
                assert "Research Recommendations" in inv_txt and "Evidence Coverage" in inv_txt

                # C) Trigger real PDF download from Completed Investigation page
                with page.expect_download(timeout=15000) as dl_info:
                    page.click("#qv-pdf-btn")
                download = dl_info.value
                assert download.suggested_filename.endswith("_Research_Report.pdf")
                dl_path = os.path.join(dl_dir, download.suggested_filename)
                download.save_as(dl_path)
                assert os.path.getsize(dl_path) > 10000
                os.remove(dl_path)

                # D) Switch to PubMed Literature tab & run search, pin 1st paper
                page.click("#tab-inv-literature")
                page.fill("#lit-gene", "BRAF")
                page.fill("#lit-variant", "V600E")
                page.click("#lit-submit")
                page.wait_for_selector("#lit-tab-list .lit-item", timeout=25000)
                page.click("#lit-tab-list .lit-pin-btn")

                # E) Visit remaining 4 nav sections cleanly
                page.click('a[data-route="/evidence"]')
                page.wait_for_selector("#evidence-body .data-table", timeout=10000)

                page.click('a[data-route="/recommendations"]')
                page.wait_for_selector("#recommendations-body .data-table", timeout=10000)

                page.click('a[data-route="/reports"]')
                page.wait_for_selector("#rep-preview h2", timeout=15000)
                rep_txt = page.inner_text("#rep-preview")
                assert "Scientific Literature Citations" in rep_txt

                page.click('a[data-route="/about"]')
                page.wait_for_selector("#about-body .deflist", timeout=10000)
                assert "IndiGenomes" in page.inner_text("#about-body")

                # F) Return to Dashboard and verify real history & real report now appear!
                page.click('a[data-route="/"]')
                page.wait_for_selector("#dash-recent-investigations .dash-reopen-inv", timeout=5000)
                assert "BRCA2" in page.inner_text("#dash-recent-investigations")
                assert "Variant PDF" in page.inner_text("#dash-recent-reports") or "Research Dossier" in page.inner_text("#dash-recent-reports")

                browser.close()
            try:
                os.rmdir(dl_dir)
            except OSError:
                pass
            assert not console_errs, f"Console errors: {console_errs}"
            assert not page_errs, f"Page errors: {page_errs}"
            return "All 6 nav routes, Dashboard search, BRCA2 PDF download, PubMed tab, Reports citation, History refresh, 0 JS errors"

        rr.run_case("UI & Navigation (Chromium)", "End-to-end Playwright test across all 6 navigation sections", "All 6 sections render, interactive forms & PDF download succeed with 0 JS errors", t_playwright_ui)

        # ------------------------------------------------------------------
        # 14. Existing regression suites (verify_system, test_prioritization, test_ml)
        # ------------------------------------------------------------------
        def t_verify_system():
            import verify_system as vs  # type: ignore
            vs.cases.clear()
            vs.API = BASE_URL
            vs.check_api(True)
            vs.check_errors(True)
            passed = sum(1 for c in vs.cases if c["status"] == "PASS")
            total = len(vs.cases)
            assert passed == total and total == 34, f"verify_system: {passed}/{total}"
            return f"{passed}/{total} legacy API & error checks passed"

        rr.run_case("Regression Suite", "verify_system backend API and error handling (34 checks)", "34/34 checks pass", t_verify_system)

        def t_unit_and_api_suites():
            import test_prioritization as tp  # type: ignore
            import test_ml as tm  # type: ignore
            tp.TEST_API = True
            tm.TEST_API = True
            tp.API_BASE = BASE_URL
            tm.API_BASE = BASE_URL
            loader = unittest.TestLoader()
            suite = unittest.TestSuite([
                loader.loadTestsFromModule(tp),
                loader.loadTestsFromModule(tm),
            ])
            with open(os.devnull, "w", encoding="utf-8") as devnull:
                res = unittest.TextTestRunner(stream=devnull, verbosity=0).run(suite)
            assert res.wasSuccessful(), f"failures={len(res.failures)} errors={len(res.errors)}"
            return f"{res.testsRun}/{res.testsRun} offline + API unit tests passed"

        rr.run_case("Regression Suite", "test_prioritization + test_ml full offline & API suites", "All unit & API tests pass", t_unit_and_api_suites)

        # ------------------------------------------------------------------
        # 15. Verify core SQLite DBs untouched
        # ------------------------------------------------------------------
        def t_db_intact():
            db_after = snapshot_core_dbs()
            for name in CORE_DBS:
                assert db_before[name] == db_after[name], f"{name} changed! {db_before[name]} vs {db_after[name]}"
            return "variants.db, annotations.db, and prioritization.db byte-size, mtime, and schemas strictly unchanged"

        rr.run_case("Database Integrity", "Core IndiGenomes SQLite DBs remain unmodified", "Zero writes or schema changes to core DBs", t_db_intact)

    finally:
        srv.shutdown()

    # Build JSON & Markdown Automated Test Reports
    total = len(rr.results)
    passed = sum(1 for r in rr.results if r["status"] == "PASS")
    failed = total - passed
    generated_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")

    report = {
        "project": "GenomePredict India",
        "generated_at_utc": generated_utc,
        "summary": {"total": total, "passed": passed, "failed": failed},
        "test_cases": rr.results,
    }
    with open(REPORT_JSON, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    md_lines = [
        "# GenomePredict India — Automated Verification Report",
        "",
        f"- **Generated (UTC):** {generated_utc}",
        f"- **Summary:** {passed}/{total} passed ({failed} failed)",
        "",
        "| # | Category | Test Name | Expected Result | Actual Result | Status | Error Details |",
        "|---:|---|---|---|---|---|---|",
    ]
    for r in rr.results:
        act = str(r["actual_result"]).replace("|", "/")
        exp = str(r["expected_result"]).replace("|", "/")
        err = str(r["error_details"] or "—").replace("|", "/")
        md_lines.append(
            f"| {r['id']} | {r['category']} | {r['test_name']} | {exp} | {act} | **{r['status']}** | {err} |"
        )
    with open(REPORT_MD, "w", encoding="utf-8") as fh:
        fh.write("\n".join(md_lines) + "\n")

    print(f"\nAutomated Verification Complete: {passed}/{total} PASSED ({failed} FAILED)")
    print(f"Reports saved:\n  - {REPORT_JSON}\n  - {REPORT_MD}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
