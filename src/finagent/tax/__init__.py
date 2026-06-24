"""Tax package for Arth's digital CA — layered by concern.

Layers (see ARCHITECTURE.md):
    io/             SOURCE → working filing (assembler)
    reconcile/      discrepancy detection (advisory)
    compute_engine/ deterministic, confirmed-input-only tax engine + gate
    optimize/       regime selection
    output/         ITR JSON serialization
    validate/       pre-export checks
    schema.py       full data schema + how-to-edit (one source of truth)

Importers reference the specific submodule they need (e.g.
``finagent.tax.compute_engine``); the package root intentionally re-exports
nothing, so layer subpackages never collide with top-level names.
"""
