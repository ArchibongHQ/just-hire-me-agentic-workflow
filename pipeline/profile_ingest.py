"""Phase 3 profile ingest: GitHub, portfolio (SSRF guarded), LinkedIn zip.

GitHub profile data is public API data (keyless, 60 requests/hour).
Portfolio crawl fetches only public http(s) pages on the same host,
with DNS resolution checked against private ranges before every
request, redirects refused to private targets, and page/size caps.
LinkedIn ingest reads only the export zip the user supplies and
only their own profile files inside it. Connections and messages
are never read. LinkedIn is never scraped and never applied on.
"""

from __future__ import annotations

import csv
import io
import ipaddress
import re
import socket
import zipfile
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

MAX_PAGES = 5
MAX_PAGE_BYTES = 1024 * 1024
MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_ZIP_ENTRY_BYTES = 10 * 1024 * 1024
_LINKEDIN_FILES = ("profile.csv", "positions.csv", "skills.csv",
                   "education.csv", "projects.csv",
                   "certifications.csv", "languages.csv",
                   "honors.csv", "publications.csv")


class SsrfError(ValueError):
    """The URL is not a safe public target."""


def _default_resolver(host):
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def assert_public_url(url, *, resolver=None):
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https"):
        raise SsrfError(f"refused scheme {parsed.scheme!r}; "
                        "http and https only")
    if parsed.username or parsed.password:
        raise SsrfError("refused URL with embedded credentials")
    host = (parsed.hostname or "").lower()
    if not host or host in ("localhost",) or host.endswith(".local") \
            or host.endswith(".internal"):
        raise SsrfError(f"refused local host {host!r}")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        resolve = resolver or _default_resolver
        try:
            addresses = [ipaddress.ip_address(item)
                         for item in resolve(host)]
        except Exception as exc:
            raise SsrfError(f"cannot resolve {host}: {exc}") from exc
    if not addresses:
        raise SsrfError(f"no addresses for {host}")
    for address in addresses:
        if (address.is_private or address.is_loopback
                or address.is_link_local or address.is_multicast
                or address.is_reserved or address.is_unspecified):
            raise SsrfError(
                f"refused {host}: resolves to non-public "
                f"address {address}")
    return True


class _TextAndLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links, self._skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag == "a":
            for key, value in attrs:
                if key == "href" and value:
                    self.links.append(value)
        if tag in ("p", "br", "li", "div", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data.strip())


def crawl_portfolio(url, *, opener=None, resolver=None,
                    max_pages=MAX_PAGES):
    """Same-host crawl of a public portfolio. SSRF checked per hop."""
    assert_public_url(url, resolver=resolver)
    host = urlparse(url).hostname
    queue, seen, pages, texts = [url], set(), [], []
    while queue and len(pages) < max_pages:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        assert_public_url(current, resolver=resolver)
        request = Request(current, headers={
            "User-Agent": "just-hire-me-agentic-workflow portfolio "
                          "ingest (user supplied URL)"})
        response = (opener or urlopen)(request, timeout=15)
        final = getattr(response, "url", None) or current
        if urlparse(final).hostname != host:
            raise SsrfError("refused redirect to another host: "
                            f"{final}")
        body = response.read(MAX_PAGE_BYTES + 1)
        if len(body) > MAX_PAGE_BYTES:
            raise SsrfError(f"page too large: {current}")
        parser = _TextAndLinks()
        parser.feed(body.decode("utf-8", "replace"))
        text = "\n".join(parser.parts)
        pages.append(current)
        if text.strip():
            texts.append(text)
        for link in parser.links:
            absolute = urljoin(current, link).split("#")[0]
            if urlparse(absolute).hostname == host \
                    and absolute not in seen:
                queue.append(absolute)
    return {"pages": pages, "text": "\n\n".join(texts),
            "note": "Same-host public pages only; private, local "
                    "and credentialed targets are refused."}


def github_profile_text(user, repos=None):
    """Claim lines from a public GitHub profile payload. Pure."""
    user = user or {}
    lines = ["Experience"]
    name = user.get("name") or user.get("login") or ""
    if name:
        lines.append(f"- {name}: {user.get('bio') or 'GitHub profile'}"
                     f" ({user.get('html_url') or ''})")
    if user.get("location"):
        lines.append(f"Location: {user['location']}")
    if user.get("company"):
        lines.append(f"- Works at {str(user['company']).lstrip('@')}")
    lines.append("Projects")
    for repo in repos or []:
        if repo.get("fork"):
            continue
        description = repo.get("description") or repo.get("name")
        language = repo.get("language") or ""
        lines.append(f"- {repo.get('name')}: {description}"
                     + (f" Built with {language}." if language else "")
                     + f" {repo.get('html_url') or ''}")
    return "\n".join(lines)


def github_profile_urls(username):
    login = re.sub(r"[^A-Za-z0-9-]", "", str(username or ""))
    if not login:
        raise ValueError("github username required")
    return (f"https://api.github.com/users/{login}",
            f"https://api.github.com/users/{login}/repos"
            "?sort=updated&per_page=30")


def linkedin_zip_text(data):
    """Text from the user's own LinkedIn export zip. Profile files only."""
    if len(data or b"") > MAX_ZIP_BYTES:
        raise ValueError("LinkedIn export zip too large")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"not a zip file: {exc}") from exc
    sections = []
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        base = name.rsplit("/", 1)[-1].lower()
        if ".." in name.split("/") or name.startswith("/"):
            continue  # traversal entries are ignored, never extracted
        if base not in _LINKEDIN_FILES:
            continue  # connections, messages etc. are never read
        if info.file_size > MAX_ZIP_ENTRY_BYTES:
            raise ValueError(f"{base} too large in export zip")
        raw = archive.read(info).decode("utf-8-sig", "replace")
        rows = list(csv.DictReader(io.StringIO(raw)))
        lines = []
        for row in rows[:200]:
            values = [str(v).strip() for v in row.values()
                      if v and str(v).strip()]
            if values:
                lines.append("- " + ": ".join(values))
        if lines:
            heading = {"positions.csv": "Experience",
                       "skills.csv": "Skills",
                       "education.csv": "Education",
                       "projects.csv": "Projects"}.get(
                           base, "Summary")
            sections.append(heading + "\n" + "\n".join(lines))
    if not sections:
        raise ValueError(
            "no profile files found in zip; expected Profile.csv, "
            "Positions.csv, Skills.csv or similar from the LinkedIn "
            "data export the user downloads themselves")
    return "\n\n".join(sections)
