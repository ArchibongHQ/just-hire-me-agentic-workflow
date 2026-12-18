"""Supply and safety phases 0-2. Offline, invented fixtures only."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from discovery import ats, ats_selected, registry, safety, scan_history, seeds  # noqa: E402
from discovery.reach import ats_api_url  # noqa: E402
from pipeline import checklist_checks as cc  # noqa: E402
from pipeline import proof_ledger as ledger  # noqa: E402
from scoring.fit import fit_breakdown  # noqa: E402

SELECTED = ("bamboohr", "jazzhr", "teamtailor", "pinpoint", "rippling",
            "icims", "successfactors", "oracle_hcm", "adp", "phenom",
            "eightfold")


class SelectedAdaptersTest(unittest.TestCase):
    def test_all_selected_registered_and_seedable(self):
        for source_id in SELECTED:
            definition = registry.get_source(source_id)
            self.assertEqual(definition.family, "official", source_id)
            self.assertIn(source_id, registry.ATS_SOURCE_IDS)
            self.assertIn(source_id, seeds.REQUIRED_KEYS)
            self.assertEqual(
                registry.validate_adapter(source_id, ats_selected), [])

    def test_bamboohr_list(self):
        url = ats_selected.build_url(
            "bamboohr", {"company_slug": "acme"})
        self.assertEqual(url, "https://acme.bamboohr.com/careers/list")
        jobs = ats_selected.parse("bamboohr", {"result": [{
            "id": 7, "jobOpeningName": " Product Manager ",
            "departmentLabel": "Product",
            "employmentStatusLabel": "Full-Time",
            "location": {"city": "Lagos", "state": "LA"},
            "isRemote": True}]}, company="Acme", company_slug="acme")
        self.assertEqual(jobs[0]["title"], "Product Manager")
        self.assertEqual(jobs[0]["job_url"],
                         "https://acme.bamboohr.com/careers/7")
        self.assertIsNone(jobs[0]["date_posted"])

    def test_jazzhr_xml_feed(self):
        xml = ("<jobs><job><id>job_1</id><title>Product Manager</title>"
               "<department>Product</department><city>Remote</city>"
               "<state></state><country>NG</country>"
               "<description><![CDATA[<p>Own roadmap</p>]]></description>"
               "<url>https://acme.applytojob.com/apply/AbC/Product</url>"
               "<type>Full Time</type></job></jobs>")
        jobs = ats_selected.parse(
            "jazzhr", xml, company="Acme", company_slug="acme")
        self.assertEqual(jobs[0]["external_id"], "job_1")
        self.assertIn("Own roadmap", jobs[0]["description"])

    def test_teamtailor_json_feed(self):
        jobs = ats_selected.parse("teamtailor", {"items": [{
            "id": "9", "title": "Product Manager",
            "url": "https://acme.teamtailor.com/jobs/9-pm",
            "content_html": "<p>Roadmap</p>",
            "date_published": "2026-12-01T09:00:00Z",
            "_jobposting": {"jobLocation": {"address": {
                "addressLocality": "Remote", "addressCountry": "NG"}},
                "employmentType": "FULL_TIME"}}]},
            company="Acme", company_slug="acme")
        self.assertEqual(jobs[0]["date_posted"],
                         "2026-12-01T09:00:00+00:00")
        self.assertEqual(jobs[0]["location"], "Remote, NG")

    def test_pinpoint_postings(self):
        jobs = ats_selected.parse("pinpoint", {"data": [{
            "id": "p1", "title": "Product Manager",
            "url": "https://acme.pinpointhq.com/postings/p1",
            "description": "<p>Roadmap</p>",
            "location": {"city": "Lagos", "province": "Lagos"},
            "workplace_type": "remote",
            "employment_type": "full_time",
            "job": {"department": {"name": "Product"}}}]},
            company="Acme", company_slug="acme")
        self.assertEqual(jobs[0]["workplace_type"], "remote")
        self.assertEqual(jobs[0]["department"], "Product")

    def test_rippling_board(self):
        url = ats_selected.build_url("rippling", {"board_slug": "acme"})
        self.assertIn("api.rippling.com/platform/api/ats/v2/board/acme",
                      url)
        jobs = ats_selected.parse("rippling", {"items": [{
            "id": "u1", "name": "Product Manager",
            "url": "https://ats.rippling.com/acme/jobs/u1",
            "department": {"name": "Product"},
            "locations": [{"name": "Remote, NG"}]}]},
            company="Acme", board_slug="acme")
        self.assertEqual(jobs[0]["title"], "Product Manager")
        self.assertEqual(jobs[0]["location"], "Remote, NG")

    def test_icims_iframe_list(self):
        html = ('<a href="/jobs/123/product-manager/job">'
                '<span>Product Manager</span></a>'
                '<a href="/jobs/124/designer/job">Designer</a>')
        jobs = ats_selected.parse(
            "icims", html, company="Acme", portal="careers-acme")
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["external_id"], "123")
        self.assertEqual(
            jobs[0]["job_url"],
            "https://careers-acme.icims.com/jobs/123/product-manager/job")

    def test_successfactors_feed(self):
        xml = ('<rss xmlns:g="http://base.google.com/ns/1.0"><channel>'
               '<item><title>Product Manager (Lagos, NG)</title>'
               '<link>https://jobs.acme.example/job/55/</link>'
               '<description>Own roadmap</description>'
               '<g:id>55</g:id><g:employer>Acme</g:employer>'
               '<g:location>Lagos, NG</g:location>'
               '<g:job_function>Product</g:job_function>'
               '</item></channel></rss>')
        jobs = ats_selected.parse(
            "successfactors", xml, company="Acme",
            host="jobs.acme.example")
        self.assertEqual(jobs[0]["title"], "Product Manager")
        self.assertEqual(jobs[0]["external_id"], "55")
        self.assertIsNone(jobs[0]["date_posted"])

    def test_oracle_hcm_list(self):
        url = ats_selected.build_url("oracle_hcm", {
            "host": "acme.fa.us2.oraclecloud.com",
            "site_number": "CX_1"})
        self.assertIn("recruitingCEJobRequisitions", url)
        self.assertIn("siteNumber=CX_1", url)
        jobs = ats_selected.parse("oracle_hcm", {"items": [{
            "requisitionList": [{
                "Id": "900", "Title": "Product Manager",
                "PrimaryLocation": "Lagos, NG",
                "PostedDate": "2026-12-02",
                "ShortDescriptionStr": "Own roadmap",
                "EmployerName": "Acme"}]}]},
            company="Acme", host="acme.fa.us2.oraclecloud.com",
            site_number="CX_1")
        self.assertIn("/sites/CX_1/job/900", jobs[0]["job_url"])
        self.assertEqual(jobs[0]["date_source"], "posted_date")

    def test_adp_requisitions(self):
        url = ats_selected.build_url("adp", {
            "cid": "abc-123", "cc_id": "19000101_000001"})
        self.assertIn("job-requisitions?cid=abc-123", url)
        jobs = ats_selected.parse("adp", {"jobRequisitions": [{
            "itemID": "920_1", "requisitionTitle": "Product Manager",
            "postingDate": "2026-12-03T00:00:00Z",
            "requisitionLocations": [{"nameCode": {
                "shortName": "Lagos"}}]}]},
            company="Acme", cid="abc-123", cc_id="19000101_000001")
        self.assertEqual(jobs[0]["external_id"], "920_1")
        self.assertEqual(jobs[0]["location"], "Lagos")

    def test_phenom_widgets(self):
        url, body = ats_selected.build_request(
            "phenom", {"host": "jobs.acme.example"})
        self.assertEqual(url, "https://jobs.acme.example/widgets")
        self.assertEqual(body["ddoKey"], "refineSearch")
        jobs = ats_selected.parse("phenom", {"refineSearch": {"data": {
            "jobs": [{"jobId": "77", "title": "Product Manager",
                      "location": "Lagos, NG",
                      "postedDate": "2026-12-04",
                      "descriptionTeaser": "Own roadmap"}]}}},
            company="Acme", host="jobs.acme.example")
        self.assertEqual(jobs[0]["job_url"],
                         "https://jobs.acme.example/us/en/job/77")

    def test_eightfold_search(self):
        url = ats_selected.build_url("eightfold", {
            "host": "acme.eightfold.ai", "domain": "acme.example"})
        self.assertIn("/api/pcsx/search?", url)
        self.assertIn("domain=acme.example", url)
        jobs = ats_selected.parse("eightfold", {"data": {"positions": [{
            "id": 42, "name": "Product Manager",
            "locations": ["Lagos, NG"], "department": "Product",
            "postedTs": 1764806400, "workLocationOption": "remote",
            "positionUrl": "/careers/job/42"}]}},
            company="Acme", host="acme.eightfold.ai",
            domain="acme.example")
        self.assertEqual(jobs[0]["workplace_type"], "remote")
        self.assertEqual(jobs[0]["job_url"],
                         "https://acme.eightfold.ai/careers/job/42")

    def test_host_and_slug_guards(self):
        for source_id, config in (
                ("bamboohr", {"company_slug": "evil.example/x"}),
                ("oracle_hcm", {"host": "127.0.0.1",
                                "site_number": "CX_1"}),
                ("phenom", {"host": "user:pass@jobs.acme.example"}),
                ("eightfold", {"host": "localhost",
                               "domain": "acme.example"})):
            with self.assertRaises(ValueError, msg=source_id):
                ats_selected.build_request(source_id, config)

    def test_ats_dispatch_delegates_selected(self):
        jobs = ats.parse("pinpoint", {"data": []}, company="Acme",
                         company_slug="acme")
        self.assertEqual(jobs, [])
        self.assertIn("pinpoint", ats.ATS_SOURCE_IDS)


class SafetyTest(unittest.TestCase):
    EXISTING = [{"id": 1, "company": "Acme", "title": "Product Manager",
                 "location": "Lagos", "source": "ats:pinpoint",
                 "external_id": "p1",
                 "canonical_url": "https://acme.example/jobs/1",
                 "status": "applied"}]

    def test_dedup_precheck_layers(self):
        by_url = safety.dedup_precheck(
            {"company": "Acme", "title": "Other",
             "canonical_url": "https://acme.example/jobs/1?utm_source=x"},
            self.EXISTING)
        self.assertEqual(by_url["verdict"], "duplicate")
        self.assertEqual(by_url["layer"], "canonical_url")
        by_id = safety.dedup_precheck(
            {"company": "Acme", "title": "Other", "source": "ats:pinpoint",
             "external_id": "p1"}, self.EXISTING)
        self.assertEqual(by_id["layer"], "source_external_id")
        by_place = safety.dedup_precheck(
            {"company": "acme", "title": "product manager",
             "location": "Lagos"}, self.EXISTING)
        self.assertEqual(by_place["verdict"], "duplicate")
        possible = safety.dedup_precheck(
            {"company": "Acme", "title": "Product Manager",
             "location": "Abuja"}, self.EXISTING)
        self.assertEqual(possible["verdict"], "possible")
        self.assertTrue(possible["repost"]["flagged"])
        fresh = safety.dedup_precheck(
            {"company": "Beta", "title": "Designer"}, self.EXISTING)
        self.assertEqual(fresh["verdict"], "new")

    def test_repost_flag_never_gates(self):
        flag = safety.repost_flag(
            {"company": "Acme", "title": "Product Manager",
             "external_id": "p2", "date_posted": "2026-12-10T00:00:00Z"},
            [{**self.EXISTING[0],
              "date_posted": "2026-11-01T00:00:00Z"}])
        self.assertTrue(flag["flagged"])
        self.assertFalse(flag["gate"])
        self.assertIn("different posting id", flag["reasons"][0])

    def test_liveness_ladder_unknown_never_closes(self):
        job = {"id": 5, "apply_url": "https://acme.bamboohr.com/careers/7"}
        self.assertEqual(
            ats_api_url(job["apply_url"]),
            "https://acme.bamboohr.com/careers/7/detail")
        closed = safety.liveness_check(
            job, fetcher=lambda url: {"status": 404, "text": ""})
        self.assertEqual(closed["verdict"], "closed")
        self.assertEqual(closed["rung"], "ats_record")
        unknown = safety.liveness_check(
            job, fetcher=lambda url: {"status": 403, "text": "wall"})
        self.assertEqual(unknown["verdict"], "unknown")
        self.assertFalse(unknown["closes_role"])
        recorded = safety.liveness_check(
            {**job, "closed_at": "2026-12-01T00:00:00Z",
             "closed_evidence": "missing in two sweeps"},
            fetcher=lambda url: {"status": 200, "text": "Apply"})
        self.assertEqual(recorded["rung"], "recorded_evidence")
        self.assertEqual(recorded["verdict"], "closed")


class ScanHistoryTest(unittest.TestCase):
    def test_history_diff_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.jsonl"
            history = scan_history.ScanHistory(path)
            first = history.record(
                "pinpoint:acme", source_id="pinpoint", ok=True,
                job_ids=["a", "b"], at="2026-12-17T09:00:00Z")
            self.assertEqual(first["new_count"], 2)
            second = history.record(
                "pinpoint:acme", source_id="pinpoint", ok=True,
                job_ids=["b", "c"], duplicates=1,
                at="2026-12-18T09:00:00Z")
            self.assertEqual(second["new_ids"], ["c"])
            self.assertEqual(second["gone_ids"], ["a"])
            history.record("pinpoint:acme", source_id="pinpoint",
                           ok=False, error_kind="http_403",
                           at="2026-12-18T10:00:00Z")
            reloaded = scan_history.ScanHistory(path)
            summary = reloaded.summary()
            self.assertEqual(summary["runs"], 3)
            self.assertEqual(summary["degraded_instances"],
                             ["pinpoint:acme"])


class CvFactAndWeightTest(unittest.TestCase):
    MASTER = ("Ada Lovelace\nSummary\nProduct Manager with 5 years.\n"
              "Experience\nProduct Manager, Acme, 2021 to 2026.\n"
              "Grew activation by 20 percent.\nEducation\nBSc, Example.")

    def test_invented_number_and_title_hard_fail(self):
        tailored = self.MASTER + "\nSenior Product Manager. Grew revenue 40 percent."
        result = cc.cv_fact_check(self.MASTER, tailored)
        self.assertFalse(result["passed"])
        self.assertIn("40", result["invented_numbers"])
        self.assertIn("senior", result["inflated_titles"])

    def test_truthful_tailoring_passes(self):
        tailored = self.MASTER + "\nRoadmap ownership for activation."
        self.assertTrue(cc.cv_fact_check(self.MASTER, tailored)["passed"])

    def test_requirement_weight_provenance(self):
        reqs = ledger.extract_requirements({"description":
            "You must have shipped a payments product.\n"
            "Experience with roadmaps is required for this role.\n"
            "A design background is a nice to have bonus."})
        weights = {r["weight"] for r in reqs}
        self.assertIn(3, weights)
        self.assertIn(1, weights)
        for req in reqs:
            self.assertTrue(req["weight_source"])
            self.assertTrue(req["weight_reason"])

    def test_fit_weight_provenance(self):
        fit = fit_breakdown(
            {"role_match": {"score": 100, "reasons": []}},
            config={"weights": {"role_match": 0.5}})
        entry = fit["components"]["role_match"]
        self.assertEqual(entry["weight_source"], "user_config")
        self.assertEqual(entry["base_weight"], 0.5)
        self.assertTrue(entry["renormalised"])


class CleanRoomGuardTest(unittest.TestCase):
    def test_clean_room_note_and_no_registry_data(self):
        note = (ROOT / "docs" / "CLEAN-ROOM.md").read_text(
            encoding="utf-8")
        self.assertIn("behaviour only", note)
        self.assertIn("No third-party code", note)
        self.assertIn("No third-party registry data", note)
        for name in ("discovery/ats_selected.py", "discovery/safety.py",
                     "discovery/scan_history.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotIn(chr(0x2014), text, name)


if __name__ == "__main__":
    unittest.main()
