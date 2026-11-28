"""Tests for BOLT11 amount parsing."""

import pytest

from custom_components.nostr.bolt11 import bolt11_amount_msat


@pytest.mark.parametrize(
    ("invoice", "msat"),
    [
        ("lnbc2500u1pvjluezpp5qqqsyqcyq5rqwzqfqqqsyqcyq", 250_000_000),
        ("lnbc21m1pqqqqqq", 2_100_000_000),
        ("lnbc10n1pqqqqqq", 1_000),
        ("lnbc20p1pqqqqqq", 2),
        ("lnbc11pqqqqqq", 100_000_000_000),
        ("LNBC2500U1PVJLUEZ", 250_000_000),
        ("lightning:lnbc10n1pqqqqqq", 1_000),
        ("lntb5u1pqqqqqq", 500_000),
        ("lnbcrt7u1pqqqqqq", 700_000),
    ],
)
def test_amounts(invoice: str, msat: int) -> None:
    """Amounts are read from the human readable part."""
    assert bolt11_amount_msat(invoice) == msat


@pytest.mark.parametrize(
    "invoice", ["lnbc1pvjluezpp5", "lnbc15p1pqqqq", "notaninvoice", "lnxx10u1pqq", ""]
)
def test_no_amount(invoice: str) -> None:
    """Invoices without a usable amount return None."""
    assert bolt11_amount_msat(invoice) is None
