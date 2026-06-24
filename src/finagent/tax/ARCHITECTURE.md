# `tax/` module architecture

The folder layout *is* the trust boundary. Each layer has one job. Full
rationale + phased migration: `docs/TAX_AGENT_PLAN.md`.

```
tax/
  io/             SOURCE → movement only, zero tax logic   (assembler: raw → working)   [skeleton]
  reconcile/      discrepancy detection → Issues (ADVISORY)                              [skeleton]
  compute_engine/ THE deterministic engine. PURE. confirmed-input-only.                 [skeleton + gate]
                  gate.py = confirmed-data invariant; re-exports engine/ for now
  optimize/       regime selection (runs compute_engine twice, picks)                    [skeleton]
  output/         ITR JSON serialization only, zero tax decisions                        [skeleton]
  validate/       pre-export checks                                                      [skeleton]

  engine/         EXISTING pure calculators (calculator/common/old_regime/new_regime
                  + itr builders). Untouched. Re-homed into compute_engine/ + output/
                  in Phase P3; becomes a back-compat shim.
  assembler.py    EXISTING stub → moves to io/ in P2
  reconciler.py   EXISTING stub → moves to reconcile/ in P2
  regime_optimizer.py  EXISTING → moves to optimize/ in P3
```

## Layer rights

| Layer | Storage | Who writes | Deterministic | Agent rights |
|-------|---------|-----------|---------------|--------------|
| Source | `tax_documents.extraction_json` | connectors at upload | n/a | read-only (no write path) |
| Working | `tax_filings.data` (`TaxFiling`) | agent edits, user confirms | no — judgment | read + write (logged, unconfirms) |
| Compute | `tax/compute_engine/` | nobody by hand | 100% | call only — never authors the number |
| Output | `tax/output/` | pure serialization | yes | call only |

## Status

This is a **skeleton** (additive scaffolding). Nothing here is wired into the
live compute path yet, and no existing file was moved — `engine/` and all
current imports are unchanged. Layers fill in per the plan's phases; the
structure is committed now so future design changes slot into real homes.
