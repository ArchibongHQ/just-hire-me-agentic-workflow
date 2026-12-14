"""Skill evidence weighting: work proof outweighs a skills list. Rules only."""
WEIGHTS={"work":1.0,"project":0.9,"qualification":0.7,"skills_list":0.4}
def skill_score(entries):
    """entries: dicts skill/origin. Returns per-skill max weight + evidence count."""
    out={}
    for e in entries or []:
        s=e.get("skill"); w=WEIGHTS.get(e.get("origin"),0.4)
        cur=out.setdefault(s,{"skill":s,"weight":0,"evidence":0})
        cur["weight"]=max(cur["weight"],w); cur["evidence"]+=1
    return sorted(out.values(),key=lambda r:(-r["weight"],r["skill"] or ""))
def top_shortlist(scored,limit=40):
    return sorted(scored or [],key=lambda r:-(r.get("fit") or 0))[:limit]
