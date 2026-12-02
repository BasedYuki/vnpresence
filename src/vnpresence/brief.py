"""The "At a glance" card at the top of a game's page.

Four short things, all from what is already on this computer (the VNDB cache,
the reading history, the journal, the route note) - nothing is fetched to
draw it:

* two or three lines of what the novel is, spoilers left out;
* VNDB's facts: length, rating, developer, year;
* where you are: status, hours against VNDB's average, routes, last played;
* where you left off: the route you are on and the next one not finished.

A private or 18+ game's card keeps only the reader's own facts. Nothing from
VNDB that would say which novel it is goes on a screen that may be streamed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import stats
from .journal import Journal
from .library_view import format_last_played
from .models import GameMetadata, GameProfile
from .playtime import Entry
from .status import effective, label
from .vndb import about_text

#: Long enough for two or three sentences, short enough to stay a glance.
SUMMARY_CHARS = 280


@dataclass
class Brief:
    summary: str = ""
    facts: list[tuple[str, str]] = field(default_factory=list)
    progress: list[tuple[str, str]] = field(default_factory=list)
    left_off: str = ""


def summary(metadata: GameMetadata | None, limit: int = SUMMARY_CHARS) -> str:
    """The first sentences of VNDB's description, spoilers removed, cut at a
    sentence end when one is close enough and at a word otherwise."""
    if metadata is None:
        return ""
    text = about_text(metadata.about) or (metadata.description or "")
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    ends = [m.end() for m in re.finditer(r"[.!?。！？](?=\s|$)", cut)]
    if ends and ends[-1] >= limit * 0.45:
        return cut[:ends[-1]].strip()
    return cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"


def build(profile: GameProfile, metadata: GameMetadata | None, entry: Entry | None,
          journal: Journal, note: str | None, *, hide: bool = False) -> Brief:
    entry = entry or Entry()
    out = Brief()
    if metadata is not None and not hide:
        out.summary = summary(metadata)
        if metadata.length:
            out.facts.append(("Length", metadata.length))
        if metadata.rating:
            out.facts.append(("VNDB rating", f"{metadata.rating:.2f}".rstrip("0").rstrip(".")
                              + " / 10"))
        if metadata.developers:
            out.facts.append(("Developer", ", ".join(metadata.developers[:2])))
        if metadata.released and metadata.released[:4].isdigit():
            out.facts.append(("Released", metadata.released[:4]))

    out.progress.append(("Status", label(effective(profile, entry.seconds))))
    played = stats.format_clock(entry.seconds) if entry.seconds else "Not yet"
    average = getattr(metadata, "length_minutes", None) if not hide else None
    progress = stats.progress(entry.seconds, average)
    if progress is not None and entry.seconds:
        played += f"  ·  {progress.percent}% of ~{progress.average_seconds / 3600:.0f}h"
    out.progress.append(("Played", played))
    done, total = journal.progress()
    if total:
        out.progress.append(("Routes", f"{done} / {total}"))
    out.progress.append(("Last played", format_last_played(entry.last_played)))

    out.left_off = left_off(journal, note)
    return out


def left_off(journal: Journal, note: str | None) -> str:
    """"On Kurisu's route · next: Mayuri" - or "" when there is nothing to say."""
    note = (note or "").strip()
    pending = [r.name for r in journal.routes if not r.done and r.name.lower() != note.lower()]
    bits = []
    if note:
        bits.append(f"On {note}")
    if pending:
        bits.append(f"next: {pending[0]}")
    elif journal.routes and all(r.done for r in journal.routes):
        bits.append("every route finished")
    return "  ·  ".join(bits)
