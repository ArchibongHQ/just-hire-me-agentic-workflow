# Phases 3 to 5: loop closure, documents, platform

Clean-room behaviour modules for the existing Python package.
No copied code, no copied data, no third-party names or branding.
Standard library only, deterministic, no model calls, no send
paths anywhere in this slice.

## Phase 3, loop closure

- `reply_classify.py`: tiered reply classification. Auto-apply is
  limited to a rejection or a receipt with an exact company and
  title match plus strong phrase evidence. Interview, offer,
  assessment, information requests, fuzzy matches, conflicting
  evidence, and unknown mail are held for the owner, with the
  matched phrases kept as evidence.
- `followup_cadence.py`: day 7 reminder, day 10 first draft,
  day 17 second draft, two-draft cap kept from the existing draft
  rules. The first template is auto-eligible only when the owner
  enables it. The second template and interview-stage follow-ups
  are always held. Replies and closed statuses stop the cadence.
- `patterns.py`: reply and interview rates per source channel,
  and fit-band calibration against observed outcomes. Advisory
  only; it never changes a score or a gate, and small samples are
  labelled as too few to judge.

## Phase 4, documents and interview

- `story_bank.py`: stories carry a provenance source or they do
  not enter. Numbered claims must be verified. Exports contain
  verified stories only, provenance attached.
- `cover_angles.py`: angle prompts for the template bank, built
  only from verified stories, inside the master cover, with a
  one-page word budget and a hard check.
- `interview_suite.py`: preparation pack with behavioural
  questions mapped to verified stories, role-craft questions from
  the posting text, questions to ask, and logistics. Held; it
  sends and books nothing.
- `offer_stage.py`: cash comparison, salary gap against target,
  a contract walk checklist, and negotiation points. The offer
  state is held for the owner; accept is never allowed here.
- `gambit.py`: manual create-a-role draft, one a week, labelled
  synthetic on its face, proof from a verified story, no send
  path, owner approval required.

## Phase 5, platform

- `data_contract.py`: every field carries exactly one class,
  public, internal, personal, or secret. Overlap, unknown class,
  and unclassified fields fail closed. Runs as a CI guard with a
  non-zero exit.
- `plugin_contract.py`: manifest gate with named permissions,
  exact https hosts, no wildcards or private addresses, no secret
  data, a passing scan verdict, and mandatory owner consent with
  a plain-language consent card. Stated limit: a gate and a
  consent record, not a hard sandbox.
- `privacy_guard.py`: per-destination outbound check. Fields
  above the destination clearance are blocked, secret-shaped text
  is blocked everywhere, and personal identifiers are blocked
  where personal data is not cleared. Stated limit: it guards
  what is sent, not what was read.
- `backup_restore.py`: encrypted backup envelope, standard
  library only, encrypt-then-MAC, wrong passphrase and tampering
  fail closed, restore path traversal refused. Stated limit: a
  small reviewable construction, not an audited crypto library;
  swap internals if a vetted library lands, keep the tests.
- `mcp_diet.py`: read-only tool tier by default, write tools only
  on owner enablement, admin tools never auto-exposed, a token
  budget, and every dropped tool reported with its reason.

## Guard tests and golden replay

- `pipeline/tests/test_reply_loop.py`: golden replay over
  synthetic mail in `pipeline/tests/golden/reply_golden.json`,
  cadence stops, advisory calibration.
- `career/tests/test_documents_stage.py`: provenance refusal,
  verified only export, one-page check, held offer, labelled
  gambit.
- `jaw_platform/tests/test_platform_guards.py`: planted contract
  overlap fails,
  plugin refusals, planted secret blocked, backup round trip,
  tamper and wrong passphrase fail closed, MCP diet tiers.

## Where the modules live

- Phase 3 in `pipeline/`: `reply_classify.py`,
  `followup_cadence.py`, `patterns.py`. The reply verdict is
  wired into `pipeline/inbox.py` proposals: only the auto tier
  is marked auto-eligible, and every proposal still needs the
  user approval path before a status changes.
- Phase 4 in `writing/jaw_writing/` (`story_bank.py`,
  `cover_angles.py`, feeding the cover template bank) and
  `career/` (`interview_suite.py`, `offer_stage.py`,
  `gambit.py`), held for the owner with no send path.
- Phase 5 in `jaw_platform/`: `data_contract.py`,
  `plugin_contract.py`, `privacy_guard.py`,
  `backup_restore.py`, `mcp_diet.py`. The data contract guard
  runs in CI.

Nothing in this slice sends mail, submits an application, or
accepts an offer. Optional integrations are bring-your-own:
each user supplies their own tools and keys through their own
secure storage, and nothing is customised to any one person.
Where a live service cannot be proven without a user key, the
proof is a labelled fixture or mock, never a claimed live run.
