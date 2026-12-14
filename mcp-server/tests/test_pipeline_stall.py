"""Pipeline stall fixes at board level (v0.6.8).

Absence knockout notes must not block, auto-approve dedupes the
same company and title, unhealable ready roles wait without a
dispatch record or agent, passing roles still dispatch, and ready
counts exclude discarded packets.
"""

import unittest

from test_addendum import AddendumCase
from test_server import USER, hours_ago


class StallCase(AddendumCase):
    def save_custom(self, company, title, url, description=None,
                    fit=95):
        saved = self.ok("save_discovered_jobs", {"jobs": [{
            "title": title, "company": company, "url": url,
            "posted_at": hours_ago(2),
            "description": description or (
                "Worldwide remote. Product management, roadmap, "
                "sql, analytics, a/b testing, stakeholders, "
                "backlog."),
            "fit_score": fit}]})
        return saved["saved"][0]["id"]

    def ready_packet(self, job_id):
        self.ok("approve_all_roles", USER)
        packet = self.ok("prepare_packet", {"job_id": job_id})
        self.ok("decide_packet", {
            "packet_id": packet["packet_id"],
            "decision": "approved", **USER})
        return packet["packet_id"]


class KnockoutChecklistTest(StallCase):
    def test_absence_notes_do_not_block_checklist(self):
        job_id = self.save_job()
        self.ready_packet(job_id)
        self.ok("update_tracker_row", {
            "job_id": job_id,
            "fields": {"knockout_questions": [
                "No sponsorship wording shown",
                "No work authorisation wording shown",
                "No job description wording shown"]}})
        result = self.ok("submit_all_ready")
        outcomes = {r["job_id"]: r["outcome"]
                    for r in result["results"]}
        self.assertEqual(outcomes.get(job_id),
                         "runner_not_installed", result)

    def test_real_knockout_waits_without_dispatch(self):
        job_id = self.save_job()
        self.ready_packet(job_id)
        self.ok("update_tracker_row", {
            "job_id": job_id,
            "fields": {"knockout_questions": [
                "Will you now or in the future require "
                "sponsorship?"]}})
        for _ in range(2):
            result = self.ok("submit_all_ready")
            self.assertEqual(result["results"], [], result)
            waiting = {w["job_id"]: w
                       for w in result["waiting"]}
            self.assertIn(job_id, waiting)
            self.assertIn("knockout", waiting[job_id]["reason"])
            report = self.ok("dispatch_report")
            self.assertEqual(
                [r for r in report["records"]
                 if r["job_id"] == job_id], [])


class AutoApproveDedupeTest(StallCase):
    def test_same_company_title_auto_approves_once(self):
        first = self.save_custom(
            "Acme", "Product Manager",
            "https://boards.greenhouse.io/acme/jobs/1")
        second = self.save_custom(
            "Acme", "Product Manager",
            "https://jobs.lever.co/acme/2")
        self.ok("set_automatic_applications", {
            "settings": {"enabled": True, "fit_threshold": 76,
                         "rings": ["ring1", "ring2", "ring3"],
                         "allowed_eligibility": [
                             "nigeria", "emea_africa", "worldwide",
                             "relocation_sponsorship"],
                         "daily_limit": 20}, **USER})
        drive = self.ok("drive_workflow")
        approved = drive["automatic_applications"][
            "auto_approved_job_ids"]
        self.assertEqual(len(approved), 1, drive)
        self.assertIn(approved[0], (first, second))
        skipped = drive["automatic_applications"].get(
            "skipped_duplicates") or []
        self.assertEqual(len(skipped), 1, drive)


class ReadyCountsTest(StallCase):
    def test_discarded_approved_packet_not_counted_ready(self):
        keep_id = self.save_job(company="Keepco")
        gone_id = self.save_job(company="Goneco")
        self.ready_packet(keep_id)
        packet = self.ok("prepare_packet", {"job_id": gone_id})
        self.ok("decide_packet", {
            "packet_id": packet["packet_id"],
            "decision": "approved", **USER})
        self.ok("discard_handoff_role", {
            "job_id": gone_id, "reason": "CAPTCHA challenge"})
        state = self.ok("get_workflow_state")
        ready_jobs = [p["job_id"] for p in state["packets_ready"]]
        self.assertIn(keep_id, ready_jobs)
        self.assertNotIn(gone_id, ready_jobs)


if __name__ == "__main__":
    unittest.main()
