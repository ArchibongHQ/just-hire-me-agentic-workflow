"""CLI-subscription routing guard (rows 73 and 95).

Documented opt-in only. Routing a task through a vendor CLI the user
already pays for stays off until the user records explicit consent
with the risk warning acknowledged, names an allowed command, and
sets a daily cap. Credentials are never accepted, stored, or
replayed: the user signs in to the CLI themselves, outside this
package.

Codex stays out. It was uninstalled on the owner's order and does
not return without the owner's say-so, so the command name is
refused here even with consent recorded. See docs/CLI-ROUTING.md.
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: Commands a user may opt in to. Codex is absent on purpose.
ALLOWED_CLI_COMMANDS = ("claude", "gemini", "copilot")
REFUSED_CLI_COMMANDS = {
    "codex": "Codex stays out: it was uninstalled on the owner's "
             "order and returns only with the owner's say-so",
}

RISK_WARNING = (
    "CLI-subscription routing drives a vendor command-line tool "
    "under your own subscription instead of an API key. The "
    "vendor's terms may not permit automated or third-party use "
    "of a consumer subscription, and breaching them can get the "
    "account limited or closed. Rate limits are the "
    "subscription's, so long runs can stall mid-batch. Output "
    "format can change without notice between CLI versions. It "
    "is off by default. Prefer an API key or a local model for "
    "unattended runs."
)

_CREDENTIAL_KEYS = ("password", "token", "cookie", "api_key",
                    "apikey", "secret", "credential", "session")


@dataclass
class CLIRouting:
    enabled: bool = False
    command: str = ""
    tasks: tuple = ()
    consent_at: str = ""
    warning_acknowledged: bool = False
    daily_cap: int = 0
    calls_today: int = field(default=0, repr=False)

    def validate(self):
        errors = []
        command = str(self.command or "").strip().lower()
        if command in REFUSED_CLI_COMMANDS:
            errors.append(REFUSED_CLI_COMMANDS[command])
        if not self.enabled:
            return errors
        if command not in ALLOWED_CLI_COMMANDS:
            errors.append(
                f"command '{command}' is not allowed; choose one of "
                + ", ".join(ALLOWED_CLI_COMMANDS))
        if not self.consent_at:
            errors.append("enabled but no consent timestamp recorded")
        if not self.warning_acknowledged:
            errors.append("enabled but the risk warning was not "
                          "acknowledged; show it before opt-in")
        if self.daily_cap <= 0:
            errors.append("enabled but no daily call cap set")
        return errors

    def routes(self, task):
        return bool(self.enabled and not self.validate()
                    and task in self.tasks
                    and self.calls_today < self.daily_cap)

    def record_call(self):
        self.calls_today += 1
        return self.calls_today

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        bad = [k for k in data
               if any(c in str(k).lower() for c in _CREDENTIAL_KEYS)]
        if bad:
            raise ValueError(
                "credential fields are never accepted in CLI "
                "routing config: " + ", ".join(sorted(bad)))
        return cls(
            enabled=bool(data.get("enabled")),
            command=str(data.get("command") or ""),
            tasks=tuple(data.get("tasks") or ()),
            consent_at=str(data.get("consent_at") or ""),
            warning_acknowledged=bool(
                data.get("warning_acknowledged")),
            daily_cap=int(data.get("daily_cap") or 0))

    def to_dict(self):
        return {"enabled": self.enabled, "command": self.command,
                "tasks": list(self.tasks),
                "consent_at": self.consent_at,
                "warning_acknowledged": self.warning_acknowledged,
                "daily_cap": self.daily_cap,
                "risk_warning": RISK_WARNING}
