# CLI-subscription routing

Status: documented opt-in only. Off by default. Rows 73 and 95.

Some users already pay for a vendor coding CLI subscription.
Routing lets named workflow tasks run through that CLI instead of
an API key. It is a choice the user makes with eyes open, never a
default and never silent.

## The risk, in plain words

The vendor's terms may not permit automated or third-party use of
a consumer subscription. Breaching them can get the account
limited or closed. Rate limits are the subscription's, so long
runs can stall mid-batch. Output format can change without notice
between CLI versions. Prefer an API key or a local model for
unattended runs.

## How opt-in works

1. The user reads the risk warning above.
2. The user records consent with a timestamp and acknowledges the
   warning. Without both, routing stays disabled.
3. The user names one allowed command and the tasks it may run.
4. The user sets a daily call cap. At the cap, tasks fall back to
   agent-driven mode and the run says so.
5. The user signs in to the CLI themselves, outside this package.
   This package never asks for, stores, or replays subscription
   credentials, and config carrying credential fields is refused.

Allowed commands: `claude`, `gemini`, `copilot`.

## Codex stays out

Codex was uninstalled on the owner's order. It does not return
without the owner's say-so. The routing guard refuses the `codex`
command by name, even with consent recorded, and no login step for
it exists in setup. If the owner ever reverses that call, the
change is one line in the allowlist plus this page, made as its
own decision.

## Proof bar

One real run per CLI the owner approves, with the risk warning
shown first and the daily cap counted. Until then this is built
and documented, not proven live.
