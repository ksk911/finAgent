"""Confirmation gate for the deterministic compute engine.

Enforces the invariant: the FILED tax number may only be computed from
working-layer data the user has confirmed — i.e. every non-zero section is
present in ``filing.section_confirmations``.

Two modes:
- ``"preview"`` — compute on the working layer as-is (live what-if / regime
  comparison during reconciliation). Result is provisional.
- ``"final"``  — ``confirmed_view()`` runs first and raises
  ``UnconfirmedDataError`` if any non-zero section is unconfirmed. Feeds ITR
  generation.

SKELETON: ``confirmed_view`` and the mode contract are defined and working
here (they reuse the existing ``section_confirmations`` machinery — no new
tag, no schema change). Routing the engine entrypoints
(``regime_optimizer`` / ``tax_compute``) THROUGH this gate is plan Phase P1,
behind golden characterization tests. Until then this module is importable
but not on the live compute path.

See ``tax/ARCHITECTURE.md`` and ``docs/TAX_AGENT_PLAN.md``.
"""

from __future__ import annotations

from typing import Literal

from finagent.models.tax import TaxFiling

Mode = Literal["preview", "final"]


class UnconfirmedDataError(Exception):
    """Raised when ``final``-mode compute is attempted on unconfirmed data."""

    def __init__(self, unconfirmed: list[str]):
        self.unconfirmed = unconfirmed
        super().__init__(
            "Cannot compute filed tax — unconfirmed non-zero section(s): "
            + ", ".join(unconfirmed)
        )


def confirmed_view(filing: TaxFiling) -> TaxFiling:
    """Return ``filing`` iff everything required to file is confirmed, else raise.

    Unifies the two confirmation surfaces into one gate:
    - income/deduction sections (``get_unconfirmed_sections``), and
    - personal info — PAN/identity, address, bank (``get_unconfirmed_personal_sections``).

    This is the single point that makes "the filed number comes only from
    confirmed data" structural rather than a convention, and the same surface
    both the MCP and REST export paths go through.
    """
    unconfirmed = filing.get_unconfirmed_sections() + filing.get_unconfirmed_personal_sections()
    if unconfirmed:
        raise UnconfirmedDataError(unconfirmed)
    return filing


def gated(filing: TaxFiling, mode: Mode) -> TaxFiling:
    """Apply the mode contract and return the filing to compute on.

    - ``preview`` → returns the working layer unchanged (provisional).
    - ``final``   → returns ``confirmed_view(filing)`` (raises if unconfirmed).
    """
    if mode not in ("preview", "final"):
        raise ValueError(f"mode must be 'preview' or 'final', got {mode!r}")
    return filing if mode == "preview" else confirmed_view(filing)
