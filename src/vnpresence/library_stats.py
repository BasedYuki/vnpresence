"""The numbers across the whole library: the header counters and the Stats
window.

Worked out from the profiles, ``playtime.yaml`` and the session logs - all on
this computer, no network - and away from Tk so every figure can be tested.

Honest about history. Per-day time exists from 0.17 and individual sessions
from 0.18; totals from before that were typed in by hand. Anything built from
days or sessions says where its memory starts (``days_since`` /
``sessions_since``) and nothing is ever back-filled to look complete.
"""

from __future__ import annotations

import datetime as _dt
from collections import Counter
from dataclasses import dataclass, field

from . import stats
from .models import GAME_STATUSES, GameProfile
from .playtime import Entry
from .session_log import Session
from .status import COMPLETED, FINISHED, effective


@dataclass
class Counts:
    """The header: how many games, how many of each status, and hours."""

    games: int = 0
    seconds: float = 0.0
    by_status: dict[str, int] = field(default_factory=dict)

    def get(self, status: str) -> int:
        return self.by_status.get(status, 0)

    @property
    def hours(self) -> int:
        return int(self.seconds // 3600)


def counts(profiles: list[GameProfile], history: dict[str, Entry]) -> Counts:
    by_status = {status: 0 for status in GAME_STATUSES}
    seconds = 0.0
    for profile in profiles:
        entry = history.get(profile.id)
        played = entry.seconds if entry else 0.0
        seconds += played
        by_status[effective(profile, played)] += 1
    return Counts(games=len(profiles), seconds=seconds, by_status=by_status)


def with_status(profiles: list[GameProfile], history: dict[str, Entry],
                wanted: str | None) -> list[GameProfile]:
    """The games a filter chip shows; ``None`` or "all" is everything."""
    if not wanted or wanted == "all":
        return list(profiles)
    out = []
    for profile in profiles:
        entry = history.get(profile.id)
        if effective(profile, entry.seconds if entry else 0.0) == wanted:
            out.append(profile)
    return out


# -- the whole library as one reader ----------------------------------------
def merged(history: dict[str, Entry], ids: set[str] | None = None) -> Entry:
    """Every game's per-day time added together, as one Entry - so the
    streak, best day and heatmap maths in :mod:`stats` work unchanged."""
    days: dict[str, float] = {}
    total = 0.0
    sessions = 0
    for game_id, entry in history.items():
        if ids is not None and game_id not in ids:
            continue
        total += entry.seconds
        sessions += entry.sessions
        for day, seconds in entry.days.items():
            days[day] = days.get(day, 0.0) + seconds
    return Entry(seconds=total, sessions=sessions, days=days)


@dataclass
class Overview:
    seconds: float
    games_played: int
    sessions: int
    average_session: float | None
    current_streak: int
    longest_streak: int
    best_day: tuple[_dt.date, float] | None
    days_since: _dt.date | None


def overview(profiles: list[GameProfile], history: dict[str, Entry],
             today: _dt.date | None = None) -> Overview:
    ids = {p.id for p in profiles}
    everything = merged(history, ids)
    played = sum(1 for p in profiles if (history.get(p.id) or Entry()).seconds > 0)
    current, longest = stats.streaks(everything, today)
    average = everything.seconds / everything.sessions if everything.sessions else None
    return Overview(
        seconds=everything.seconds,
        games_played=played,
        sessions=everything.sessions,
        average_session=average,
        current_streak=current,
        longest_streak=longest,
        best_day=stats.best_day(everything),
        days_since=stats.history_since(everything),
    )


def _month_key(day: _dt.date) -> tuple[int, int]:
    return day.year, day.month


def per_month(entry: Entry, months: int = 12, today: _dt.date | None = None,
              ) -> list[tuple[_dt.date, float]]:
    """The last ``months`` calendar months, oldest first, keyed by the 1st."""
    today = today or _dt.date.today()
    keys = []
    year, month = today.year, today.month
    for _ in range(months):
        keys.append((year, month))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    totals = {key: 0.0 for key in keys}
    for text, seconds in entry.days.items():
        try:
            day = _dt.date.fromisoformat(text)
        except ValueError:
            continue
        key = _month_key(day)
        if key in totals:
            totals[key] += float(seconds)
    return [(_dt.date(y, m, 1), totals[(y, m)]) for y, m in reversed(keys)]


def per_year(entry: Entry) -> list[tuple[int, float]]:
    """Seconds read in each year that has any per-day record, oldest first."""
    totals: Counter = Counter()
    for text, seconds in entry.days.items():
        try:
            totals[_dt.date.fromisoformat(text).year] += float(seconds)
        except ValueError:
            continue
    return sorted(totals.items())


# -- when in the week, when in the day -------------------------------------
@dataclass
class Rhythm:
    weekdays: list[float]  # Monday first, seconds counted
    hours: list[float]  # 0-23, seconds counted
    sessions_since: _dt.date | None


def rhythm(sessions: list[Session]) -> Rhythm:
    """When the reading happens, from the session logs.

    A session's *counted* time is spread across the hours its wall-clock span
    covers, in proportion: an evening from 21:30 to 00:30 lands in four hours
    and two weekdays, not all on 21:00 Monday.
    """
    weekdays = [0.0] * 7
    hours = [0.0] * 24
    first = None
    for session in sessions:
        start, end = session.start, session.end
        first = start.date() if first is None else min(first, start.date())
        wall = (end - start).total_seconds()
        if wall <= 0 or session.counted <= 0:
            continue
        share = session.counted / wall
        cursor = start
        while cursor < end:
            edge = min(cursor.replace(minute=0, second=0, microsecond=0)
                       + _dt.timedelta(hours=1), end)
            piece = (edge - cursor).total_seconds() * share
            hours[cursor.hour] += piece
            weekdays[cursor.weekday()] += piece
            cursor = edge
    return Rhythm(weekdays, hours, first)


# -- the games themselves --------------------------------------------------
def top_games(profiles: list[GameProfile], history: dict[str, Entry], limit: int = 8,
              ) -> list[tuple[GameProfile, float]]:
    ranked = [(p, (history.get(p.id) or Entry()).seconds) for p in profiles]
    ranked = [item for item in ranked if item[1] > 0]
    ranked.sort(key=lambda item: (-item[1], (item[0].title or "").casefold()))
    return ranked[:limit]


def finished_per_year(profiles: list[GameProfile]) -> list[tuple[int, int]]:
    """Games that reached an ending, by the year they did. Only games whose
    date was recorded (0.19 on) - a status set long ago has no year to give."""
    years: Counter = Counter()
    for profile in profiles:
        if profile.status not in (FINISHED, COMPLETED):
            continue
        stamp = profile.finished_at or profile.completed_at
        if stamp and stamp[:4].isdigit():
            years[int(stamp[:4])] += 1
    return sorted(years.items())


def format_hours(seconds: float) -> str:
    """The header's hours: ``0``, ``12``, ``1,204`` - whole hours, grouped."""
    return f"{int(max(seconds, 0) // 3600):,}"
