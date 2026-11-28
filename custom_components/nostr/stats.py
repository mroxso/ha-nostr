"""Turn raw Nostr events into per-npub statistics.

Everything here is pure (no I/O) so it is easy to unit test.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
import json
from typing import Any

from .bolt11 import bolt11_amount_msat
from .client import NostrEvent, NostrFilter, Query

KIND_METADATA = 0
KIND_NOTE = 1
KIND_CONTACTS = 3
KIND_REPOST = 6
KIND_REACTION = 7
KIND_GENERIC_REPOST = 16
KIND_COMMENT = 1111
KIND_ZAP_RECEIPT = 9735

AUTHORED_KINDS = [
    KIND_NOTE,
    KIND_REPOST,
    KIND_REACTION,
    KIND_GENERIC_REPOST,
    KIND_COMMENT,
]
RECEIVED_KINDS = [
    KIND_NOTE,
    KIND_REPOST,
    KIND_REACTION,
    KIND_GENERIC_REPOST,
    KIND_COMMENT,
    KIND_ZAP_RECEIPT,
]


@dataclass(slots=True)
class Profile:
    """Subset of kind 0 metadata."""

    name: str | None = None
    display_name: str | None = None
    picture: str | None = None
    nip05: str | None = None
    lud16: str | None = None
    created_at: int = 0


@dataclass(slots=True)
class NpubStats:
    """Statistics for one npub. Counters cover "today" (since local midnight)."""

    posts: int = 0
    comments: int = 0
    reactions_given: int = 0
    reposts_given: int = 0
    likes_received: int = 0
    dislikes_received: int = 0
    reaction_emojis: Counter[str] = field(default_factory=Counter)
    reposts_received: int = 0
    mentions_received: int = 0
    zaps_received: int = 0
    zaps_received_sats: int = 0
    largest_zap_sats: int = 0
    zaps_sent: int = 0
    zaps_sent_sats: int = 0
    following: int | None = None
    contacts_created_at: int = 0
    last_note_at: datetime | None = None
    profile: Profile = field(default_factory=Profile)


def build_queries(pubkeys: list[str], since: int) -> list[Query]:
    """Build the relay queries needed to compute stats for ``pubkeys``."""
    authored: NostrFilter = {
        "authors": pubkeys,
        "kinds": AUTHORED_KINDS,
        "since": since,
    }
    received: NostrFilter = {"#p": pubkeys, "kinds": RECEIVED_KINDS, "since": since}
    zaps_sent: NostrFilter = {
        "#P": pubkeys,
        "kinds": [KIND_ZAP_RECEIPT],
        "since": since,
    }
    metadata: NostrFilter = {
        "authors": pubkeys,
        "kinds": [KIND_METADATA, KIND_CONTACTS],
    }
    queries = [
        Query(authored, paginate=True),
        Query(received, paginate=True),
        Query(zaps_sent, paginate=True),
        Query(metadata),
    ]
    queries.extend(
        Query({"authors": [pk], "kinds": [KIND_NOTE], "limit": 1}) for pk in pubkeys
    )
    return queries


def _tag_values(event: NostrEvent, name: str) -> list[str]:
    return [tag[1] for tag in event["tags"] if len(tag) >= 2 and tag[0] == name]


def _first_tag(event: NostrEvent, name: str) -> str | None:
    values = _tag_values(event, name)
    return values[0] if values else None


def is_reply(event: NostrEvent) -> bool:
    """Return True if a kind 1 note is a reply (NIP-10).

    Marked ``e`` tags with ``root``/``reply`` make it a reply; ``mention`` does
    not. Unmarked ``e`` tags use the deprecated positional scheme, which also
    means reply.
    """
    for tag in event["tags"]:
        if len(tag) >= 2 and tag[0] == "e":
            marker = tag[3] if len(tag) >= 4 else ""
            if marker != "mention":
                return True
    return False


def zap_amount_msat(event: NostrEvent) -> int:
    """Return the amount of a zap receipt (NIP-57) in millisatoshis."""
    if (bolt11 := _first_tag(event, "bolt11")) and (
        amount := bolt11_amount_msat(bolt11)
    ) is not None:
        return amount
    # Fall back to the amount requested in the embedded zap request.
    if description := _first_tag(event, "description"):
        try:
            request = json.loads(description)
            for tag in request.get("tags", []):
                if len(tag) >= 2 and tag[0] == "amount":
                    return int(tag[1])
        except (ValueError, TypeError, AttributeError):
            pass
    return 0


def zap_sender(event: NostrEvent) -> str | None:
    """Return the pubkey that sent a zap."""
    if sender := _first_tag(event, "P"):
        return sender
    if description := _first_tag(event, "description"):
        try:
            request = json.loads(description)
            if isinstance(request, dict) and isinstance(request.get("pubkey"), str):
                return request["pubkey"]
        except ValueError:
            pass
    return None


def _parse_profile(event: NostrEvent) -> Profile | None:
    try:
        data: Any = json.loads(event["content"])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None

    def _str(key: str) -> str | None:
        value = data.get(key)
        return value if isinstance(value, str) and value else None

    return Profile(
        name=_str("name"),
        display_name=_str("display_name") or _str("displayName"),
        picture=_str("picture"),
        nip05=_str("nip05"),
        lud16=_str("lud16"),
        created_at=event["created_at"],
    )


def compute_stats(
    pubkeys: list[str], events: list[NostrEvent], since: int
) -> dict[str, NpubStats]:
    """Compute statistics for each pubkey from a de-duplicated event list."""
    stats = {pk: NpubStats() for pk in pubkeys}

    for event in events:
        kind = event["kind"]
        author = event["pubkey"]
        created_at = event["created_at"]
        today = created_at >= since

        # Things the tracked npub authored.
        if (own := stats.get(author)) is not None:
            if kind == KIND_NOTE:
                note_time = datetime.fromtimestamp(created_at, UTC)
                if own.last_note_at is None or note_time > own.last_note_at:
                    own.last_note_at = note_time
                if today:
                    if is_reply(event):
                        own.comments += 1
                    else:
                        own.posts += 1
            elif kind == KIND_COMMENT and today:
                own.comments += 1
            elif kind == KIND_REACTION and today:
                own.reactions_given += 1
            elif kind in (KIND_REPOST, KIND_GENERIC_REPOST) and today:
                own.reposts_given += 1
            elif kind == KIND_METADATA and created_at > own.profile.created_at:
                if (profile := _parse_profile(event)) is not None:
                    own.profile = profile
            elif kind == KIND_CONTACTS and created_at > own.contacts_created_at:
                own.contacts_created_at = created_at
                own.following = len(set(_tag_values(event, "p")))

        if not today:
            continue

        # Things the tracked npubs received.
        if kind == KIND_ZAP_RECEIPT:
            sender = zap_sender(event)
            amount_sats = zap_amount_msat(event) // 1000
            recipients = set(_tag_values(event, "p"))
            for pk in recipients:
                if (target := stats.get(pk)) is not None and sender != pk:
                    target.zaps_received += 1
                    target.zaps_received_sats += amount_sats
                    target.largest_zap_sats = max(target.largest_zap_sats, amount_sats)
            if (
                sender is not None
                and (zapper := stats.get(sender)) is not None
                and sender not in recipients
            ):
                zapper.zaps_sent += 1
                zapper.zaps_sent_sats += amount_sats
            continue

        if kind == KIND_REACTION:
            # NIP-25: the last p tag is the author of the reacted-to event.
            p_tags = _tag_values(event, "p")
            if p_tags and (target := stats.get(p_tags[-1])) is not None:
                if p_tags[-1] == author:
                    continue
                content = event["content"].strip()
                if content == "-":
                    target.dislikes_received += 1
                else:
                    target.likes_received += 1
                    target.reaction_emojis[content or "+"] += 1
            continue

        for pk in set(_tag_values(event, "p")):
            if pk == author or (target := stats.get(pk)) is None:
                continue
            if kind in (KIND_REPOST, KIND_GENERIC_REPOST):
                target.reposts_received += 1
            elif kind in (KIND_NOTE, KIND_COMMENT):
                target.mentions_received += 1

    return stats
