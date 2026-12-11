"""Drop-in UI snippets for the UI integrator: dark mode + readiness.

The existing UI styles through CSS variables (--bg, --card, --ink,
--muted, --line, --accent, --accent2, --warn, --bad, --chip), so dark
mode is a variable swap. Modes: Light / Dark / System. System follows
``prefers-color-scheme``; an explicit choice sets ``data-theme`` on
``<html>`` and persists in localStorage under ``jaw-theme``.
"""
from __future__ import annotations

import html

DARK_MODE_CSS = """
/* Dark mode: variable swap, works with the existing stylesheet. */
:root[data-theme="dark"]{
  --bg:#101418;--card:#171d23;--ink:#e6edf3;--muted:#9aa7b4;
  --line:#2a333d;--accent:#4ade80;--accent2:#22c55e;
  --warn:#fbbf24;--bad:#f87171;--chip:#222b34;color-scheme:dark}
@media (prefers-color-scheme:dark){
  :root:not([data-theme="light"]){
    --bg:#101418;--card:#171d23;--ink:#e6edf3;--muted:#9aa7b4;
    --line:#2a333d;--accent:#4ade80;--accent2:#22c55e;
    --warn:#fbbf24;--bad:#f87171;--chip:#222b34;color-scheme:dark}}
:root[data-theme="dark"] .chip.good,
:root:not([data-theme="light"]) .chip.good{background:#14532d}
:root[data-theme="dark"] .chip.warn{background:#451a03}
:root[data-theme="dark"] .chip.bad,
:root[data-theme="dark"] .notice.err{background:#450a0a}
:root[data-theme="dark"] .notice.ok{background:#052e16}
.theme-toggle{display:inline-flex;gap:4px;align-items:center}
.theme-toggle button{background:var(--card);color:var(--ink);
  border:1px solid var(--line);border-radius:999px;padding:4px 10px;
  font-size:13px;cursor:pointer}
.theme-toggle button[aria-pressed="true"]{background:var(--accent);
  color:#fff;border-color:var(--accent)}
.readiness{border:1px solid var(--line);border-radius:10px;
  padding:10px 14px;margin:0 0 12px;background:var(--card)}
.readiness.ok{border-left:6px solid var(--accent2)}
.readiness.warn{border-left:6px solid var(--warn)}
.readiness.blocked{border-left:6px solid var(--bad)}
.readiness ul{margin:6px 0 0;padding-left:18px}
.readiness .meta{color:var(--muted);font-size:13px}
"""

# Apply the saved theme before first paint (put in <head>, before CSS
# paint) to avoid a flash of the wrong theme.
THEME_BOOT_JS = """
<script>(function(){try{var t=localStorage.getItem('jaw-theme');
if(t==='dark'||t==='light'){document.documentElement.dataset.theme=t;}
}catch(e){}})();</script>
"""

THEME_TOGGLE_HTML = """
<span class="theme-toggle" role="group" aria-label="Theme">
  <button type="button" data-theme-choice="light">Light</button>
  <button type="button" data-theme-choice="dark">Dark</button>
  <button type="button" data-theme-choice="system">System</button>
</span>
"""

THEME_TOGGLE_JS = """
<script>(function(){
function current(){try{return localStorage.getItem('jaw-theme')||'system';}
catch(e){return 'system';}}
function apply(choice){
  if(choice==='system'){document.documentElement.removeAttribute('data-theme');}
  else{document.documentElement.dataset.theme=choice;}
  try{localStorage.setItem('jaw-theme',choice);}catch(e){}
  document.querySelectorAll('[data-theme-choice]').forEach(function(b){
    b.setAttribute('aria-pressed',
      String(b.dataset.themeChoice===choice));});
}
document.querySelectorAll('[data-theme-choice]').forEach(function(b){
  b.addEventListener('click',function(){apply(b.dataset.themeChoice);});
});
apply(current());
})();</script>
"""


def readiness_banner(checks):
    """Startup readiness banner HTML from check dicts.

    Each check: {"name", "ok": bool, "detail", "blocking": bool}.
    Status: blocked (a blocking check failed), warn (a non-blocking
    check failed), ok. All text is escaped.
    """
    checks = checks or []
    failed_blocking = [c for c in checks
                       if not c.get("ok") and c.get("blocking")]
    failed = [c for c in checks if not c.get("ok")]
    status = "blocked" if failed_blocking else "warn" if failed else "ok"
    headline = {"ok": "Ready. All startup checks pass.",
                "warn": "Ready with warnings. See below.",
                "blocked": "Not ready. Fix the blocking items below; "
                           "changes stay refused until then."}[status]
    items = "".join(
        "<li>{mark} <strong>{name}</strong> "
        "<span class=\"meta\">{detail}</span></li>".format(
            mark="✓" if c.get("ok") else "✗",
            name=html.escape(str(c.get("name") or "check")),
            detail=html.escape(str(c.get("detail") or "")))
        for c in checks)
    return (f'<section class="readiness {status}" role="status">'
            f"<strong>{html.escape(headline)}</strong>"
            f"<ul>{items}</ul></section>")


def readiness_checks(state_ok=True, user_token_present=False,
                     profile_present=False, master_resume_present=False,
                     llm_statuses=None):
    """Standard readiness checks for the banner (booleans only)."""
    checks = [
        {"name": "State store", "ok": bool(state_ok), "blocking": True,
         "detail": "SQLite state is readable" if state_ok
         else "state store could not be opened"},
        {"name": "User token", "ok": bool(user_token_present),
         "blocking": True,
         "detail": "set; approvals can be made by the user"
         if user_token_present else
         "not set; every change is refused until it is set"},
        {"name": "Profile", "ok": bool(profile_present), "blocking": False,
         "detail": "saved" if profile_present
         else "not saved yet; add target roles and skills"},
        {"name": "Master resume", "ok": bool(master_resume_present),
         "blocking": False,
         "detail": "saved" if master_resume_present
         else "not saved yet; tailoring needs it"},
    ]
    for row in llm_statuses or []:
        checks.append({
            "name": f"LLM: {row.get('provider')}",
            "ok": bool(row.get("configured")), "blocking": False,
            "detail": "configured via environment"
            if row.get("configured") else
            "not configured (optional; agent-driven mode needs no key)"})
    return checks
