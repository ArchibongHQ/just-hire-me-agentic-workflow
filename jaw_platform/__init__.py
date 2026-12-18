"""Platform extras (jaw_platform): MCP tools, LLM routing, digest, dashboard data,
UI snippets, evals, release tooling, and campaign presets.

Standard library only. Named ``jaw_platform`` so it never shadows the
stdlib ``platform`` module. Modules here use relative imports only.
"""
from .campaigns import apply_preset, get_preset, list_presets
from .costs import BudgetExceeded, CostTracker
from .dashboard import (aggregate_dashboard, sources_screen,
                        targeting_automation_panel, today_journal)
from .digest import DigestConfig, build_digest
from . import instrument
from .evals import contract_checks, run_evals
from .llm import (ADAPTERS, LLMRequest, LLMResponse, get_adapter,
                  provider_statuses)
from .mcp_extras import (TOOL_DEFINITIONS, ats_fetch, dispatch,
                         evaluate_lead_quality, extract_lead_intel,
                         get_pending_approvals, get_tracker_summary,
                         score_job_fit)
from .release import build_manifest, verify_manifest, write_release_files
from .routing import (CLI_SUBSCRIPTION_RISK_WARNING, CLISubscriptionRouting,
                      TaskModelMap)
from .adapters_extra import EXTRA_ADAPTERS, register_adapters
from .cli_routing import CLIRouting
from .dispatch import complete_task, load_config
from .model_catalog import (catalog_summary, fetch_catalog,
                            pricing_for_cost_tracker, suggest_models,
                            validate_task_map)
from .ui_snippets import (DARK_MODE_CSS, THEME_BOOT_JS, THEME_TOGGLE_HTML,
                          THEME_TOGGLE_JS, readiness_banner,
                          readiness_checks)

__all__ = [name for name in dir() if not name.startswith("_")]
