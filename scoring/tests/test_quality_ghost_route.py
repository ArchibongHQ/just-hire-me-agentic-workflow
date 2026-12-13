"""Quality gate, ghost risk, channel and route tests."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scoring import (channel_weight, ghost_risk, primary_path_filter,
                     quality_gate, route_realism, url_dead)

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
LONG_JD = ("We are hiring an engineer to build and ship product with "
            "the team, own outcomes, write documentation and work with "
            "stakeholders across the company every week. " * 4)


def good_job(**overrides):
    job = {"title": "Senior Software Engineer", "company": "Acme",
           "location": "Remote worldwide",
           "job_url": "https://boards.greenhouse.io/acme/jobs/1",
           "source": "greenhouse", "employer_posted_at": "2026-12-10",
           "job_description": LONG_JD, "pay_text": "$140k-$170k",
           "url_status": "alive"}
    job.update(overrides)
    return job


PROFILE = {"target_level": "senior",
           "compensation": {"USD": {"floor": 100000, "target": 130000}}}


def codes(gate, key="hard_reasons"):
    return {r["code"] for r in gate[key]}


class QualityGateTests(unittest.TestCase):
    def test_good_job_passes(self):
        gate = quality_gate(good_job(), PROFILE, NOW)
        self.assertTrue(gate["passed"], gate["hard_reasons"])

    def test_missing_company_title_url(self):
        gate = quality_gate(good_job(company="", title="", job_url=""),
                            PROFILE, NOW)
        self.assertTrue({"missing_company", "missing_title",
                         "missing_url"} <= codes(gate))

    def test_dead_url_from_recorded_check_only(self):
        self.assertTrue(url_dead({"url_status": "dead"}))
        self.assertTrue(url_dead({"http_status": 404}))
        self.assertFalse(url_dead({"http_status": 200}))
        self.assertIsNone(url_dead({}))
        gate = quality_gate(good_job(url_status="dead"), PROFILE, NOW)
        self.assertIn("dead_url", codes(gate))

    def test_stale_and_thin(self):
        gate = quality_gate(good_job(employer_posted_at="2026-10-01",
                                     job_description="short"),
                            PROFILE, NOW)
        self.assertIn("stale_posting", codes(gate))
        # Thin content is a warning since v0.6.0: short legit
        # postings reach review with the flag attached.
        self.assertIn("thin_content", codes(gate, "warnings"))

    def test_red_flags(self):
        jd = LONG_JD + " Please pay a fee and contact us only via WhatsApp."
        gate = quality_gate(good_job(job_description=jd), PROFILE, NOW)
        self.assertIn("red_flag:asks_for_payment", codes(gate))
        self.assertIn("red_flag:off_platform_contact_only", codes(gate))

    def test_seniority_mismatch(self):
        gate = quality_gate(good_job(title="Chief Technology Officer"),
                            {"target_level": "junior"}, NOW)
        self.assertIn("seniority_mismatch", codes(gate))

    def test_unpaid_and_below_floor_reject(self):
        self.assertIn("unpaid_or_bond", codes(quality_gate(
            good_job(pay_text="unpaid"), PROFILE, NOW)))
        self.assertIn("pay_below_floor", codes(quality_gate(
            good_job(pay_text="$50k-$60k"), PROFILE, NOW)))

    def test_rejection_reasons_are_structured(self):
        gate = quality_gate(good_job(company=""), PROFILE, NOW)
        for reason in gate["rejection_reasons"]:
            self.assertEqual(set(reason), {"code", "severity", "detail"})

    def test_primary_path_filter_splits_duplicates_and_stale(self):
        jobs = [good_job(), good_job(),
                good_job(job_url="https://x.example/2",
                         employer_posted_at="2026-09-01")]
        result = primary_path_filter(jobs, PROFILE, NOW)
        self.assertEqual(len(result["primary"]), 1)
        self.assertEqual(len(result["filtered"]), 2)
        filtered_codes = [{r["code"] for r in e["gate"]["hard_reasons"]}
                          for e in result["filtered"]]
        self.assertTrue(any("duplicate" in c for c in filtered_codes))
        self.assertTrue(any("stale_posting" in c for c in filtered_codes))


class GhostTests(unittest.TestCase):
    def test_fresh_employer_posting_low_risk(self):
        ghost = ghost_risk(good_job(), NOW)
        self.assertEqual(ghost["band"], "low")
        self.assertFalse(ghost["flagged"])

    def test_evergreen_reposted_aggregator_high_risk(self):
        job = good_job(
            company="", source="indeed",
            job_url="https://indeed.example/job/1",
            employer_posted_at="2026-10-01", repost_count=3,
            pay_text="competitive",
            job_description="Join our talent pool for future "
                            "opportunities. Always hiring.")
        ghost = ghost_risk(job, NOW)
        self.assertEqual(ghost["band"], "high")
        self.assertTrue(ghost["flagged"])
        signal_codes = {s["code"] for s in ghost["signals"]}
        self.assertTrue({"evergreen_language", "reposted",
                         "missing_company", "aggregator_only"}
                        <= signal_codes)


class ChannelTests(unittest.TestCase):
    def test_classification_and_weights(self):
        self.assertEqual(channel_weight(good_job())["channel"],
                         "employer_ats")
        self.assertGreater(channel_weight(good_job())["weight"],
                           channel_weight(
                               {"source": "indeed"})["weight"])

    def test_override_clamped(self):
        result = channel_weight(good_job(),
                                overrides={"employer_ats": 250})
        self.assertEqual(result["weight"], 100.0)
        self.assertEqual(result["source"], "profile_override")


class RouteTests(unittest.TestCase):
    def test_worldwide_scores_high(self):
        route = route_realism(good_job(), {})
        self.assertGreaterEqual(route["score"], 90)
        self.assertFalse(route["blocked"])

    def test_country_restricted_blocks_without_match(self):
        job = good_job(location="Elsewhere", eligibility="country_restricted",
                       job_description=LONG_JD + " US citizens only.")
        route = route_realism(job, {"home_country": "Exampleland"})
        self.assertTrue(route["blocked"])
        self.assertEqual(route["score"], 0.0)

    def test_profile_place_match(self):
        job = good_job(location="Example City, Exampleland")
        route = route_realism(job, {"home_country": "Exampleland"})
        self.assertEqual(route["matched_place"], "exampleland")
        self.assertGreaterEqual(route["score"], 90)

    def test_remote_only_blocks_onsite(self):
        job = good_job(location="Example City", work_mode="onsite")
        route = route_realism(job, {"remote_only": True})
        self.assertTrue(route["blocked"])

    def test_unclear_is_cautious_not_assumed(self):
        job = good_job(location="", job_description=LONG_JD)
        route = route_realism(job, {})
        self.assertEqual(route["score"], 50.0)


if __name__ == "__main__":
    unittest.main()
