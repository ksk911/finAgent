"""Assembler — merges all parsed data sources into a unified TaxFiling.

Combines Form 16, bank certificates, CG statements, stock P&L, AIS data,
and manual user inputs into a single TaxFiling dataclass for computation.
"""

from __future__ import annotations

from finagent.models.tax import TaxFiling


def assemble(
    user_id: int,
    parsed_documents: list[dict],
    manual_inputs: dict | None = None,
    clarifications: dict | None = None,
) -> TaxFiling:
    """Merge all data sources into a complete TaxFiling.

    Args:
        user_id: The authenticated user's ID.
        parsed_documents: List of extraction results from connectors.
        manual_inputs: User-provided values (interest, rent, CG amounts).
        clarifications: Answers to follow-up questions from reconciler.

    Returns:
        A TaxFiling with all available data populated and ITR form determined.
    """
    # TODO: Implement in task 5.2
    raise NotImplementedError("assemble() will be implemented in task 5.2")
