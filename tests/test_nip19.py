"""Tests for NIP-19 helpers."""

import pytest

from custom_components.nostr.nip19 import (
    InvalidNostrKey,
    bech32_encode,
    normalize_pubkey,
    pubkey_to_npub,
)

FIATJAF_HEX = "3bf0c63fcb93463407af97a5e5ee64fa883d107ef9e558472c4eb9aaaefa459d"
FIATJAF_NPUB = "npub180cvv07tjdrrgpa0j7j7tmnyl2yr6yr7l8j4s3evf6u64th6gkwsyjh6w6"


def test_npub_roundtrip() -> None:
    """Known npub decodes to the known hex key and back."""
    assert normalize_pubkey(FIATJAF_NPUB) == FIATJAF_HEX
    assert pubkey_to_npub(FIATJAF_HEX) == FIATJAF_NPUB


@pytest.mark.parametrize(
    "value",
    [FIATJAF_HEX, FIATJAF_HEX.upper(), f"nostr:{FIATJAF_NPUB}", f"  {FIATJAF_NPUB} "],
)
def test_accepted_formats(value: str) -> None:
    """Hex, uppercase hex, nostr: URIs and whitespace are accepted."""
    assert normalize_pubkey(value) == FIATJAF_HEX


def test_nprofile() -> None:
    """The pubkey is extracted from an nprofile TLV."""
    relay = b"wss://r.x.com"
    payload = (
        bytes([0, 32]) + bytes.fromhex(FIATJAF_HEX) + bytes([1, len(relay)]) + relay
    )
    assert normalize_pubkey(bech32_encode("nprofile", payload)) == FIATJAF_HEX


@pytest.mark.parametrize(
    "value",
    [
        "",
        "npub1invalid",
        FIATJAF_NPUB[:-1] + "q",  # bad checksum
        bech32_encode("nsec", bytes(32)),
        bech32_encode("note", bytes(32)),
        bech32_encode("npub", bytes(31)),
    ],
)
def test_invalid(value: str) -> None:
    """Invalid or unsupported keys are rejected."""
    with pytest.raises(InvalidNostrKey):
        normalize_pubkey(value)
