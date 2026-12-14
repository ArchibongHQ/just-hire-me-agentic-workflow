"""Grow view: repeated gaps across strong matches, counted honestly.

Clean-room behaviour: aggregate missing proof/skill terms from match
overviews of roles the user actually qualifies for, rank by how many
distinct roles ask for each gap, and suggest practice only as a hint.
A gap means "not found in profile evidence", never "user lacks it".
No model, no network, deterministic.
"""
from __future__ import annotations
from collections import Counter, defaultdict

def grow_gaps(matches, min_fit=65, limit=10):
    """matches: iterable of dicts with fit, missing (list), company/title."""
    counts, examples = Counter(), defaultdict(list)
    considered = 0
    for m in matches or []:
        if (m.get("fit") or 0) < min_fit:
            continue
        considered += 1
        for term in dict.fromkeys(m.get("missing") or []):  # once per role
            counts[term] += 1
            if len(examples[term]) < 3:
                examples[term].append(m.get("company") or m.get("title") or "role")
    rows = [{"gap": t, "roles_asking": n, "examples": examples[t],
             "note": "not found in profile evidence",
             "hint": f"Add real evidence of {t}, or practise it, then update your profile."}
            for t, n in counts.most_common(limit)]
    return {"considered_roles": considered, "min_fit": min_fit, "gaps": rows}
