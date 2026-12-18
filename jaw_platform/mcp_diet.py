"""MCP tool diet (phase 5).

Fewer tools on the table, chosen on purpose. The default tier is
read-only. Write tools appear only when the owner enables them.
Admin tools never appear through this path. A token budget caps
the menu, and every dropped tool is reported with its reason so
the diet is visible, not silent.
"""

from __future__ import annotations

from dataclasses import dataclass

TIERS = ("read", "write", "admin")
DEFAULT_BUDGET_TOKENS = 2000


@dataclass(frozen=True)
class ToolSpec:
    name: str
    tier: str = "read"
    est_tokens: int = 120
    priority: int = 5  # lower is kept first

    def __post_init__(self) -> None:
        if self.tier not in TIERS:
            raise ValueError(f"unknown tool tier: {self.tier!r}")


def diet(tools: list[ToolSpec], *, budget_tokens: int = DEFAULT_BUDGET_TOKENS,
         enable_write: bool = False) -> dict:
    kept, dropped, spent = [], [], 0
    for tool in sorted(tools, key=lambda t: (t.priority, t.name)):
        if tool.tier == "admin":
            dropped.append({"name": tool.name,
                            "reason": "admin tier is never auto-exposed"})
            continue
        if tool.tier == "write" and not enable_write:
            dropped.append({"name": tool.name,
                            "reason": "write tier needs owner enablement"})
            continue
        if spent + tool.est_tokens > budget_tokens:
            dropped.append({"name": tool.name,
                            "reason": "over the token budget"})
            continue
        kept.append(tool.name)
        spent += tool.est_tokens
    return {"tools": kept, "dropped": dropped,
            "est_tokens": spent, "budget_tokens": budget_tokens,
            "tier": "read+write" if enable_write else "read-only"}
