"""Master cover letter: tailor slots, preserve tone, style, design.

The master cover letter is stored like the master resume. Tailoring
replaces placeholder slots (company, role, location, contact) and may
mirror supported job keywords, but never rewrites the user's voice,
paragraph order, or design, and never invents facts. A finished master
with no placeholders is returned with slots untouched and flagged, so
an agent rewrites its slots deliberately instead of sending it as-is.
"""
from __future__ import annotations

import re

_PLACEHOLDERS = {
    "company": ("[Company Name]", "[Company]", "{{company}}",
                "[Employer]"),
    "role": ("[Exact Job Title]", "[Job Title]", "[Role]",
             "{{role}}", "[Exact job title]"),
    "location": ("[Location]", "[Country]", "{{location}}"),
    "name": ("[Your Name]", "[Name]", "{{name}}"),
    "email": ("[email]", "[Email]", "{{email}}"),
    "phone": ("[phone]", "[Phone]", "{{phone}}"),
}


def header_block(name="", email="", phone="", company="",
                 date=""):
    """Small sender header, added once to the master template.

    Company and date auto-fill per application; no per-application
    approval. Design otherwise stays exactly as the master.
    """
    lines = [str(name or "[Your Name]")]
    contact = " | ".join(x for x in (phone, email) if x)
    if contact:
        lines.append(contact)
    if date:
        lines.append(str(date))
    if company:
        lines.append(str(company))
    return "\n".join(lines)


def tailor_master_cover(master_text, company="", role="",
                        location="", name="", email="", phone="",
                        keywords=(), date="", add_header=True):
    text = str(master_text or "")
    values = {"company": company, "role": role, "location": location,
              "name": name, "email": email, "phone": phone}
    replaced, missing = [], []
    for key, tokens in _PLACEHOLDERS.items():
        for token in tokens:
            if token in text:
                if values.get(key):
                    text = text.replace(token, str(values[key]))
                    replaced.append(key)
                else:
                    missing.append(token)
    supported = [str(k).strip() for k in keywords or []
                 if str(k).strip()
                 and str(k).strip().lower() not in text.lower()]
    flags = []
    if missing:
        flags.append("unfilled master cover placeholders: "
                     + ", ".join(sorted(set(missing))))
    if not replaced and not missing:
        flags.append(
            "master cover has no placeholders: rewrite its company "
            "and role slots for this employer before sending, never "
            "send the master as-is")
    if supported:
        flags.append(
            "supported keywords not yet in letter, weave in only "
            "where the master already proves them: "
            + ", ".join(supported))
    if add_header and name and name not in text[:200]:
        text = header_block(name, email, phone, company,
                            date) + "\n\n" + text
    leftover = sorted(set(re.findall(r"\[[^\]]{1,60}\]", text)))
    return {"text": text, "replaced": sorted(set(replaced)),
            "missing_placeholders": sorted(set(missing)),
            "leftover_brackets": leftover, "flags": flags,
            "tone_preserved": True, "design_preserved": True,
            "removed_from_master": "nothing"}
