"""Email applications: draft builder plus token-gated SMTP send.

Building a draft never sends anything. Sending requires all of:

- the draft marked approved by the user, with an approval timestamp;
- a presented user token matching the stored token hash;
- a valid recipient and existing attachment files.

SMTP credentials are supplied by the caller at send time and are never
stored by this module. Tests inject a mock SMTP factory; nothing here
contacts a network on its own.
"""

from __future__ import annotations

import mimetypes
import re
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path

from .consent import verify_token

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ALLOWED_ATTACHMENT_SUFFIXES = {".pdf", ".docx", ".doc", ".txt", ".md"}

def _writing_pass(text, kind="prose", master=None):
    """Mandatory humanizer plus unslop pass. U+2014 count ends at zero."""
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:  # package root not on sys.path yet
        import sys
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master)



class EmailSendRefused(RuntimeError):
    pass


@dataclass
class EmailDraft:
    to: str
    subject: str
    body: str
    sender_name: str = ""
    sender_email: str = ""
    attachments: list[str] = field(default_factory=list)
    job_id: object = None
    approved_by_user: bool = False
    approved_at: str | None = None
    requires_user_approval: bool = True

    def to_dict(self) -> dict:
        return {
            "to": self.to, "subject": self.subject, "body": self.body,
            "sender_name": self.sender_name,
            "sender_email": self.sender_email,
            "attachments": list(self.attachments), "job_id": self.job_id,
            "approved_by_user": self.approved_by_user,
            "approved_at": self.approved_at,
            "requires_user_approval": self.requires_user_approval,
        }


def build_email_draft(job: dict, profile: dict, packet_files=None,
                      cover_letter_text=None, recipient=None) -> EmailDraft:
    """Build (never send) an application email draft from supplied facts.

    Only facts passed in are used; missing pieces stay visibly missing
    rather than being invented.
    """
    job = job or {}
    profile = profile or {}
    packet_files = packet_files or {}
    to = recipient or job.get("apply_email") or job.get("email") or ""
    if not _EMAIL_RE.match(str(to)):
        raise ValueError(f"recipient is not a valid email address: {to!r}")
    title = job.get("title") or "the advertised role"
    company = job.get("company") or "your company"
    name = profile.get("full_name") or " ".join(
        p for p in (profile.get("first_name"), profile.get("last_name")) if p)
    attachments = [str(p) for p in packet_files.values() if p]
    for path in attachments:
        if Path(path).suffix.casefold() not in _ALLOWED_ATTACHMENT_SUFFIXES:
            raise ValueError(f"attachment type not allowed: {path!r}")

    if cover_letter_text:
        body = str(cover_letter_text).strip()
    else:
        lines = [
            f"Dear {company} hiring team,",
            "",
            f"I am applying for the {title} role at {company}.",
        ]
        if profile.get("summary"):
            lines += ["", str(profile["summary"]).strip()]
        if attachments:
            lines += ["", "My CV is attached. I would welcome the "
                          "chance to discuss the role."]
        lines += ["", "Kind regards,", name or "[your name]"]
        if profile.get("email"):
            lines.append(str(profile["email"]))
        if profile.get("phone"):
            lines.append(str(profile["phone"]))
        body = "\n".join(lines)

    subject = f"Application for {title}" + (f": {name}" if name else "")
    return EmailDraft(
        to=str(to),
        subject=_writing_pass(subject, kind="ui")["text"],
        body=_writing_pass(body, kind="prose")["text"], sender_name=name,
        sender_email=str(profile.get("email") or ""),
        attachments=attachments, job_id=job.get("id", job.get("job_id")),
    )


@dataclass
class SmtpConfig:
    host: str
    port: int = 587
    use_starttls: bool = True
    use_ssl: bool = False
    username: str | None = None
    timeout: float = 30.0


def _default_smtp_factory(config: SmtpConfig):
    if config.use_ssl:
        return smtplib.SMTP_SSL(config.host, config.port,
                                timeout=config.timeout)
    return smtplib.SMTP(config.host, config.port, timeout=config.timeout)


def send_email_draft(draft: EmailDraft, config: SmtpConfig, *,
                     user_token=None, expected_token_hash=None,
                     smtp_password=None, smtp_factory=None) -> dict:
    """Send an approved draft. Refuses without user approval + token.

    ``smtp_factory`` is injectable so tests use a mock; production uses
    smtplib. The password, if any, is used for this send only.
    """
    if not draft.approved_by_user or not draft.approved_at:
        raise EmailSendRefused(
            "draft is not approved by the user (approval + timestamp "
            "required); drafts are never sent silently")
    if not verify_token(user_token, expected_token_hash):
        raise EmailSendRefused("user token missing or invalid")
    if not _EMAIL_RE.match(draft.to or ""):
        raise EmailSendRefused(f"invalid recipient: {draft.to!r}")
    # Submission gate: humanizer plus unslop evidence, U+2014 zero.
    gate = _writing_pass(draft.subject + "\n" + draft.body, kind="prose")
    if not gate["passed"] or chr(0x2014) in draft.subject + draft.body:
        raise EmailSendRefused(
            "writing gate failed: U+2014 present in subject or body; "
            "rewrite with a period, comma, colon, or plain hyphen")
    for path in draft.attachments:
        if not Path(path).is_file():
            raise EmailSendRefused(f"attachment not found: {path!r}")

    message = EmailMessage()
    message["To"] = draft.to
    message["Subject"] = draft.subject
    if draft.sender_email:
        message["From"] = (f"{draft.sender_name} <{draft.sender_email}>"
                           if draft.sender_name else draft.sender_email)
    message.set_content(draft.body)
    for path in draft.attachments:
        data = Path(path).read_bytes()
        ctype, _ = mimetypes.guess_type(path)
        maintype, _, subtype = (ctype or "application/octet-stream").partition("/")
        message.add_attachment(data, maintype=maintype, subtype=subtype,
                               filename=Path(path).name)

    factory = smtp_factory or _default_smtp_factory
    server = factory(config)
    try:
        if config.use_starttls and not config.use_ssl:
            server.starttls()
        if config.username:
            server.login(config.username, smtp_password or "")
        server.send_message(message)
    finally:
        try:
            server.quit()
        except Exception:
            pass
    return {"outcome": "email_sent", "to": draft.to,
            "subject": draft.subject, "job_id": draft.job_id,
            "approval_basis": "user"}
