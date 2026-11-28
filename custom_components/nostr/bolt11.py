"""Extract the amount from a BOLT11 Lightning invoice.

Only the human readable part is needed to read the amount, so no full
invoice decoding (or signature check) is performed here.
"""

from __future__ import annotations

import re

_HRP = re.compile(r"^ln(bcrt|tbs|bc|tb|sb)(\d+)([munp]?)$")

# Multiplier -> millisatoshis per unit.
_MSAT_PER_UNIT = {
    "": 100_000_000_000,
    "m": 100_000_000,
    "u": 100_000,
    "n": 100,
}


def bolt11_amount_msat(invoice: str) -> int | None:
    """Return the invoice amount in millisatoshis, or None if absent/invalid."""
    invoice = invoice.strip().lower()
    if invoice.startswith("lightning:"):
        invoice = invoice[len("lightning:") :]
    pos = invoice.rfind("1")
    if pos < 1:
        return None
    match = _HRP.match(invoice[:pos])
    if match is None:
        return None
    amount = int(match.group(2))
    multiplier = match.group(3)
    if multiplier == "p":
        # Pico-BTC: 1p = 0.1 msat; must be a multiple of 10.
        if amount % 10:
            return None
        return amount // 10
    return amount * _MSAT_PER_UNIT[multiplier]
