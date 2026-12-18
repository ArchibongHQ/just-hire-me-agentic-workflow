# Proof ledger: what is proven, and how

This workflow is user-agnostic and bring-your-own. Each user
supplies their own keys and tools through their own secure
storage. Where a feature needs a user's key or a live account,
proof in this repo is a labelled fixture or mock until a user
runs it with their own key. This page keeps that honest, row by
row, so a fixture never reads as a live claim.

Proof words: **live** means run against the real service or real
data. **fixture** means a recorded or synthetic input file.
**mock** means a fake transport, compiler or runner injected in
a test. Fixture and mock proof counts for shipping the code. It
does not claim the live service was called.

| Row | Feature | Proof | Where |
|---|---|---|---|
| 12 | JSearch keyed feed | fixture, labelled mock | Recorded response in `discovery/fixtures/jsearch.json`; parse, publisher labels, hunt-only flag, off without key, off at zero budget, and a fake-opener fetch in `discovery/tests/test_mirror_regional_jsearch_budget.py`. Never run with a real key here; each user brings their own. |
| 14 | Seed build and validation scripts | fixture | `tools/seed_list.py` build and validate, offline; merge, duplicate refusal and exit codes in `tests/test_seed_list_cli.py`. The bundled seed list validates with the same command. |
| 26 | Browser extension autofill | fixture, labelled | Load-unpacked structure, manifest shape, referenced files, fill-only guarantee in `tests/test_public_face.py` and `tests/test_closeout_proofs.py`; field matching in `extension/tests/fill-core.test.js`, run in CI with Node. No live install on a job site is claimed; install steps are in `extension/README.md`. |
| 32 | Optional MiniLM embeddings | live benchmark, fixture wiring | Benchmark on 1,424 real postings in `docs/EMBEDDINGS-BENCHMARK.md`; TF-IDF stays default. Opt-in wiring, fake embedder and labelled fallback in `scoring/tests/test_embeddings.py`. |
| 37 | Resume templates | fixture, labelled mock | Both layouts, ATS checks and master-design refusal in `tests/test_phase4_owner.py`. Compile proof uses a fixture compiler, labelled mock. |
| 38 | LaTeX, Typst, HTML fallback | fixture, labelled | `compile_template` writes source and text twin always; missing renderer returns `renderer_missing` with the labelled fallback. HTML and text rendering in `writing/tests/test_rendering.py`. A real TeX compile needs the user's own TeX install. |
| 51 | Greenhouse exact-host allowlist | fixture | Six exact hosts pass, sixteen lookalikes refuse, embedded host is exact and per company, and the submitter tier wiring hands lookalikes off. Other ATS hosts match by exact suffix too. `tests/test_phase4_owner.py`. |
| 70 | MCP server over Streamable HTTP | live local | Real HTTP initialize, tools/list and health against the real server in `mcp-server/tests/test_server.py`, plus the conformance harness in CI. Origin and Host guard in `tests/test_transport.py`. Stdio stays the default. |
| 72 | LLM provider adapters | mock, labelled | Five extra adapters tailoring through fake transports in `jaw_platform/tests/test_dispatch.py`. Keys come from the user's environment; no live call is claimed. |
| 73 | CLI-subscription routing | mock, labelled | Consent, warning, daily cap and refused command guard, plus a fake CLI runner in `jaw_platform/tests/test_dispatch.py`. The package never spawns a vendor CLI itself. |
| 75 | Task-to-model mapping | fixture | Catalog validation at config load in `jaw_platform/tests/test_dispatch.py` and `tests/test_phase4_owner.py`. |
| 76 | Live model catalog | live fetch, fixture wiring | Catalog fetch and cache behaviour in `jaw_platform/model_catalog.py`; pricing into the cost tracker and the zero budget refusal are fixture-proven in the dispatch tests. |
| 81 | Localhost token security | live local | Full matrix over real HTTP in `ui/tests/test_token_matrix.py`: blank token read-only, wrong token refused, correct token unlocks, CSRF required, second session stays locked, events need unlock, remote bind refused without opt-in and token. |
| 84 | Landing page | fixture | Static page, sections, no invented proof, pause control and reduced motion in `tests/test_public_face.py`. Generic deploy steps in `docs/DEPLOY-STATIC.md`. |
| 85 | Demo video plus poster | fixture, labelled mock | Video and poster exist and are labelled mock data on the page; render script in `landing/make_demo_video.py`. |
| 86 | Mock demo | fixture, labelled mock | Fictional roles, sending disabled, no network calls in `tests/test_public_face.py`. Deploy beside the landing page per `docs/DEPLOY-STATIC.md`. |

WhatsApp and the desktop app are out by decision. No channel
option, installer or notification path for them ships here.
