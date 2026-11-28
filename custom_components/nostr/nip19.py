"""Minimal NIP-19 (bech32) helpers for npub / nprofile handling.

See https://github.com/nostr-protocol/nips/blob/master/19.md
"""

from __future__ import annotations

import re

_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_GENERATOR = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
_HEX_PUBKEY = re.compile(r"^[0-9a-f]{64}$")


class InvalidNostrKey(ValueError):
    """Raised when a key cannot be decoded."""


def _polymod(values: list[int]) -> int:
    chk = 1
    for value in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ value
        for i in range(5):
            chk ^= _GENERATOR[i] if ((top >> i) & 1) else 0
    return chk


def _hrp_expand(hrp: str) -> list[int]:
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data: list[int], frombits: int, tobits: int, pad: bool) -> list[int]:
    acc = 0
    bits = 0
    ret: list[int] = []
    maxv = (1 << tobits) - 1
    for value in data:
        if value < 0 or value >> frombits:
            raise InvalidNostrKey("Invalid data value")
        acc = (acc << frombits) | value
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            ret.append((acc >> bits) & maxv)
    if pad:
        if bits:
            ret.append((acc << (tobits - bits)) & maxv)
    elif bits >= frombits or ((acc << (tobits - bits)) & maxv):
        raise InvalidNostrKey("Invalid padding")
    return ret


def bech32_decode(value: str) -> tuple[str, bytes]:
    """Decode a bech32 string into (hrp, payload bytes)."""
    if value.lower() != value and value.upper() != value:
        raise InvalidNostrKey("Mixed case")
    value = value.lower()
    pos = value.rfind("1")
    if pos < 1 or pos + 7 > len(value):
        raise InvalidNostrKey("Invalid separator position")
    hrp = value[:pos]
    try:
        data = [_CHARSET.index(c) for c in value[pos + 1 :]]
    except ValueError as err:
        raise InvalidNostrKey("Invalid character") from err
    if _polymod(_hrp_expand(hrp) + data) != 1:
        raise InvalidNostrKey("Invalid checksum")
    return hrp, bytes(_convertbits(data[:-6], 5, 8, False))


def bech32_encode(hrp: str, payload: bytes) -> str:
    """Encode bytes as bech32 with the given human readable part."""
    data = _convertbits(list(payload), 8, 5, True)
    polymod = _polymod(_hrp_expand(hrp) + data + [0] * 6) ^ 1
    checksum = [(polymod >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_CHARSET[d] for d in data + checksum)


def _pubkey_from_nprofile(payload: bytes) -> str:
    i = 0
    while i + 2 <= len(payload):
        tlv_type, length = payload[i], payload[i + 1]
        value = payload[i + 2 : i + 2 + length]
        if len(value) != length:
            break
        if tlv_type == 0 and length == 32:
            return value.hex()
        i += 2 + length
    raise InvalidNostrKey("nprofile has no pubkey")


def normalize_pubkey(value: str) -> str:
    """Return the hex pubkey for an npub, nprofile or hex string."""
    value = value.strip()
    if value.startswith("nostr:"):
        value = value[len("nostr:") :]
    if _HEX_PUBKEY.match(value.lower()):
        return value.lower()
    hrp, payload = bech32_decode(value)
    if hrp == "npub":
        if len(payload) != 32:
            raise InvalidNostrKey("npub must contain 32 bytes")
        return payload.hex()
    if hrp == "nprofile":
        return _pubkey_from_nprofile(payload)
    if hrp == "nsec":
        raise InvalidNostrKey("Private keys (nsec) are not accepted")
    raise InvalidNostrKey(f"Unsupported key type: {hrp}")


def pubkey_to_npub(pubkey: str) -> str:
    """Encode a hex pubkey as npub."""
    return bech32_encode("npub", bytes.fromhex(pubkey))
