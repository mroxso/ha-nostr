"""Tests for statistics computation."""

import json

from custom_components.nostr.stats import (
    build_queries,
    compute_stats,
    is_reply,
    zap_amount_msat,
)

from .conftest import ALICE, BOB, ZAPPER_SERVICE, make_event

SINCE = 1_700_000_000
TODAY = SINCE + 100
YESTERDAY = SINCE - 100


def zap_receipt(recipient: str, sender: str, bolt11: str, created_at: int = TODAY):
    """Build a zap receipt."""
    request = {"pubkey": sender, "kind": 9734, "tags": [["amount", "999000"]]}
    return make_event(
        ZAPPER_SERVICE,
        9735,
        created_at,
        [
            ["p", recipient],
            ["P", sender],
            ["bolt11", bolt11],
            ["description", json.dumps(request)],
        ],
    )


def test_is_reply() -> None:
    """NIP-10 marked and positional e tags."""
    assert not is_reply(make_event(ALICE, 1, TODAY))
    assert is_reply(make_event(ALICE, 1, TODAY, [["e", "x", "", "root"]]))
    assert is_reply(make_event(ALICE, 1, TODAY, [["e", "x", "", "reply"]]))
    assert is_reply(make_event(ALICE, 1, TODAY, [["e", "x"]]))
    assert not is_reply(make_event(ALICE, 1, TODAY, [["e", "x", "", "mention"]]))
    assert not is_reply(make_event(ALICE, 1, TODAY, [["q", "x"]]))


def test_zap_amount_fallback() -> None:
    """Amount comes from bolt11, or the zap request if bolt11 is unusable."""
    assert zap_amount_msat(zap_receipt(ALICE, BOB, "lnbc10u1pqq")) == 1_000_000
    assert zap_amount_msat(zap_receipt(ALICE, BOB, "garbage")) == 999_000


def test_build_queries() -> None:
    """One paginated query per category plus a last-note query per npub."""
    queries = build_queries([ALICE, BOB], SINCE)
    assert len(queries) == 6
    assert queries[1].filter["#p"] == [ALICE, BOB]
    assert queries[2].filter["#P"] == [ALICE, BOB]
    assert all(q.paginate for q in queries[:3])


def test_compute_stats() -> None:
    """Every counter is computed from a realistic event mix."""
    events = [
        # Alice's own activity.
        make_event(ALICE, 1, TODAY, content="gm"),
        make_event(ALICE, 1, TODAY + 1, [["e", "x", "", "reply"], ["p", BOB]]),
        make_event(ALICE, 1111, TODAY + 2),
        make_event(ALICE, 1, YESTERDAY),  # Only counts for last_note.
        make_event(ALICE, 7, TODAY, [["e", "x"], ["p", BOB]], "+"),
        make_event(ALICE, 6, TODAY, [["e", "x"], ["p", BOB]]),
        make_event(ALICE, 3, YESTERDAY, [["p", BOB], ["p", "d" * 64], ["p", BOB]]),
        make_event(ALICE, 0, YESTERDAY, content=json.dumps({"name": "alice"})),
        make_event(ALICE, 0, YESTERDAY - 5, content=json.dumps({"name": "old"})),
        # Received by Alice.
        make_event(BOB, 7, TODAY, [["e", "x"], ["p", BOB], ["p", ALICE]], "🤙"),
        make_event(BOB, 7, TODAY, [["e", "y"], ["p", ALICE]], "+"),
        make_event(BOB, 7, TODAY, [["e", "z"], ["p", ALICE]], "-"),
        make_event(BOB, 7, TODAY, [["e", "w"], ["p", ALICE], ["p", BOB]], "+"),
        make_event(ALICE, 7, TODAY, [["e", "v"], ["p", ALICE]], "+"),  # Self.
        make_event(BOB, 7, YESTERDAY, [["e", "u"], ["p", ALICE]], "+"),
        make_event(BOB, 6, TODAY, [["e", "x"], ["p", ALICE]]),
        make_event(BOB, 1, TODAY, [["p", ALICE]]),
        make_event(BOB, 1111, TODAY, [["p", ALICE]]),
        zap_receipt(ALICE, BOB, "lnbc21u1pqq"),
        zap_receipt(ALICE, BOB, "lnbc1u1pqq"),
        zap_receipt(ALICE, BOB, "lnbc5u1pqq", YESTERDAY),
        zap_receipt(ALICE, ALICE, "lnbc9u1pqq"),  # Self-zap is ignored.
        zap_receipt(BOB, ALICE, "lnbc3u1pqq"),
    ]
    stats = compute_stats([ALICE], events, SINCE)
    alice = stats[ALICE]

    assert alice.posts == 1
    assert alice.comments == 2
    assert alice.reactions_given == 2
    assert alice.reposts_given == 1
    assert alice.following == 2
    assert alice.profile.name == "alice"
    assert alice.last_note_at is not None
    assert int(alice.last_note_at.timestamp()) == TODAY + 1

    assert alice.likes_received == 2
    assert alice.dislikes_received == 1
    assert alice.reaction_emojis == {"🤙": 1, "+": 1}
    assert alice.reposts_received == 1
    assert alice.mentions_received == 2
    assert alice.zaps_received == 2
    assert alice.zaps_received_sats == 2_200
    assert alice.largest_zap_sats == 2_100
    assert alice.zaps_sent == 1
    assert alice.zaps_sent_sats == 300


def test_untracked_pubkeys_ignored() -> None:
    """Events for other pubkeys never create entries."""
    stats = compute_stats([ALICE], [make_event(BOB, 1, TODAY)], SINCE)
    assert set(stats) == {ALICE}
    assert stats[ALICE].posts == 0
    assert stats[ALICE].following is None
