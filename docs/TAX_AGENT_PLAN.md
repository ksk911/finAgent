# Separate Tax Agent + Schema-Aware Read/Write Plan

## Problem Statement

1. **Dedicated tax agent.** Want a tax-only agent (`arth-tax`) with the taxation skill + tax tools only, bound to the Tax tab. The current generalist `arth` carries the heavy tax persona and full tool surface on every dashboard turn.
2. **Schema awareness.** The agent cannot see the data schema. It can only write ~8 hardcoded fields via `tax_update_filing`, despite the model defining every field, its tax treatment, ITR schedule, and confirm status in `SECTION_FIELD_MAP` / `FILING_SECTIONS`. The agent needs to read docs + read/edit the filing across **all** fields from chat.
3. **Deterministic computation.** Final tax must be computed by the engine (no LLM). The agent may verify independently with Python and, if wrong, edit the working data — but never produce the filed number itself.

Constraint: **gradual, additive changes.** No overhaul. Every phase leaves the system shippable.

## Status

Testing scope: the tax subsystem is **self-contained** (proven — `tests/tax` passes with `finagent.api` + `finagent.storage.database` blocked at import). The `tax/` package imports only `models.tax`; `tests/tax/conftest.py` no-ops the repo-wide DB/auth/ACP autouse fixtures so `pytest src/tests/tax` runs in isolation (~0.1s). The MCP/storage/HTTP tax tests (`test_tax_tools`, `test_tax_ops`, `api/test_tax`) are integration tests by nature and use the shared fixtures.

- **Done — scaffold:** `tax/` folder built, working, tested — `compute_engine/`+`gate`, `io/assemble`, `reconcile/`, `validate/`, `optimize/`, `output/`, `schema.py`. 98% coverage. Cleaned a vestigial re-export collision in `tax/__init__.py`.
- **Done — P1 (gate wired live):** `compare_regimes(filing, mode)` enforces the confirmed-data gate; `tax_compute`=preview, `tax_generate_itr`=final recompute. Filed number now provably comes from confirmed data.
- **Done — P2 (stubs implemented):**
  - `reconciler` is real — `Issue`/`IssueSeverity`/`reconcile` migrated into `tax/reconcile/`; `tax/reconciler.py` is a back-compat shim. Checks: 80C/80CCD(1B) over-limit, internal TDS mismatch, unconfirmed sections.
  - `validator` wired — `tax/validate/validate_filing`; `tax/engine/validator.py` shim resolves the `tax_generate_itr` import.
  - `assembler` — canonical Form 16 merge moved to `tax/io/apply_form16` (duck-typed, no connectors coupling); `api/tax.py._apply_form16_to_filing` is now a thin delegate. (Docs-dict `assemble()` kept dormant — wiring it into `tax_compute` is deferred to avoid clobbering manual inputs.)
  - Tax folder self-contained: **141 tests, 98% cov, 0.15s**; integration surface (api/mcp/storage/models): **74 pass**. No regressions.
- **Done — personal_info unified into the gate:** `get_unconfirmed_personal_sections` (`personal:identity/address/bank`) now part of `confirmed_view`; both MCP + REST export require it (closed a drift where MCP skipped personal-info).
- **Pydantic rollout — Stages 1, 2, 4 done:** `tax/contracts.py` (boundary types, `extra="forbid"`, reuse domain constants). **Stage 1 ✅** schema interface validates via contracts. **Stage 2 ✅ (partial)** `tax_confirm_section` via `SectionConfirmInput`. **Stage 4 ✅** entire `TaxFiling` family migrated dataclass→**Pydantic BaseModel**; the ~130-line hand-rolled (de)serializer in `tax_ops` collapsed to `model_dump`/`model_validate`; `api/tax.py._serialize` handles BaseModel. Round-trip net identical (17); tax surface green (237); connectors model-construction green (138). **Stage 3 (REST bodies) folds into P5b.**
- **In progress — P5b service unification:** `tax/service.py` created; `compute` unified (MCP `tax_compute` + REST `/tax/compute` both adapt over `service.compute_filing`). Connector Extract/Decide refactor done (375→379 green). Remaining: fan out the other ops through the service + create the `arth-tax` agent (P5) / per-request selection (P4).
- **Next:** continue P5b fan-out (start/update/confirm/generate/check/schema/source) then P4–P5 (`arth-tax` agent + tax MCP server). P3 (folder re-home) cosmetic; later.

## Design

### Philosophy encoded as module structure (what agent can/can't do)

The folder layout *is* the boundary. Four layers, each one job:

Ingestion (the document parser): `finagent/connectors/` holds the real, reusable
format parsers (`form16`, `ais`, `bank_interest`, `cams`, `generic_document` …) +
`ConnectorRegistry`. They produce the read-only SOURCE layer (`tax_documents`) and
stay where they are (not tax-only). The `io/` layer owns the full ingestion path
file → SOURCE → WORKING; the parse *orchestration* (`_register_connectors`,
`_build_extraction_summary`, currently in `tax_tools.py`) moves into `tax/io` under P5b.

```
tax/
  io/             ingestion: SOURCE→WORKING (assembler) + parse orchestration (P5b)
  reconcile/      discrepancy detection → Issues (ADVISORY — agent acts on these)
  compute_engine/ THE deterministic engine. PURE. confirmed-input-only. NEW package,
                  built alongside the existing engine/; callers migrate over gradually.
                  gate.py = the linchpin; calculator/common/old_regime/new_regime; data/
  optimize/       regime_optimizer (runs compute_engine twice, picks)
  output/         ITR JSON serialization only, zero tax decisions
  validate/       pre-export checks
```

`compute_engine/` is a **new** folder. The existing `tax/engine/` stays untouched and
working; we re-home the pure calculators into `compute_engine/` and deprecate `engine/`
only once nothing imports it. No big-bang move.

| Layer | Storage | Who writes | Deterministic | Agent rights |
|-------|---------|-----------|---------------|--------------|
| **Source** | `tax_documents.extraction_json` | connectors at upload | n/a | **read-only** (no write path) |
| **Working** | `tax_filings.data` (`TaxFiling`) | agent suggests/edits, user confirms | no — judgment | read + **write** (logged, unconfirms) |
| **Compute** | `tax/compute_engine/` (pure fns) | nobody by hand | **100%** | **call only** — never authors the number |
| **Output** | `tax/output/` | pure serialization | yes | call only |

Agent **can**: read source, read/edit working, run advisory Python (`shell`), call compute, reconcile, suggest, confirm-with-judgements.
Agent **cannot**: write source, produce the filed tax figure, bypass the gate, alter `compute/` logic at runtime.

### Invariant (the bright line)

- Agent Python (`shell`) is **advisory** — forensic cross-check only. Never the filed number.
- To correct a value, the agent **writes the working layer** (deliberate, logged, unconfirms section), then re-runs the **engine**.
- Filed tax = engine output over the working layer. Engine = truth for *tax*; agent = truth for *inputs*.

### The gate (`compute_engine/gate.py`) — enforces "engine reads only confirmed data"

```
compute_tax(filing, mode="preview")  # working layer as-is; live what-if/regime compare; flagged provisional
compute_tax(filing, mode="final")    # gate.confirmed_view() first; raises UnconfirmedDataError
                                      # if any non-zero section unconfirmed; feeds ITR generation
```

Invariant applies to the **filed** number (final, gated). Agent can still show provisional comparisons while reconciling.

### Engine state (original assessment → current)

- **Good (unchanged):** `engine/{calculator,common,old_regime,new_regime}.py` — pure, data-driven, all heads + special rates. Re-home into `compute_engine/` is the only remaining move (P3, cosmetic).
- **Was broken/missing → now resolved (P1/P2):** ~~`assembler`/`reconciler` stubs~~ → implemented (assembler logic out of `api/tax.py`); ~~`validator` missing~~ → built; ~~no confirmation gate~~ → gate live on both export paths.
- **Still pending:** ITR builders (~1,500 LOC of *output*) still inside `engine/` → move to `tax/output/` in P3.

### Data flow today, and the gap

```
tax_documents (SOURCE)  ── INSERT-only, extraction_json raw, never edited      [read-only ✓]
tax_filings   (WORKING) ── UPSERT: data JSON (full TaxFiling incl.
                            section_confirmations) + status column

CONFIRM   tax_confirm_section → section_confirmations[sec] = {...}  → key ADDED
UNCONFIRM edit value → unconfirm_section(sec) → pop(sec)             → key REMOVED
QUERY     get_unconfirmed_sections() = non_zero_sections − confirmations.keys()

COMPUTE   tax_compute → compare_regimes → old/new_regime.compute(filing)
          reads RAW working fields; NEVER reads section_confirmations
GATE      only tax_generate_itr checks get_unconfirmed_sections() (export, not compute)
```

**The gap (✅ closed by P1):** previously confirmation gated only the *exported file*, not the *numbers* — compute ran on unconfirmed data. P1 moved the confirmation contract onto the authoritative compute (`mode="final"`), reusing the existing `section_confirmations` machinery (no schema change). Both export paths (MCP + REST) now recompute gated.

### Agent topology — separate per-surface agents (NOT subagents)

Kiro is one-agent-per-process (`acp_manager.py:135`, `chat.py:88`); no native subagent/handoff. Surfaces are already separate, so:

| Surface | Agent | Tools | Skills |
|---------|-------|-------|--------|
| Dashboard chat | `arth` (unchanged) | `@arth-tools` (:8765) + web + read + shell | all |
| Tax tab chat | **`arth-tax` (new)** | tax MCP server (:8766) + web + read + **shell** | taxation only |

`arth-tax` keeps `shell` (python3-only) — required by the taxation skill and the verification design.

### Tool scoping — second MCP server reusing the same code

Refactor `@mcp.tool` modules to a `register(mcp)` pattern so both servers mount the same functions:
- `:8765` (existing, all tools) → `arth` — unchanged behavior.
- `:8766` (new) → `tax_tools` + `knowledge_search` only → `arth-tax`.

### Schema awareness — one schema tool, edit via existing tools (`tax/schema.py` built)

- **`tax/schema.py` (built)** — single source of truth: per section → fields, current values, editable vs read-only, confirmed status, and a **how-to-edit map** pointing at the existing edit tools. Consumed by the `/tax` endpoint and (P6) a single `tax_get_schema` MCP tool.
- **Editing stays through the existing `tax_*` tools** (decision — *no* parallel `tax_set_field`). P6 cleans/expands `tax_update_filing` to cover all fields, driven by `SECTION_FIELD_MAP`.
- *(Supersedes the earlier "generic writer" idea.)*

## Phased Implementation

Two independent streams converge at Phase 6:
- **Engine** (P1→P3): determinism, the gate, fill stubs, re-home into `compute_engine/`.
- **Agent infra** (P4→P5): per-surface selection, tax server + `arth-tax`.
They can run in parallel; **P6–P7 depend on both**. Test gate after each — system shippable at every stop. `[E]`=engine, `[A]`=agent, `[X]`=integration.

### P0 — Spike & baseline `[prep]`
Confirm kiro can't scope individual tools (`@arth-tools/tax_*`) → validates the second-server decision. Snapshot full test suite green as the regression baseline.
**Gate:** scoping decision documented; baseline suite green.

### P1 — `compute_engine/` + the gate `[E]` — ✅ DONE
Created `tax/compute_engine/` (gate + thin re-exports of `engine/`). `compare_regimes(filing, mode)` calls the gate; `preview` ungated (live comparison), `final` raises `UnconfirmedDataError` on unconfirmed data. Wired: `tax_compute`=preview; **both** export paths recompute `final` — MCP `tax_generate_itr` *and* REST `/tax/itr-json`.
**Met:** golden tests stable; preview unchanged; tax surface green (206), no regressions.

### P2 — Fill the pipeline stubs `[E]` — ✅ DONE
- `reconciler`: real `reconcile` + `Issue`/`IssueSeverity` **migrated into `tax/reconcile/`**; `tax/reconciler.py` now a shim. Checks: 80C/80CCD(1B) over-limit, internal TDS mismatch, unconfirmed sections.
- `validator`: implemented in `tax/validate/`; `tax/engine/validator.py` shim resolves the `tax_generate_itr` import.
- `assembler`: canonical Form 16 merge in `tax/io/apply_form16` (duck-typed); `api/tax.py._apply_form16_to_filing` is a thin delegate. (Docs-dict `assemble()` kept dormant to avoid clobbering manual inputs.)
**Met:** tax folder self-contained (141, 98% cov, 0.15s); integration surface green; no regressions. *(Form16↔AIS source cross-checks deferred — need source provenance carried by the assembler.)*

### P2b — Data-contract hardening (Pydantic boundaries) + gate unification `[E/X]` — IN PROGRESS
Emerged from the "taxation is precise work" requirement — **not** in the original P1/P2, tracked here as a first-class phase (not a digression). Two threads:
- **(a) Gate unification ✅** — `personal_info` (PAN/address/bank) folded into the confirmed-data gate via `get_unconfirmed_personal_sections`; both MCP + REST export enforce it.
- **(b) Pydantic at every boundary** — `tax/contracts.py`; staged rollout (see "Pydantic at every boundary" above): Stage 1 (contracts + schema interface) ✅; Stage 2 (MCP tool inputs) in progress; Stages 3–4 (REST bodies, DB shapes) pending.
**Gate:** each stage non-breaking; contract tests green; tax surface green.

### P3 — Re-home calculators + split output `[E]` (structural, shimmed)
Move calculator/common/old_regime/new_regime bodies into `compute_engine/`; move ITR builders → `tax/output/`. Keep `tax/engine/__init__.py` re-exporting from new paths so **old imports keep working**.
**Gate:** no caller forced to change imports; full suite green before *and* after; `engine/` is now a shim.

### P4 — Per-request agent selection `[A]` — ✅ DONE (code; runtime on VM)
`chat.py`: `/chat/stream` takes an optional `agent` form param; **ACPManager + ConversationRouter registries keyed by agent name** (one kiro subprocess per agent); `_resolve_agent` validates against the allowlist `(arth, arth-test, arth-tax)` and falls back to default. `tests/conftest.py` resets the registries. Frontend: `ui/pages/tax.html` sets `window._chatAgent='arth-tax'`; `ui/static/js/chat.js` appends it to the `/chat/stream` POST → **the Tax tab chat routes to `arth-tax`**, dashboard stays on `arth`. Unit tests: `tests/api/test_chat_agent_selection.py` (3). **Runtime boot (kiro-cli) verified on the VM.**

> **TODO (install-time): start the MCP servers from `install_arth_agent.py`.** The agent install script must boot/ensure the MCP server(s) are running — the main server (`python -m finagent.mcp_server`, :8765) and the **tax server** (`python -m finagent.mcp_server.tax_server`, :8766) — so `arth-tax`'s `@arth-tax-tools` resolves at runtime. Wire this into the install/update flow (systemd unit or the `scripts/update-beta.sh` path on the VM). Noted; implement during P5 wiring.

### P5 — Tax MCP server + `arth-tax` agent `[A]`
**Done — tax MCP server + `arth-tax` agent definition:**
- `mcp_server/tax_server.py` (FastMCP, :8766, name `arth-tax-tools`). Tools are **thin** — take Pydantic input models (`FieldUpdate`, `SectionConfirmInput`) so FastMCP auto-generates the schema + validates — and delegate to `tax/service.py`. Shares the service with the main server → no logic drift. Tests: `tests/mcp_server/test_tax_server.py`.
- `agent/arth-tax/` — `agent.json` (mcpServers→:8766, `@arth-tax-tools`+web+read+shell, **taxation skill only**), `soul.md` (tax-specialist persona + inviolable rules), `steering/{tax-scope,data-boundary,tool-discipline,number-discipline}.md`. `install_arth_agent.py` allows `arth-tax`; install test passes (config materializes: :8766 server, tax skill, soul loaded).
Tax+chat surface green: **408**.
Refactor `@mcp.tool` modules to `register(mcp)`; stand up `:8766` (tax + `knowledge_search` only). New `agent/arth-tax/` (tax soul, taxation skill only, scoped tools incl. `shell`); allow it in `install_arth_agent.py`.
**Gate:** `arth-tax` answers a tax question; cannot see MF/NPS/portfolio tools; `arth` + `:8765` unchanged.

### P5b — Unify MCP + REST over a `tax/` service layer `[A]` — IN PROGRESS
**Decision:** agent capabilities ⊆ backend capabilities ("whatever the agent can do, the backend can too, not vice versa"). Achieve by construction: extract a single application service `tax/service.py` (`start_filing`, `update_fields`, `compute(mode)`, `confirm_section`, `generate_itr`, `get_schema`, `get_source_data`, `check_deductions`). **Both** the `/tax/*` REST endpoints and the MCP tools become thin adapters over it — REST exposes the full surface, MCP exposes the subset the agent should use. They can no longer drift (the drift caused today's export-gate gap).

**Done — `compute` + `generate_itr` unified:** `tax/service.py` owns:
- `compute_filing(user_id, ay, mode)` → assemble→AIS-prepaid→reconcile→`compare_regimes(mode)`→determine-ITR→persist. Both MCP `tax_compute` + REST `/tax/compute` adapt over it.
- `generate_itr(user_id, ay)` → status-check→confirmed-data gate (income + personal)→final recompute→validate→build ITR JSON→persist. Both MCP `tax_generate_itr` + REST `/tax/itr-json` adapt over it. Domain exceptions (`FilingNotFound`/`NotComputed`/`UnconfirmedSections`/`ValidationFailed`/`ITRBuildError`) → each adapter translates to its transport.
- `get_source_data(user_id, ay)` → `SourceData` (most-recent form16 + ais, all others). Both MCP `tax_get_source_data` + REST `/tax/source-data` adapt over it.
Each adapter shed ~30–120 duplicated lines. Service tests in `tests/tax_service/` (8). Consolidated tax surface green: **383**. Three dual-surface ops unified (the highest-value duplication eliminated).
**Remaining (fan-out):** `update_fields` (income edit — absorbs `manual-input` + `tax_update_filing` + REST-body Pydantic Stage 3; the meaty one — flat-dict vs input-type shapes need a field→section map), `start_filing`, `confirm_section`, `check_deductions`, `get_schema` (MCP-only — route for agent⊆backend parity). Adopt the `mcp_tool` decorator + consistent envelope as each tool is thinned.

Then make the agent's job easy — the adapter body does only: auth → call the service → wrap response. Concretely:
- Adopt the existing `mcp_tool` decorator (`context.py:95`) — remove the hand-rolled auth block repeated in every tool.
- Move domain logic out of `tax_tools.py` into `tax/`: `_apply_manual_input` → schema-driven editor in `tax/`; `_build_regime_comparison`/`_estimate_marginal_rate`/`DEDUCTION_LIMITS` → `tax/optimize`+`tax/schema`; `_build_extraction_summary` → `tax/io`.
- One consistent response envelope for all tools (`tax_get_source_data` currently differs).
- Tighten tool descriptions (crisp USE WHEN / DON'T USE WHEN) for first-try tool selection.
- (Edit-coverage completion of `tax_update_filing` is done here too — see P6.)
**Gate:** `mcp_server/test_tax_tools.py` contract tests green (response shape + same tool set); domain logic now unit-tested in `tax/`; no behavior change.

#### Pydantic at every boundary — staged rollout (committed)

**Decision:** taxation is precise work — all data crossing a boundary is validated by Pydantic, not trusted. Tight, structured, maintainable definitions in `tax/contracts.py` (single source, `extra="forbid"`). Done in stages, each non-breaking + tested:

- **Stage 1 — `tax/contracts.py` + schema interface ✅ DONE.** Boundary models defined; `tax/schema.py` builds/validates via them (dict at the wire).
- **Stage 2 — MCP tool inputs (partial).** `tax_confirm_section` → `SectionConfirmInput` ✅ (replaced ~60 lines of hand-rolled checks; `ValidationError`→`_make_error_response`; 4 lock tests). `tax_update_filing` → field-level Pydantic is **bundled with its P6 coverage rewrite** — its `(input_type, values-dict)` shape needs the per-field rewrite to map onto `FieldUpdate` cleanly; forcing it now is a half-fit.
- **Stage 3 — REST request bodies → FOLDED INTO P5b (not standalone).** Finding: `/tax/manual-input` is the REST twin of `tax_update_filing`, and `api/test_tax` has no tests for `/tax/personal-info` or `/tax/house-property`. Converting them now = double-work + touching untested code. So REST bodies become Pydantic *as part of* the P5b unification — both surfaces over one service + one contract, with API tests added there.
- **Stage 4 — domain migration ✅ DONE.** Entire `TaxFiling` family is now Pydantic `BaseModel` (one-import-style swap; `field`→`Field`; properties/methods/enums intact). `tax_ops` (de)serialization collapsed ~130 lines → `model_dump(mode="json")` / `model_validate`; `api/tax.py._serialize` handles `BaseModel`. Behind the round-trip contract test (identical, 17). Remaining sub-item: typed models for persisted `extraction_json` (document SOURCE shape) — minor, deferred.

**Net:** the *independent* interface-contract work (Stages 1–2) is done. "Pydantic everywhere" now = P5b (absorbs REST bodies) + Stage 4 (domain) — no quick standalone stages remain.

**Notes:** already on FastMCP (`mcp.server.fastmcp`), which accepts Pydantic params today — no package swap expected (revisit bundled vs standalone `fastmcp` only if a feature gap appears). Domain models stay dataclasses until Stage 4.

### P6 — Schema awareness `[X]` (needs P5)
Schema logic lives in **`tax/schema.py`** (one source of truth, already built): full sections/fields, current values, editable vs read-only, confirmed status, and a **how-to-edit map** pointing at the existing edit tools. Expose it via a single MCP `tax_get_schema` tool + the `/tax` endpoint. **Editing stays through the existing `tax_*` tools** — clean/expand `tax_update_filing` coverage to all fields; **no separate generic writer**.
**Gate:** agent enumerates full schema in chat; edits a previously-uncovered field via the cleaned `tax_update_filing`; section unconfirms; raw extraction confirmed read-only.

### P7 — Reconciliation read/write loop `[X]` (needs P1, P2, P6)
Agent reads source (read-only) + working (editable), verifies via Python, writes corrections via `tax_set_field`, confirms sections with field judgements, then runs **`final`-mode** gated compute.
**Gate:** upload Form 16 + AIS → reconcile a mismatch → edit → confirm → `final` compute → filed number is engine output over confirmed data.

### P8 — UI synergy cards `[A]`
Implement `renderActionComponent` branches (today only `tax_section_confirmed`): regime comparison, parsed-doc diff, reconciliation mismatch, schema/progress tracker, section-confirm with judgements. Two-way: agent write → form highlight; user edit → posts back for re-verify.
**Gate:** each `ui_component` renders a real card; agent write highlights the field; user edit round-trips.

### P9 — Bind & guardrails `[A]`
Tax tab → `arth-tax`; deep-link from dashboard; internals-probe refused (skill Rule 1); export gate intact.
**Gate:** full filing demo passes; internals probe refused; ITR export blocked until all non-zero sections confirmed.

## Files Changed (by phase)

- **P1 `[E]`:** new `tax/compute_engine/{__init__,gate}.py`; `tax/regime_optimizer.py`, `mcp_server/tools/tax_tools.py` (`mode` param)
- **P2 `[E]`:** `tax/assembler.py`, `tax/reconciler.py` (implement), new `tax/validate/validator.py`; trim `api/tax.py` (`_apply_*` → assembler)
- **P3 `[E]`:** move `tax/engine/*` → `tax/compute_engine/`, `tax/engine/itr*_builder.py` → `tax/output/`; `tax/engine/__init__.py` (shim)
- **P4 `[A]`:** `api/chat.py`, `kiro/acp_manager.py` (registry)
- **P5 `[A]`:** `mcp_server/tools/*.py` (register pattern), new `mcp_server/tax_server.py`, new `agent/arth-tax/{agent.json,soul.md}`, `scripts/install_arth_agent.py`
- **P6 `[X]`:** `mcp_server/tools/tax_tools.py` (+2 tools), `models/tax.py` (schema helpers if needed)
- **P7 `[X]`:** `agent/arth-tax/` skill/soul tuning; no engine change
- **P8 `[A]`:** `ui/static/js/tax.js` (`renderActionComponent`), `ui/static/js/chat.js`
- **P9 `[A]`:** `ui/pages/tax.html` (agent binding), `agent/arth-tax/soul.md`

## Testing Strategy (no-regression contract)

Leans on patterns the suite already uses: golden (`evals/`), structural guards (`structure/test_no_legacy_llm_calls.py`), determinism (`test_section_state_determinism.py`), per-layer contracts (`tax/test_calculator.py`, `storage/test_tax_ops.py`, `mcp_server/test_tax_tools.py`, `api/test_tax.py`). Principle: **pin interfaces with tests written *before* each change** so refactors are provably behavior-preserving.

Three safety nets:
1. **Characterization (golden)** — `tax/test_engine_golden.py`: fixtures (salary-only, F&O, capgains, all-heads, surcharge edge, 87A boundary) → frozen `TaxComputation` outputs. P1 (gate) and P3 (re-home) must reproduce **byte-identical**. Committed *before* the change.
2. **Contract tests** — storage round-trip incl. `section_confirmations`; MCP tool response shapes + same-tool-set-registers; API endpoints. Internals change, interface pinned.
3. **Structural guards** (mirror `test_no_legacy_llm_calls.py`) — `compute_engine` imports no connectors/storage/api; no LLM in `compute_engine`/tax tools; `final` reads `section_confirmations`; source layer has no UPDATE path.

Per-phase: tests written first, full suite green at every gate, **additive-only (never delete a test)**. Agent behavior (P5, P9) guarded by `evals/golden/` cases. P1 & P3 require the golden snapshot committed before the refactor.

## Known gaps (tracked, from full-surface sweep)

- **[FIXED] REST export gate.** `/tax/itr-json` now recomputes `mode="final"` like the MCP `tax_generate_itr` — both export paths enforce confirmed-data.
- **Dual surface duplication.** 12 `/tax/*` REST endpoints mirror the MCP tools (`manual-input`≈`tax_update_filing`, `/tax/compute`≈`tax_compute`, `/tax/itr-json`≈`tax_generate_itr`). P5b thin-adapter cleanup must cover **both** so they call the same `tax/` functions and can't drift (that drift caused the gate gap above).
- **ITR-3 / ITR-4 unsupported.** `determine_itr_form` only returns ITR-1/2; engine computes F&O (business) + freelance (44ADA) but there's no ITR-3/ITR-4 form selection or builder. Scope decision needed (MVP = salaried/cap-gains only?).
- **`personal_info` confirm is separate + ungated.** `PersonalInfo.confirmed_sections` (identity/address/bank) is disjoint from `section_confirmations`; not covered by the gate, `schema.py`, `validate`, or `reconcile`. Decide whether PAN/bank/address join the confirmed-data invariant.
- **Smaller:** `schema.py` ignores richer `FILING_SECTIONS` metadata (treatment/ITR schedule); two parse tools overlap (`parse_docs` + `tax_parse_document` — consolidate in P5b); `_estimate_marginal_rate` hardcodes old slabs (P5b); ~~`tests/tax/verify_all_scenarios.py` empty leftover~~ ✅ deleted.
- **[FIXED] connector test isolation + Extract/Decide split.** Refactored `bank_interest` + `form16`: a single `_extract_pdf_text` (real pdfplumber — the only I/O) + **pure decision functions** (`_is_bank_cert`, `_bank_name_from_text`, `_has_form16_markers`) tested directly with text strings. Removed the global `sys.modules` pdfplumber mock entirely (we don't mock an installed dep). Suite now order-independent (375 passed together). Principle: a connector only *extracts* (I/O) and *decides* document-type/field-values; tax semantics live downstream.

## What we deliberately do NOT do

- No subagent/orchestrator infra (kiro unsupported, surfaces already separate).
- No removal of `tax_update_filing`; no changes to `:8765` / `arth` behavior.
- No LLM in computation. Agent never overrides engine arithmetic — it edits inputs, the engine recomputes.
- No change to the source (read-only) layer's immutability.
- No big-bang folder move — `compute_engine/` is built alongside `engine/`, which deprecates only when unreferenced.
