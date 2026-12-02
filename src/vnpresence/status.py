"""Where a reader is with each game: the backlog, and everything after it.

Six statuses, chosen for visual novels rather than borrowed from a game
tracker:

* **Backlog** - on the shelf, not started. A game can be added this way
  straight from a VNDB search, before there is anything to run.
* **Playing** - being read.
* **Finished** - reached an ending.
* **Completed** - everything: every route, every ending. When the last route
  in the journal is ticked the page *offers* this; it is never set silently.
* **On hold** (``stalled``) and **Dropped**.

A profile that never had one chosen stores nothing, and :func:`effective`
reads it as playing when there is time on it and backlog when there is not.
That is what lets a library from before 0.19 open with sensible statuses and
no migration step.

Pure logic, no Tk, so the library, the header counters, the Stats window and
the tests agree.
"""

from __future__ import annotations

import datetime as _dt

from .models import GAME_STATUSES, GameProfile

BACKLOG, PLAYING, FINISHED, COMPLETED, STALLED, DROPPED = (
    "backlog", "playing", "finished", "completed", "stalled", "dropped")

LABELS = {
    PLAYING: "Playing",
    BACKLOG: "Backlog",
    FINISHED: "Finished",
    COMPLETED: "Completed",
    STALLED: "On hold",
    DROPPED: "Dropped",
}

#: VNDB's reading labels for each status. Backlog has none on purpose: VNDB's
#: Wishlist means "I do not own it yet", which is not what a backlog is, so
#: the backlog stays on this computer.
VNDB_LABELS = {PLAYING: 1, FINISHED: 2, COMPLETED: 2, STALLED: 3, DROPPED: 4}


def effective(profile: GameProfile, seconds: float | None = 0.0) -> str:
    """The status to show: the chosen one, or what the reading time implies."""
    if profile.status in GAME_STATUSES:
        return profile.status
    return PLAYING if (seconds or 0) > 0 else BACKLOG


def label(status: str) -> str:
    return LABELS.get(status, status.title())


def _today(today: _dt.date | None) -> str:
    return (today or _dt.date.today()).isoformat()


def change(profile: GameProfile, new: str, today: _dt.date | None = None) -> bool:
    """Set the status and stamp the date it first got there. True if it changed.

    The dates are first-time only: reading a finished novel again does not
    move the day it was finished, and the Stats window counts it in the year
    it really was.
    """
    if new not in GAME_STATUSES:
        raise ValueError(f"not a status: {new!r}")
    if profile.status == new:
        return False
    profile.status = new
    stamp = _today(today)
    if new in (PLAYING, FINISHED, COMPLETED) and not profile.started_at:
        profile.started_at = stamp
    if new in (FINISHED, COMPLETED) and not profile.finished_at:
        profile.finished_at = stamp
    if new == COMPLETED and not profile.completed_at:
        profile.completed_at = stamp
    return True


def on_session_start(profile: GameProfile, seconds: float | None = 0.0,
                     today: _dt.date | None = None) -> bool:
    """Starting a backlog game makes it a game being played. True if changed.

    Only backlog moves. Opening a finished novel to read one more route, or
    a dropped one to give it another evening, keeps the status the reader set.
    """
    if effective(profile, seconds) != BACKLOG:
        return False
    return change(profile, PLAYING, today)


def offer_completed(profile: GameProfile, routes: tuple[int, int],
                    seconds: float | None = 0.0) -> bool:
    """Every route ticked and it is not marked completed yet: worth asking."""
    done, total = routes
    return total > 0 and done == total and effective(profile, seconds) != COMPLETED


def vndb_label(status: str) -> int | None:
    return VNDB_LABELS.get(status)


def from_vndb(label_id: int | None) -> str | None:
    """VNDB's label as a status here; Finished stays Finished (never guessed
    up to Completed)."""
    return {1: PLAYING, 2: FINISHED, 3: STALLED, 4: DROPPED}.get(label_id or 0)


def can_play(profile: GameProfile) -> bool:
    """A game added to the backlog from VNDB has nothing to run yet."""
    return bool((profile.path or "").strip())
