"""Public openings snapshot: public fields only, honest checked date."""
from __future__ import annotations
EXCLUDE = {"closed","discarded","applied","skipped","posting_closed"}
def snapshot(jobs, generated):
    rows=[]
    for j in jobs or []:
        if (j.get("status") or "") in EXCLUDE or j.get("ring") not in (1,2,3):
            continue
        rows.append({k:j.get(k) for k in ("title","company","location","date_posted","apply_url")}|{"checked":j.get("checked_at") or "not recorded"})
    return {"count":len(rows),"generated":generated,"openings":rows}
