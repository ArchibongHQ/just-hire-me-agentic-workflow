"""Task-to-model mapping and CLI-subscription routing config.

No model IDs are hardcoded anywhere in this package: the user fills the
mapping with models their own accounts can call. CLI-subscription
routing (driving a vendor CLI the user already pays for) is an explicit
opt-in with a risk warning; this module stores no credentials and
rejects config that tries to carry any.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .cli_routing import CLIRouting
from .llm import ADAPTERS
from .model_catalog import validate_task_map

#: Workflow tasks that may call a model. Keys are stable config names.
TASKS = ("score_fit", "tailor_resume", "write_cover_letter",
         "answer_questions", "review_packet", "extract_intel",
         "summarise_digest", "interview_prep")

CLI_SUBSCRIPTION_RISK_WARNING = (
    "CLI-subscription routing drives a vendor command-line tool under "
    "your own subscription instead of an API key. Risks: the vendor's "
    "terms may not permit automated or third-party use of a consumer "
    "subscription, and breaching them can get the account limited or "
    "closed; rate limits are the subscription's, so long runs can stall "
    "mid-batch; output format can change without notice between CLI "
    "versions. It is off by default. Enable it only if you accept those "
    "risks, keep the approve-each gate on, and prefer an API key or a "
    "local model for unattended runs. This package never asks for, "
    "stores, or replays your subscription credentials: you sign in to "
    "the CLI yourself, outside this package."
)

_CREDENTIAL_KEYS = ("password", "token", "cookie", "api_key", "apikey",
                    "secret", "credential", "session")


@dataclass
class TaskModelMap:
    """task -> {"provider", "model", optional "max_tokens"/"temperature"}.

    ``default`` applies to tasks without their own entry. An empty map is
    valid: it means agent-driven mode, no external model calls.
    """
    mapping: dict = field(default_factory=dict)
    default: dict = field(default_factory=dict)

    def validate(self, catalog=None):
        from .adapters_extra import register_adapters
        register_adapters()
        errors = []
        for task, entry in list(self.mapping.items()) + \
                ([("default", self.default)] if self.default else []):
            if task != "default" and task not in TASKS:
                errors.append(f"unknown task '{task}'")
            if not isinstance(entry, dict):
                errors.append(f"{task}: entry must be an object")
                continue
            provider = str(entry.get("provider") or "").lower()
            if provider and provider not in ADAPTERS and provider != "cli":
                errors.append(f"{task}: unknown provider '{provider}'")
            if provider and not entry.get("model"):
                errors.append(f"{task}: provider set but no model named "
                              "(model IDs come from your config)")
        if catalog is not None:
            errors.extend(validate_task_map(catalog, self.to_dict()))
        return errors

    def resolve(self, task):
        """Return the entry for a task, the default, or None (agent-driven)."""
        entry = self.mapping.get(task) or self.default
        return dict(entry) if entry else None

    @classmethod
    def from_dict(cls, data, catalog=None):
        data = data or {}
        loaded = cls(mapping=dict(data.get("tasks") or {}),
                     default=dict(data.get("default") or {}))
        if catalog is not None:
            errors = loaded.validate(catalog=catalog)
            if errors:
                raise ValueError(
                    "task-to-model mapping failed catalog check: "
                    + "; ".join(errors))
        return loaded

    def to_dict(self):
        return {"tasks": dict(self.mapping), "default": dict(self.default)}


def example_task_model_config():
    """Shape only: placeholders the user replaces. No real model IDs."""
    return {"tasks": {task: {"provider": "", "model": ""}
                      for task in TASKS},
            "default": {"provider": "", "model": ""}}


@dataclass
class CLISubscriptionRouting:
    """Opt-in config for routing tasks through a user-installed vendor CLI.

    The guard lives in cli_routing.CLIRouting: allowed commands only
    (Codex refused by name), consent timestamp, risk warning
    acknowledged, and a daily cap. This class keeps the older name
    and shape for callers and delegates every check to that guard.
    """
    enabled: bool = False
    command: str = ""
    tasks: tuple = ()
    consent_at: str = ""
    warning_acknowledged: bool = False
    daily_cap: int = 0
    calls_today: int = field(default=0, repr=False)
    risk_warning: str = CLI_SUBSCRIPTION_RISK_WARNING

    def _guard(self):
        return CLIRouting(
            enabled=self.enabled, command=self.command,
            tasks=tuple(self.tasks), consent_at=self.consent_at,
            warning_acknowledged=self.warning_acknowledged,
            daily_cap=self.daily_cap, calls_today=self.calls_today)

    def validate(self):
        errors = self._guard().validate()
        unknown = [t for t in self.tasks if t not in TASKS]
        if self.enabled and unknown:
            errors.append("unknown tasks: " + ", ".join(unknown))
        return errors

    def routes(self, task):
        return bool(not self.validate()
                    and self._guard().routes(task))

    def record_call(self):
        self.calls_today += 1
        return self.calls_today

    @classmethod
    def from_dict(cls, data):
        guard = CLIRouting.from_dict(data)
        return cls(enabled=guard.enabled, command=guard.command,
                   tasks=guard.tasks, consent_at=guard.consent_at,
                   warning_acknowledged=guard.warning_acknowledged,
                   daily_cap=guard.daily_cap)

    def to_dict(self):
        return {"enabled": self.enabled, "command": self.command,
                "tasks": list(self.tasks),
                "consent_at": self.consent_at,
                "warning_acknowledged": self.warning_acknowledged,
                "daily_cap": self.daily_cap,
                "risk_warning": self.risk_warning}
