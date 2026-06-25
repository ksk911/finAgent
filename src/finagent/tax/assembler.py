"""Backward-compat shim — assembler moved to ``finagent.tax.io``.

New code should import from ``finagent.tax.io`` directly.
"""

from finagent.tax.io import assemble

__all__ = ["assemble"]
