"""A short intro while a game starts - the idea of a console's boot movie,
made for one novel at a time.

Opt-in (Settings), and only when a game is started with Play. It never holds
the game up: the game is launched at the same moment, and the intro covers
the seconds the reader would otherwise spend looking at nothing. It leaves as
soon as the game's own window appears, on a click, on Esc, or after
``MAX_MS`` - whichever comes first - and never before ``MIN_MS``, so it does
not flash.

What it shows: the game's banner (its cover, blurred and washed into the
theme) with the cover and title, or the reader's own GIF / WebP / picture for
that game. A private or 18+ game gets a neutral card - no cover, no title -
because the moment a game starts is exactly when a stream is live.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
import tkinter as tk
from pathlib import Path

from . import banner, covers, motion, theme
from .easing import FADE_MS, lerp

log = logging.getLogger(__name__)

SIZE = (640, 360)
COVER = (150, 213)
MIN_MS = 900
MAX_MS = 3000
#: How often to look for the game's window once its process is known.
WATCH_MS = 200


def caption(title: str, hide: bool) -> tuple[str, str]:
    """(big line, small line) for the card."""
    if hide:
        return "Starting a visual novel", "Enjoy the read"
    return title, "Starting…"


class LaunchIntro(tk.Toplevel):  # pragma: no cover - drawing needs a real Tk
    def __init__(self, app, profile, card, palette: theme.Palette) -> None:
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        with contextlib.suppress(Exception):
            self.attributes("-topmost", True)
        width, height = SIZE
        x = (self.winfo_screenwidth() - width) // 2
        y = (self.winfo_screenheight() - height) // 2
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.palette = palette
        self.hide = card.hide_cover
        self.started = time.monotonic()
        self._closing = False
        self._pid = None
        self._frames: list = []
        self._frame = 0
        self._job = None
        self.canvas = tk.Canvas(self, width=width, height=height, highlightthickness=0,
                                borderwidth=0, background=palette.background)
        self.canvas.pack(fill="both", expand=True)
        cover = None if self.hide else covers.cached(card.cover_url)
        self._draw(cover, card.title)
        if profile.intro and not self.hide and Path(profile.intro).is_file():
            self._load_custom(profile.intro)
        for widget in (self, self.canvas):
            widget.bind("<Button-1>", lambda _e: self.close())
            widget.bind("<Escape>", lambda _e: self.close())
        motion.fade_in(self, FADE_MS)
        self._sweep_start = time.monotonic()
        self._tick()

    # -- drawing --------------------------------------------------------------------
    def _draw(self, cover, title: str) -> None:
        from PIL import ImageTk

        width, height = SIZE
        canvas, palette = self.canvas, self.palette
        picture = banner.render(cover, SIZE, palette, hide=self.hide)
        self._bg = ImageTk.PhotoImage(picture, master=self)
        self._bg_item = canvas.create_image(0, 0, image=self._bg, anchor="nw")
        canvas.create_rectangle(0, 0, width - 1, height - 1, outline=palette.border)
        big, small = caption(title, self.hide)
        text_x = 40
        if cover is not None:
            tile = covers.tile(cover, COVER, title=title, background=palette.surface,
                               foreground=palette.muted)
            self._cover = ImageTk.PhotoImage(tile, master=self)
            top = (height - COVER[1]) // 2 - 10
            canvas.create_image(40, top, image=self._cover, anchor="nw")
            text_x = 40 + COVER[0] + 28
        canvas.create_text(text_x, height / 2 - 30, text=small.upper(), anchor="w",
                           fill=palette.muted, font=("Segoe UI", 9, "bold"))
        canvas.create_text(text_x, height / 2 + 4, text=big, anchor="w", fill=palette.text,
                           font=("Segoe UI", 22, "bold"), width=width - text_x - 36)
        # A thin line drawing itself along the bottom: something is happening.
        self._track = canvas.create_line(40, height - 34, width - 40, height - 34,
                                         fill=theme._mix(palette.background, palette.border, 0.8),
                                         width=3, capstyle="round")
        self._line = canvas.create_line(40, height - 34, 41, height - 34, fill=palette.accent,
                                        width=3, capstyle="round")

    def _load_custom(self, path: str) -> None:
        from .profile_header import load_frames

        palette = self.palette

        def work() -> None:
            try:
                frames = load_frames(path, SIZE, palette, budget=24 * 1024 * 1024)
            except Exception:
                log.info("cannot read the intro %s", path, exc_info=True)
                return
            self.app._later(lambda: self._custom_ready(frames))

        threading.Thread(target=work, daemon=True).start()

    def _custom_ready(self, frames) -> None:
        if self._closing or not frames:
            return
        from PIL import ImageTk

        self._frames = [(ImageTk.PhotoImage(p, master=self), ms) for p, ms in frames]
        self.canvas.itemconfigure(self._bg_item, image=self._frames[0][0])
        if len(self._frames) > 1:
            self._advance()

    def _advance(self) -> None:
        if self._closing:
            return
        self._frame = (self._frame + 1) % len(self._frames)
        image, ms = self._frames[self._frame]
        self.canvas.itemconfigure(self._bg_item, image=image)
        self.after(ms, self._advance)

    # -- life ---------------------------------------------------------------------------
    def game_started(self, pid: int) -> None:
        """The session found the game's process: watch for its window."""
        self._pid = pid

    def _tick(self) -> None:
        if self._closing:
            return
        elapsed = (time.monotonic() - self.started) * 1000
        width, height = SIZE
        share = min(elapsed / MAX_MS, 1.0)
        self.canvas.coords(self._line, 40, height - 34, lerp(41, width - 40, share), height - 34)
        if elapsed >= MAX_MS:
            self.close()
            return
        if self._pid is not None and elapsed >= MIN_MS and self._window_up():
            self.close()
            return
        self._job = self.after(WATCH_MS if self._pid else 50, self._tick)

    def _window_up(self) -> bool:
        from .titlebar import titles_for

        try:
            return bool(titles_for(self._pid))
        except Exception:
            return False

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        if motion.REDUCED:
            self._gone()
            return

        def step(t: float) -> None:
            self.attributes("-alpha", 1 - t)

        try:
            motion.Tween(self).run(step, 200, done=self._gone)
        except Exception:
            self._gone()

    def _gone(self) -> None:
        with contextlib.suppress(Exception):
            self.destroy()
        with contextlib.suppress(Exception):
            if self.app._intro is self:
                self.app._intro = None
