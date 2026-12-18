"""Keep one message per channel and purpose current.

The stored-message pattern (``intel.tasks.sync_intel_task_post``): one worker
claims the board under its row lock and calls Discord outside it. Another
that finds the claim leaves, and the sender renders again before letting go,
so a change made during a send is not lost.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from requests import HTTPError

from discord.client import DiscordClient
from discord.models import (
    DiscordBoard,
    DiscordChannelSubscription as Subscription,
)
from discord.outbox import on_commit_enqueue
from discord.subscriptions.registry import provider_for
from discord.subscriptions.render import render

logger = logging.getLogger(__name__)

BOARD_PURPOSES = (
    Subscription.Purpose.SCHEDULE,
    Subscription.Purpose.TIMERBOARD,
)
# A claim older than this belongs to a worker that died.
SEND_CLAIM = timedelta(minutes=5)


def queue_boards(purposes) -> None:
    """Refresh every board of these purposes after commit. Unchanged ones
    cost no Discord call."""
    # pylint: disable-next=import-outside-toplevel
    from discord.tasks import refresh_board as task

    for purpose in purposes:
        channels = set(
            Subscription.objects.filter(purpose=purpose).values_list(
                "channel__channel_id", flat=True
            )
        )
        channels.update(
            DiscordBoard.objects.filter(purpose=purpose).values_list(
                "channel_id", flat=True
            )
        )
        for channel_id in sorted(channels):
            on_commit_enqueue(
                task,
                (channel_id, str(purpose)),
                context=f"{purpose} board in {channel_id}",
                countdown=2,
            )


def _digest(payload: dict) -> str:
    # The "Updated" footer changes every run; leave it out of the hash.
    stable = dict(payload)
    stable["content"] = payload["content"].rsplit("\n-# Updated", 1)[0]
    return hashlib.sha256(
        json.dumps(stable, sort_keys=True).encode()
    ).hexdigest()


def _rows(channel_id: int, purpose: str):
    return Subscription.objects.filter(
        channel__channel_id=channel_id, purpose=purpose
    )


def _keep_as_posted(channel_id: int, purpose: str) -> bool:
    """With nothing to render: a paused channel or a finished campaign keeps
    its message; otherwise it goes."""
    provider = provider_for(purpose)
    return any(
        row.paused_at is not None or provider.frozen(row)
        for row in _rows(channel_id, purpose).select_related(
            "campaign", "corporation"
        )
    )


def refresh_board(channel_id: int, purpose: str, client=None) -> None:
    client = client or DiscordClient()
    claim, sent = None, None
    while True:  # ends once a render finds nothing new to send
        with transaction.atomic():
            DiscordBoard.objects.get_or_create(
                channel_id=channel_id, purpose=purpose
            )
            board = DiscordBoard.objects.select_for_update().get(
                channel_id=channel_id, purpose=purpose
            )
            if (
                board.claimed_at not in (None, claim)
                and board.claimed_at > timezone.now() - SEND_CLAIM
            ):
                return
            payload = render(channel_id, purpose)
            if payload is None:
                if _keep_as_posted(channel_id, purpose):
                    _let_go(board)
                    return
            else:
                digest = _digest(payload)
                unchanged = (
                    board.message_id
                    and board.content_hash == digest
                    and not board.extra_message_ids
                )
                if unchanged or digest == sent:
                    _let_go(board)
                    return
            claim = board.claimed_at = timezone.now()
            board.save(update_fields=["claimed_at", "updated_at"])
        try:
            if payload is None:
                _remove(board, client)
                return
            _send(board, payload, digest, client)
        except Exception as error:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Could not update the %s board in channel %s",
                purpose,
                channel_id,
                exc_info=True,
            )
            _rows(channel_id, purpose).update(last_error=_describe(error))
            _release(board, claim)
            return
        _rows(channel_id, purpose).update(
            last_error="", last_posted_at=timezone.now()
        )
        sent = digest


def _let_go(board) -> None:
    # A board that never posted anything is not worth keeping.
    if board.message_id is None and not _rows(
        board.channel_id, board.purpose
    ).exists():
        board.delete()
        return
    board.claimed_at = None
    board.save(update_fields=["claimed_at", "updated_at"])


def _release(board, claim) -> None:
    DiscordBoard.objects.filter(pk=board.pk, claimed_at=claim).update(
        claimed_at=None
    )


def _describe(error: Exception) -> str:
    response = getattr(error, "response", None)
    if response is not None:
        return f"Discord refused the message ({response.status_code})."
    return f"Could not reach Discord ({type(error).__name__})."


def _delete(client, channel_id: int, message_id: int) -> None:
    try:
        client.delete_message(channel_id, message_id)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.info(
            "Message %s in channel %s already gone", message_id, channel_id
        )


def _remove(board, client) -> None:
    for message_id in [board.message_id, *board.extra_message_ids]:
        if message_id:
            _delete(client, board.channel_id, message_id)
    board.delete()


def _adopt(board, client) -> None:
    """The alliance #schedule used to be wiped and posted again on every
    change. Before its first kept message, remove what the bot left there,
    never what anyone else wrote. Other channels also hold pings and intel,
    so nothing is removed from them."""
    if (
        board.purpose != Subscription.Purpose.SCHEDULE
        or not _rows(board.channel_id, board.purpose)
        .filter(owner=Subscription.Owner.ALLIANCE)
        .exists()
    ):
        return
    bot_id = str(client.get_bot_user()["id"])
    for message in client.get_messages(board.channel_id):
        if str(message.get("author", {}).get("id")) == bot_id:
            _delete(client, board.channel_id, int(message["id"]))


def _send(board, payload: dict, digest: str, client) -> None:
    for message_id in board.extra_message_ids:
        _delete(client, board.channel_id, message_id)
    board.extra_message_ids = []
    if board.message_id and board.content_hash != digest:
        try:
            client.update_message(
                board.channel_id, board.message_id, payload=payload
            )
        except HTTPError as error:
            if error.response is None or error.response.status_code != 404:
                raise
            # Someone deleted the message: post a new one.
            board.message_id = None
    elif not board.message_id:
        _adopt(board, client)
    if not board.message_id:
        message = client.create_message(
            board.channel_id, payload=payload
        ).json()
        board.message_id = int(message["id"])
    board.content_hash = digest
    board.save(
        update_fields=[
            "message_id",
            "content_hash",
            "extra_message_ids",
            "updated_at",
        ]
    )
