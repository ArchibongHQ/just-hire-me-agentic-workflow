# PRD implementation report ,  2026-12-14

| Field | Value |
|---|---|
| Input | 7-step instruction: install REA, download JustHireMe desktop, REA JustHireMe, copy features and UI/UX, write PRD, submit report, ask approval |
| Status | Steps 1-6 complete. You approved P0 to P2. **P0 implemented; all phases since shipped as v0.7.0 to v0.11.0. This report is the historical record.** |
| PRD | `docs/PRD-2026-12-14-proof-first-upgrade.md` |
| PRD size | 704 lines, 5,234 words, 21 sections, 132 table rows |
| Repo | `just-hire-me-agentic-workflow` (MIT) |
| Date | 2026-12-14 |

---

## 1. Step-by-step result

| Step | Ask | Result |
|---|---|---|
| 1 | Download and install REA from `ArchibongHQ/REA` | Clone: 10,742 files, v7.0.0 source. `npm install -g rea-agents` → **v6.7.0 CLI installed** (`rea --version` works). Interactive `rea setup` **not run** (it edits agent configs and needs approval). |
| 2 | Download `justhireme.ai/desktop/` | Page is a JS shell; its real payload is the GitHub release. Downloaded `JustHireMe_1.7.0_x64-setup.exe` (111,626,962 bytes) to `C:\Users\HP PC\Downloads\JustHireMe-1.7.0\`. **SHA-256 verified**: `9b12e8b3…5c623d` matches the published `SHA256SUMS-windows.txt`. **Not installed** (reason in §4). |
| 3 | REA JustHireMe | Method applied: evidence-first analysis. Binary analysis was outranked by the project's own source and its published feature/test matrix, which names every feature and the test proving it. REA's evidence-bundle discipline is adopted as a product requirement (§10.6 of the PRD). |
| 4 | Copy all features, UI/UX and everything that should be in ours | Converted into a 52-row capability matrix with explicit verdicts: **18 BUILD, 14 EXTEND, 11 EXISTS, 4 REJECT, 3 ADAPT**. Nothing copied verbatim; adaptations are named (SQLite graph instead of Kuzu, SQLite vectors instead of LanceDB). |
| 5 | Detailed, comprehensive, holistic PRD, unique, not verbatim | Written: 21 sections covering principles, personas, IA, a named design language ("Ledger"), tokens, signature components, 15 functional requirement groups with acceptance criteria, data model, 14 new tool contracts, NFRs, safety invariants, test gates, phasing, risks, metrics, non-goals, open questions. |
| 6 | Submit the PRD implementation report | This document. |
| 7 | Ask approval to rebuild and implement | Asked at the end with six questions. You approved P0 to P2; **P0 is built and green** (section 7). |

---

## 2. What was actually analysed

| Source | Size | Extracted |
|---|---|---|
| `vasu-devs/justhireme` clone | 527 files | Feature/test matrix (7 feature groups, 620 backend tests, 71 frontend tests), architecture, source-adapter contract, quality-gate rules, 14 module groups, 7 frontend features, design prototype, MCP docs |
| Live site | `/how-it-works/`, `/desktop/` | Product promises: 7-30 day window, closed-role removal, profile graph, match overview with gaps, five drafts, self-apply model, local-first positioning |
| `ArchibongHQ/REA` clone + CLI | 10,742 files, v6.7.0 | Analysis method and evidence-bundle concept; confirmed MIT licence |
| Our repo | 20 modules, 66 tools | Baseline for the gap matrix |

Notable competitive facts used in the PRD: keyless sources default ON; embeddings
are local ONNX `all-MiniLM-L6-v2` with a hashing fallback; the quality gate
rejects missing URLs, thin rows, stale postings, and senior-only roles in
beginner feeds; generation produces five artifacts and never silently ships an
untailored "approved" document.

---

## 3. Headline findings

1. **We already match or beat them on safety.** Their auto-apply is experimental
   and gated; ours is a full approval → packet → checklist → evidence chain with
   a user-only token gate. Their 52-row matrix shows 11 rows where we are already
   at parity, including keyless-by-default discovery and canonical dedupe.
2. **The real gap is proof, not features.** They have a profile graph and an
   evidence-backed score; we have per-packet evidence only. The PRD makes the
   evidence ledger the spine that every later feature reuses.
3. **Their stack is heavier than ours needs to be.** Kuzu + LanceDB + ONNX +
   Playwright runtime pack (~380 MB) versus our single `jaw.db`. We adapt: SQLite
   adjacency + FTS5, optional hashing vectors, no resident services.
4. **The artifact suite is the fastest visible win.** One cover letter today
   versus six versioned artifacts. This is P2 and it is where a user feels the
   upgrade first.
5. **Licence is the top risk.** Their repo is AGPL-3.0-only and ours is MIT. The
   PRD's clean-room rule and differentiation matrix are the guardrails; copying
   code, CSS, strings or assets is prohibited.

---

## 4. Decisions taken without asking (reversible)

1. **JustHireMe desktop not installed.** Its own source is stronger evidence than
   the binary, and the installer adds a 111 MB app plus a ~380 MB first-run
   runtime pack on a machine with ~700 MB free RAM. The installer stays in
   `Downloads`, checksum-verified, for your use.
2. **`rea setup` not run.** It is interactive and rewrites agent configuration.
   The CLI is installed; wiring it to an agent is a one-command step you can
   approve.
3. **Workday rejected for 1.0.** Per-tenant, fragile, high maintenance for one
   candidate's market.
4. **Help chat rejected.** A hosted chat contradicts local-first; an offline help
   index is proposed instead.
5. **Auto-update rejected for 1.0.** Signing and release plumbing outweigh the
   benefit at this stage.

---

## 5. Effort and phasing

| Phase | Scope | Days |
|---|---|---|
| P0 | Gate reason codes, `gate_explain`, diagnostics, cadence status, signal strip | 2 |
| P1 | Evidence tables, file/JSON/manual ingest, ledger query, explanation trio | 4 |
| P2 | Six artifacts, versions, keyword coverage, tailoring sheet, checklist extension | 5 |
| P3 | Lever/Workable/SmartRecruiters/Personio, HN/Reddit/GitHub, closed roles, GitHub/portfolio/LinkedIn ingest, onboarding | 6 |
| P4 | Dashboard, activity stream, graph view, SSE live updates, provider routing, packaging | 5 |
| **Total** | | **22 working days** |

Stop rule: a later phase cannot start while an earlier phase's tests are red.

---

## 6. Acceptance gates that must not regress

Baselines to hold after P0: `mcp-server 68`, `jaw_platform 21`, `providers 166`,
`discovery 61`, `pipeline 139`, `scoring 85`, `state 40`, `writing 76`,
`self_improve 9`, `ui 25`, `root 6`, `conformance 20 passed / 0 failed /
2 skipped`. The one known pre-existing failure (`writing/tests/
test_rendering.py` PDF text layer) was a 34-word fixture under the 40-word ATS
threshold; the fixture now carries a real summary line and the suite passes 76.

---

## 7. What P0 changed (2026-12-14)

1. `jaw_platform/mcp_extras.py`: `gate_explain` (stable rule codes, evidence,
   blocking flag, plain-English meaning, one fix), `cadence_status` (hunt,
   pipeline, digest, self-improve slots with last run, outcome, next due in the
   saved timezone and pause state).
2. `mcp-server/server.py`: registered both extra tools; added
   `source_diagnostics` (per-board attempts, last success, consecutive failures,
   error kind, one repair) and three-signal rows on `list_jobs` (`fit`, `gate`,
   `fresh`).
3. `ui/server.py`: every job card opens with the three-glyph signal strip,
   `Fit`, `Gate pass/warn/blocked`, `Fresh/Aging/Stale Nd`; unknown stays
   "Fresh unknown".
4. Tests and contracts: `mcp-server 68`, `jaw_platform 21`, `ui 25`; eval
   contract table extended; tool count 69 (54 workflow, 8 extra read, 7 provider).
5. Docs: `ACTION-API.md`, `README.md`, `PACKAGING-PLAN.md` now state 69 tools.

---

## 8. What has NOT happened

1. P1 evidence tables and ingestion are not built.
2. P2 artifacts are not built.
3. Nothing was rebuilt or repackaged.
4. No role was approved, tailored or sent by this work.
5. Automatic applications remain OFF.
6. No new repo dependency was added (the REA CLI is global, outside the repo).

---

## 9. Next approval

Approve **P1** to start the evidence spine: additive schema migration, file /
JSON Resume / manual claim ingestion, ledger query, and the explanation trio.
The six answers below still unlock the rest.

Answered 2026-12-14, locked in PRD §19:

1. Résumé generation: a real generated PDF, add-only insertions, diff proof
   shown before save.
2. Artifacts: the four sendable ones (résumé, cover letter, cold email,
   LinkedIn note); long-form CV and founder three-liner deferred to P3.
3. Semantic matching: rules-only, no local ONNX model.
4. P3 sources: Lever, Workable, SmartRecruiters. No Personio, HN, Reddit,
   GitHub in 1.0.
5. Board UI: one-pass rewrite into the Ledger surface.
6. Packaging: PowerShell launcher pair only, no installer.

Evidence retained: `%TEMP%\opencode\rea-src`, `%TEMP%\opencode\jhm-vasu-src`,
`%TEMP%\opencode\jhm-site`, plus the verified installer in `Downloads`.
