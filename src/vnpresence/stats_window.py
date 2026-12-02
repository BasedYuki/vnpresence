"""The Stats window: the whole library in numbers.

Three tabs, on the same sliding tabs and cards as a game's page:

* **Overview** - total time, games played, sessions, the average session,
  streaks across every game, and the best day.
* **Time** - hours per month and per year, a year of days as a heatmap, and
  when in the week and the day the reading happens.
* **Games** - the most-read games (covers hidden for private ones), games
  finished per year, and how the library splits by status.

Built when it is opened and gone when it is closed, so it costs nothing the
rest of the time. Everything is read from this computer; nothing is fetched.
Anything built from per-day or per-session history says where that history
starts, because it does not reach back past 0.17 / 0.18.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import tkinter as tk
from tkinter import ttk

from . import chart, covers, library_stats, motion, session_log, stats
from .library_view import card_for
from .playtime import Playtime
from .status import label as status_label
from .vndb import VNDBClient

TOP_GAMES = 8
TOP_COVER = (40, 57)


def _day_text(day: _dt.date | None) -> str:
    return f"{day.day} {day.strftime('%b %Y')}" if day else ""


def _hours(seconds: float) -> str:
    return stats.format_clock(seconds) if seconds else "0m"


class StatsWindow(tk.Toplevel):  # pragma: no cover - drawing needs a real Tk
    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app
        self.title("Stats - VNPresence")
        height = min(780, max(self.winfo_screenheight() - 90, 560))
        self.geometry(f"1040x{height}")
        self.minsize(860, min(620, height))
        self.transient(app)
        self.palette = app.palette
        self.configure(background=self.palette.background)
        self.bind("<Escape>", lambda _e: self.destroy())
        self._images: list = []
        self._load()
        self._build()
        motion.fade_in(self)
        self.focus_set()

    def _load(self) -> None:
        self.profiles = self.app.library.load_all()
        self.history = Playtime().load()
        self.everything = library_stats.merged(self.history, {p.id for p in self.profiles})
        self.overview = library_stats.overview(self.profiles, self.history)
        sessions = []
        for profile in self.profiles:
            sessions.extend(session_log.load(profile.id))
        self.rhythm = library_stats.rhythm(sessions)

    def rebuild(self) -> None:
        self.palette = self.app.palette
        current = getattr(self.tabs, "current", 0)
        for child in self.winfo_children():
            child.destroy()
        self.configure(background=self.palette.background)
        self._load()
        self._build()
        with contextlib.suppress(Exception):
            self.tabs.show(current, animate=False)

    def _build(self) -> None:
        head = ttk.Frame(self, padding=(22, 18, 22, 0))
        head.pack(fill="x")
        ttk.Label(head, text="Your reading", style="Title.TLabel").pack(side="left")
        since = self.overview.days_since
        ttk.Label(head, style="Muted.TLabel",
                  text=f"Day-by-day history since {_day_text(since)}" if since else
                  "Day-by-day history starts with the next game you play").pack(
            side="right")
        self.tabs = motion.SmoothTabs(self, self.palette)
        self.tabs.pack(fill="both", expand=True, padx=22, pady=(12, 18))
        for title, build in (("Overview", self._overview_tab), ("Time", self._time_tab),
                             ("Games", self._games_tab)):
            frame = ttk.Frame(self.tabs.body, style="Inner.TFrame", padding=18)
            self.tabs.add(frame, text=title)
            build(frame)

    # -- Overview -----------------------------------------------------------------
    def _overview_tab(self, tab) -> None:
        o = self.overview
        best = (f"{stats.format_clock(o.best_day[1])}\n{_day_text(o.best_day[0])}"
                if o.best_day else "–")
        tiles = [
            ("TOTAL TIME", _hours(o.seconds)),
            ("GAMES PLAYED", f"{o.games_played} of {len(self.profiles)}"),
            ("SESSIONS", str(o.sessions)),
            ("AVERAGE SESSION", stats.format_clock(o.average_session)
             if o.average_session else "–"),
            ("CURRENT STREAK", f"{o.current_streak} day{'s' if o.current_streak != 1 else ''}"),
            ("LONGEST STREAK", f"{o.longest_streak} day{'s' if o.longest_streak != 1 else ''}"),
            ("BEST DAY", best),
        ]
        grid = ttk.Frame(tab, style="Inner.TFrame")
        grid.pack(fill="x")
        columns = 4
        for index, (name, value) in enumerate(tiles):
            row, column = divmod(index, columns)
            grid.columnconfigure(column, weight=1, uniform="tiles")
            tile = ttk.Frame(grid, style="Card.TFrame", padding=(16, 12))
            tile.grid(row=row, column=column, sticky="nsew", padx=(0 if column == 0 else 10, 0),
                      pady=(0 if row == 0 else 10, 0))
            ttk.Label(tile, text=name, style="StatName.TLabel").pack(anchor="w")
            ttk.Label(tile, text=value, style="StatValue.TLabel").pack(anchor="w", pady=(4, 0))
        ttk.Label(tab, style="CardMuted.TLabel", wraplength=860, justify="left",
                  text="Total time includes hours typed in by hand. Streaks and the best "
                       "day only know the days counted one by one, from 0.17 on; the "
                       "session count and average are from the history file.").pack(
            anchor="w", pady=(16, 0))

    # -- Time ------------------------------------------------------------------------
    def _chart(self, parent, heading: str, note: str, values, height: int = 130,
               label=None):
        box = ttk.Frame(parent, style="Inner.TFrame")
        head = ttk.Frame(box, style="Inner.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text=heading, style="CardHeading.TLabel").pack(side="left")
        if note:
            ttk.Label(head, text=note, style="CardMuted.TLabel").pack(side="right")
        canvas = tk.Canvas(box, height=height, highlightthickness=0, borderwidth=0,
                           background=self.palette.surface)
        canvas.pack(fill="x", pady=(8, 0))
        canvas.bind("<Configure>", lambda _e: chart.draw_bars(canvas, values, self.palette,
                                                               label=label))
        return box

    def _time_tab(self, tab) -> None:
        tab.columnconfigure(0, weight=3, uniform="time")
        tab.columnconfigure(1, weight=2, uniform="time")
        since = self.overview.days_since
        note = f"since {_day_text(since)}" if since else "nothing counted yet"
        months = [(d.strftime("%b"), s) for d, s in library_stats.per_month(self.everything)]
        self._chart(tab, "Hours per month", note, months,
                    label=lambda s: f"{s / 3600:.0f}h" if s >= 3600 else "").grid(
            row=0, column=0, sticky="nsew", padx=(0, 18))
        years = [(str(y), s) for y, s in library_stats.per_year(self.everything)]
        self._chart(tab, "Per year", "", years or [("–", 0.0)],
                    label=lambda s: f"{s / 3600:.0f}h").grid(row=0, column=1, sticky="nsew")

        heat = ttk.Frame(tab, style="Inner.TFrame")
        heat.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(18, 0))
        ttk.Label(heat, text="The last year, day by day", style="CardHeading.TLabel").pack(
            anchor="w")
        canvas = tk.Canvas(heat, height=150, highlightthickness=0, borderwidth=0,
                           background=self.palette.surface)
        canvas.pack(fill="x", pady=(8, 0))
        columns = stats.heatmap(self.everything, 52)
        canvas.bind("<Configure>", lambda _e: chart.draw_heatmap(canvas, columns, self.palette))

        r = self.rhythm
        session_note = (f"from sessions since {_day_text(r.sessions_since)}"
                        if r.sessions_since else "no sessions logged yet")
        days = list(zip(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), r.weekdays))
        self._chart(tab, "Weekdays", session_note, days, height=110).grid(
            row=2, column=0, sticky="nsew", padx=(0, 18), pady=(18, 0))
        hours = [(str(h) if h % 6 == 0 else "", s) for h, s in enumerate(r.hours)]
        self._chart(tab, "Hour of day", "", hours, height=110).grid(
            row=2, column=1, sticky="nsew", pady=(18, 0))

    # -- Games ------------------------------------------------------------------------
    def _games_tab(self, tab) -> None:
        tab.columnconfigure(0, weight=3, uniform="games")
        tab.columnconfigure(1, weight=2, uniform="games")
        left = ttk.Frame(tab, style="Inner.TFrame")
        left.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 18))
        ttk.Label(left, text="Most read", style="CardHeading.TLabel").pack(anchor="w")
        top = library_stats.top_games(self.profiles, self.history, TOP_GAMES)
        if not top:
            ttk.Label(left, text="Play something and it shows up here.",
                      style="CardMuted.TLabel").pack(anchor="w", pady=(8, 0))
        client = VNDBClient(cache_days=self.app.config_data.cache_days)
        best = top[0][1] if top else 1.0
        for profile, seconds in top:
            meta = client.peek(profile.vndb_id) if profile.vndb_id else None
            card = card_for(profile, self.history.get(profile.id), meta, self.app.config_data)
            path = None if card.hide_cover else covers.cached(card.cover_url)
            picture = covers.tile(path, TOP_COVER, title=card.title,
                                  background=self.palette.background,
                                  foreground=self.palette.muted)
            row = ttk.Frame(left, style="Inner.TFrame")
            row.pack(fill="x", pady=(8, 0))
            image = _photo(picture, self)
            self._images.append(image)
            ttk.Label(row, image=image, style="Card.TLabel").pack(side="left")
            text = ttk.Frame(row, style="Inner.TFrame")
            text.pack(side="left", fill="x", expand=True, padx=(12, 0))
            ttk.Label(text, text=card.title, style="Card.TLabel").pack(anchor="w")
            bar = tk.Canvas(text, height=6, highlightthickness=0, borderwidth=0,
                            background=self.palette.surface)
            bar.pack(fill="x", pady=(5, 3))
            bar.bind("<Configure>", lambda e, b=bar, s=seconds: self._bar(b, e.width, s / best))
            ttk.Label(text, text=stats.format_clock(seconds), style="CardMuted.TLabel").pack(
                anchor="w")

        finished = library_stats.finished_per_year(self.profiles)
        self._chart(tab, "Finished per year", "dates recorded from 0.19",
                    [(str(y), float(n)) for y, n in finished] or [("–", 0.0)],
                    label=lambda n: f"{n:.0f}").grid(row=0, column=1, sticky="nsew")
        counts = library_stats.counts(self.profiles, self.history)
        breakdown = [(status_label(k)[:9], float(n)) for k, n in counts.by_status.items()]
        self._chart(tab, "By status", "", breakdown, label=lambda n: f"{n:.0f}").grid(
            row=1, column=1, sticky="nsew", pady=(18, 0))

    def _bar(self, canvas, width: int, share: float) -> None:
        canvas.delete("all")
        canvas.create_rectangle(0, 0, width, 6, outline="",
                                fill=chart.shade(self.palette, 0))
        canvas.create_rectangle(0, 0, max(width * share, 4), 6, outline="",
                                fill=self.palette.accent)


def _photo(picture, master):
    try:
        from PIL import ImageTk

        return ImageTk.PhotoImage(picture, master=master)
    except Exception:
        return ""
