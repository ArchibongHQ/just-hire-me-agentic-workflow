"""Eval harness: labelled cases for the gate/scoring contracts.

Cases are small, role-agnostic, and deterministic (fixed clock). Run
``run_evals()`` in CI or before a release; every case must pass. Add a
case whenever a real posting is scored wrong, with the expected band
or verdict recorded from the user's judgement.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .mcp_extras import (TOOL_DEFINITIONS, dispatch, evaluate_lead_quality,
                         extract_lead_intel, score_job_fit)

NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)

_PROFILE = {"skills": ["python", "sql", "dashboards"],
            "target_roles": ["data analyst"],
            "whitelist": ["remote"], "blacklist": ["unpaid"],
            "home_country": "Exampleland", "min_fit": 55}

_LONG_DESC = ("We need a data analyst who writes python and sql daily, "
              "builds dashboards for the operations team, and works "
              "remote with a distributed team. You will own weekly "
              "reporting, investigate metric movements, and present "
              "findings to stakeholders. Experience with experimentation "
              "and cohort analysis is welcome. We offer a clear salary "
              "band, annual review, and a training budget. " * 2)

LABELLED_CASES = [
    {"id": "fit-strong", "kind": "scoring",
     "job": {"id": 1, "title": "Data Analyst", "company": "Acme",
             "description": _LONG_DESC, "location": "Remote",
             "eligibility": "worldwide", "posted_at": "2026-01-14"},
     "profile": _PROFILE, "expect": {"band": "strong", "min_score": 70}},
    {"id": "fit-blacklist-skip", "kind": "scoring",
     "job": {"id": 2, "title": "Data Analyst (unpaid trial)",
             "company": "Acme", "description": _LONG_DESC,
             "eligibility": "worldwide", "posted_at": "2026-01-14"},
     "profile": _PROFILE, "expect": {"band": "skip", "max_score": 0}},
    {"id": "fit-country-restricted", "kind": "scoring",
     "job": {"id": 3, "title": "Data Analyst", "company": "Acme",
             "description": _LONG_DESC + " US citizens only. "
             "No visa sponsorship.",
             "location": "Elsewhere City",
             "eligibility": "country_restricted",
             "posted_at": "2026-01-14"},
     "profile": _PROFILE, "expect": {"band": "skip", "max_score": 34}},
    {"id": "fit-no-match", "kind": "scoring",
     "job": {"id": 4, "title": "Pastry Chef", "company": "Bakery",
             "description": "Bake bread and cakes for a busy kitchen. "
                            "Early shifts, weekend rota, food hygiene "
                            "certificate required. " * 3,
             "location": "Exampleland", "eligibility": "home_country",
             "posted_at": "2026-01-10"},
     "profile": _PROFILE, "expect": {"band_in": ["manual_review", "skip"]}},
    {"id": "quality-clean", "kind": "quality",
     "job": {"id": 5, "title": "Data Analyst", "company": "Acme",
             "description": _LONG_DESC, "url": "https://example.com/j/5",
             "salary_text": "USD 60,000-80,000 per year",
             "posted_at": "2026-01-14"},
     "expect": {"verdict": "good"}},
    {"id": "quality-ghost", "kind": "quality",
     "job": {"id": 6, "title": "Analyst", "description": "Apply now.",
             "posted_at": "2025-10-01"},
     "expect": {"verdict": "poor"}},
    {"id": "quality-scam", "kind": "quality",
     "job": {"id": 7, "title": "Data Entry", "company": "QuickCash",
             "description": ("Earn from home fast. No interview. Buy gift "
                             "card equipment and we reimburse by wire "
                             "transfer. " * 4),
             "url": "https://example.com/j/7",
             "posted_at": "2026-01-14"},
     "expect": {"verdict_in": ["poor", "review"], "has_issue": "scam_signal"}},
    {"id": "intel-salary-remote", "kind": "intel",
     "job": {"id": 8, "title": "Data Analyst", "company": "Acme",
             "description": "Fully remote role. Salary USD 60k-80k per "
                            "year. Visa sponsorship available. Apply by "
                            "2026-02-01."},
     "profile": _PROFILE,
     "expect": {"work_mode": "remote", "salary_min": 60000,
                "salary_max": 80000, "sponsorship": True,
                "deadline": "2026-02-01"}},
    {"id": "intel-missing-stays-none", "kind": "intel",
     "job": {"id": 9, "title": "Analyst", "company": "Acme",
             "description": "A role."},
     "expect": {"salary": None, "deadline": None}},
]


def _check(case, result):
    expect = case["expect"]
    failures = []
    if "band" in expect and result.get("band") != expect["band"]:
        failures.append(f"band {result.get('band')} != {expect['band']}")
    if "band_in" in expect and result.get("band") not in expect["band_in"]:
        failures.append(f"band {result.get('band')} not in "
                        f"{expect['band_in']}")
    if "min_score" in expect and result.get("fit_score", 0) < expect["min_score"]:
        failures.append(f"fit_score {result.get('fit_score')} < "
                        f"{expect['min_score']}")
    if "max_score" in expect and result.get("fit_score", 999) > expect["max_score"]:
        failures.append(f"fit_score {result.get('fit_score')} > "
                        f"{expect['max_score']}")
    if "verdict" in expect and result.get("verdict") != expect["verdict"]:
        failures.append(f"verdict {result.get('verdict')} != "
                        f"{expect['verdict']}")
    if "verdict_in" in expect and result.get("verdict") not in expect["verdict_in"]:
        failures.append(f"verdict {result.get('verdict')} not in "
                        f"{expect['verdict_in']}")
    if "has_issue" in expect and expect["has_issue"] not in \
            [i["code"] for i in result.get("issues", [])]:
        failures.append(f"missing issue {expect['has_issue']}")
    if "work_mode" in expect and result.get("work_mode") != expect["work_mode"]:
        failures.append(f"work_mode {result.get('work_mode')} != "
                        f"{expect['work_mode']}")
    if "salary" in expect and result.get("salary") != expect["salary"]:
        failures.append("salary should stay None when unstated")
    if "salary_min" in expect:
        salary = result.get("salary") or {}
        if salary.get("min") != expect["salary_min"] or \
                salary.get("max") != expect["salary_max"]:
            failures.append(f"salary {salary} != expected range")
    if "sponsorship" in expect and \
            result.get("sponsorship_mentioned") != expect["sponsorship"]:
        failures.append("sponsorship_mentioned mismatch")
    if "deadline" in expect and result.get("deadline") != expect["deadline"]:
        failures.append(f"deadline {result.get('deadline')} != "
                        f"{expect['deadline']}")
    return failures


def run_evals(cases=None, now=NOW):
    """Run labelled cases; returns {passed, failed, results:[...]}."""
    results = []
    for case in cases or LABELLED_CASES:
        if case["kind"] == "scoring":
            result = score_job_fit(case["job"], case.get("profile"), now=now)
        elif case["kind"] == "quality":
            result = evaluate_lead_quality(case["job"],
                                           case.get("profile"), now=now)
        elif case["kind"] == "intel":
            result = extract_lead_intel(case["job"], case.get("profile"))
        else:
            result = {}
        failures = _check(case, result)
        results.append({"id": case["id"], "kind": case["kind"],
                        "passed": not failures, "failures": failures})
    passed = sum(1 for r in results if r["passed"])
    return {"passed": passed, "failed": len(results) - passed,
            "total": len(results), "results": results}


def contract_checks(context=None):
    """Output-contract checks for every extra MCP tool."""
    context = context or {
        "jobs": [{"id": 1, "title": "Data Analyst", "company": "Acme",
                  "description": _LONG_DESC, "ring": "ring1",
                  "status": "pending", "fit_score": 80}],
        "packets": [], "profile": _PROFILE}
    required = {"score_job_fit": ("fit_score", "band", "factors"),
                "evaluate_lead_quality": ("quality_score", "verdict",
                                          "issues"),
                "extract_lead_intel": ("title", "salary", "requirements"),
                "get_pending_approvals": ("counts",),
                "get_tracker_summary": ("total", "by_stage"),
                "ats_fetch": ("status", "jobs")}
    results = []
    for tool in TOOL_DEFINITIONS:
        name = tool["name"]
        args = {"job_id": 1} if name in required and name not in (
            "get_pending_approvals", "get_tracker_summary",
            "ats_fetch") else {}
        if name == "ats_fetch":
            args = {"provider": "greenhouse", "board": "example"}
        try:
            out = dispatch(name, args, context)
            missing = [k for k in required[name] if k not in out]
            results.append({"tool": name, "passed": not missing,
                            "failures": [f"missing {k}" for k in missing]})
        except Exception as exc:
            results.append({"tool": name, "passed": False,
                            "failures": [str(exc)]})
    return {"passed": sum(1 for r in results if r["passed"]),
            "failed": sum(1 for r in results if not r["passed"]),
            "results": results}
