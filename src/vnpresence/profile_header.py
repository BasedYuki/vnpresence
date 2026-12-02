"""The band across the top of the library: your background, your avatar,
your name, and the numbers of your library over them.

* **Background** - a still picture or an animated GIF / WebP the reader picks,
  copied into the VNPresence folder. With none, an original default: a few
  soft orbs of the theme's own colours drifting slowly. Never a game cover,
  so nothing private or 18+ can end up on a streamed screen.
* **Counters** - Games, Playing, Backlog, Finished, Completed, (On hold),
  Dropped and Hours. Clicking one filters the library to it; Hours opens the
  Stats window.
* It folds into a slim bar as the library scrolls, and opens again at the
  top.

Kept light on purpose. Every picture is decoded once, off Tk's thread, at the
size it is drawn; an animation never runs faster than 30 frames a second
(the orbs at 20) and stops whenever there is nothing to see - window
minimised, header folded, library scrolling, or Reduce motion on. Moving the
orbs is four ``coords`` calls a frame; nothing is redrawn.
"""

from __future__ import annotations

import colorsys
import contextlib
import logging
import math
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont

from . import motion, theme
from .config import config_dir
from .easing import COLLAPSE_MS, ENTRANCE_MS, ENTRANCE_RISE_PX, STAGGER_MS, lerp, staggered
from .library_stats import Counts, format_hours

log = logging.getLogger(__name__)

EXPANDED, COLLAPSED = 172, 60
AVATAR_BIG, AVATAR_SMALL = 84, 36
#: Decoded animation frames may take this much memory, at most. A long GIF
#: keeps every other frame (or fewer) rather than eating the machine.
FRAME_BUDGET = 48 * 1024 * 1024
#: 30 and 20 frames a second.
MIN_FRAME_MS = 33
ORB_FRAME_MS = 50
#: A GIF with more frames than this is not read further.
MAX_SOURCE_FRAMES = 600
PICTURE_TYPES = [("Pictures", "*.png *.jpg *.jpeg *.webp *.gif *.bmp"), ("All files", "*.*")]


# -- files -------------------------------------------------------------------
def profile_dir() -> Path:
    return config_dir() / "profile"


def store_picture(source: str | Path, kind: str) -> Path:
    """Copy a chosen picture into the VNPresence folder as ``<kind><ext>``.

    The copy is what the config points at, so moving or deleting the original
    does not break the header. An older copy of the same kind (another file
    type) is the app's own and is replaced.
    """
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError(str(source))
    folder = profile_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{kind}{source.suffix.lower() or '.png'}"
    for old in folder.glob(f"{kind}.*"):
        if old != target:
            with contextlib.suppress(OSError):
                old.unlink()
    if source.resolve() != target.resolve():
        shutil.copyfile(source, target)
    return target


def initials(name: str) -> str:
    words = [w for w in (name or "").split() if w[:1].isalnum()]
    if not words:
        return "VN"
    return "".join(w[0] for w in words[:2]).upper()


# -- what the counters say ---------------------------------------------------
def counter_items(counts: Counts) -> list[tuple[str, str, str]]:
    """(filter key, number, label) for each counter, in order. On hold only
    shows when something is on hold - it is the rare one."""
    items = [("all", str(counts.games), "Games")]
    for key, name in (("playing", "Playing"), ("backlog", "Backlog"),
                      ("finished", "Finished"), ("completed", "Completed")):
        items.append((key, str(counts.get(key)), name))
    if counts.get("stalled"):
        items.append(("stalled", str(counts.get("stalled")), "On hold"))
    items.append(("dropped", str(counts.get("dropped")), "Dropped"))
    items.append(("hours", format_hours(counts.seconds), "Hours"))
    return items


def chip_options(counts: Counts, current: str = "all") -> list[tuple[str, str]]:
    """The filter chips over the library, with counts. On hold appears when
    something is on hold, or when it is the chip already chosen."""
    options = [("all", f"All  {counts.games}")]
    for key, name in (("playing", "Playing"), ("backlog", "Backlog"),
                      ("finished", "Finished"), ("completed", "Completed"),
                      ("stalled", "On hold"), ("dropped", "Dropped")):
        if key == "stalled" and not counts.get(key) and current != key:
            continue
        options.append((key, f"{name}  {counts.get(key)}"))
    return options


# -- pictures ----------------------------------------------------------------
def _wash(picture, palette: theme.Palette):
    """Lay the theme's background over a picture, heavier where the name and
    counters are written, so they read on any image."""
    from PIL import Image

    from .banner import _wash_mask

    solid = Image.new("RGB", picture.size, palette.background)
    return Image.composite(solid, picture, _wash_mask(picture.size))


def _keep(durations: list[int], budget_frames: int) -> list[tuple[int, int]]:
    """Which frames to decode, and how long each shows: (index, ms).

    Frames shorter than 33 ms fold into the one before (30 fps at most), then
    if there are still more than the memory allows, every n-th is kept with
    the skipped time added on - the animation keeps its speed, just fewer
    steps.
    """
    kept: list[list[int]] = []
    for index, ms in enumerate(durations):
        ms = int(ms) if ms and ms > 0 else 100
        if kept and kept[-1][1] < MIN_FRAME_MS:
            kept[-1][1] += ms
        else:
            kept.append([index, ms])
    if len(kept) > 1 and kept[-1][1] < MIN_FRAME_MS:  # a short tail joins the one before
        kept[-2][1] += kept.pop()[1]
    budget_frames = max(budget_frames, 1)
    if len(kept) > budget_frames:
        step = math.ceil(len(kept) / budget_frames)
        thinned = []
        for start in range(0, len(kept), step):
            group = kept[start:start + step]
            thinned.append([group[0][0], sum(ms for _i, ms in group)])
        kept = thinned
    return [(index, max(ms, MIN_FRAME_MS)) for index, ms in kept]


def load_frames(path: str | Path, size: tuple[int, int], palette: theme.Palette,
                budget: int = FRAME_BUDGET) -> list[tuple[object, int]]:
    """A picture or animation as washed frames exactly ``size``, with how many
    ms each shows. One frame for a still picture. Runs off Tk's thread."""
    from PIL import Image, ImageOps, ImageSequence

    width, height = max(size[0], 1), max(size[1], 1)
    with Image.open(path) as source:
        durations = []
        for number, frame in enumerate(ImageSequence.Iterator(source)):
            if number >= MAX_SOURCE_FRAMES:
                break
            durations.append(frame.info.get("duration", 100))
        plan = _keep(durations, budget // (width * height * 4))
        wanted = dict(plan)
        frames = []
        for number, frame in enumerate(ImageSequence.Iterator(source)):
            if number > plan[-1][0]:
                break
            if number not in wanted:
                continue
            picture = ImageOps.fit(frame.convert("RGB"), (width, height),
                                   method=Image.BILINEAR)
            frames.append((_wash(picture, palette), wanted[number]))
    return frames


def avatar_image(path: str | Path | None, size: int, palette: theme.Palette, name: str = ""):
    """A round avatar with a thin accent ring; the initials on the accent
    when there is no picture. Drawn at 3x and shrunk, for a smooth edge."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    big = size * 3
    ring = max(big // 28, 3)
    picture = None
    if path:
        try:
            with Image.open(path) as raw:
                picture = ImageOps.fit(raw.convert("RGB"), (big, big))
        except Exception:
            picture = None
    if picture is None:
        picture = Image.new("RGB", (big, big), palette.accent)
        draw = ImageDraw.Draw(picture)
        text = initials(name)
        try:
            font = ImageFont.truetype("segoeuib.ttf", big // 3)
        except Exception:
            font = ImageFont.load_default()
        box = draw.textbbox((0, 0), text, font=font)
        draw.text(((big - (box[2] - box[0])) / 2 - box[0], (big - (box[3] - box[1])) / 2 - box[1]),
                  text, fill=palette.accent_text, font=font)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((ring, ring, big - ring, big - ring), fill=255)
    out.paste(picture, (0, 0), mask)
    ImageDraw.Draw(out).ellipse((ring // 2, ring // 2, big - ring // 2, big - ring // 2),
                                outline=palette.accent, width=ring)
    return out.resize((size, size), Image.LANCZOS)


# -- the default background: drifting orbs ------------------------------------
#: (across, down, radius, hue shift, drift x, drift y, seconds per loop, phase)
ORBS = (
    (0.10, 0.20, 150, 0.00, 70, 24, 21.0, 0.0),
    (0.46, 0.85, 175, 0.11, 90, 18, 25.0, 1.9),
    (0.78, 0.15, 140, -0.09, 60, 26, 18.0, 3.7),
    (0.97, 0.80, 120, 0.05, 50, 20, 23.0, 5.1),
)


def _shift(colour: str, amount: float) -> tuple[int, int, int]:
    r, g, b = (c / 255 for c in theme._hex(colour))
    hue, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb((hue + amount) % 1.0, lightness, saturation)
    return round(r * 255), round(g * 255), round(b * 255)


def _is_light(palette: theme.Palette) -> bool:
    r, g, b = theme._hex(palette.background)
    return (0.299 * r + 0.587 * g + 0.114 * b) > 140


def orb_sprites(palette: theme.Palette) -> list:
    """One soft round glow per orb, in the theme's accent and two neighbours
    of it. Built small and scaled up: blurring big images is the slow part."""
    from PIL import Image, ImageDraw, ImageFilter

    strength = 0.30 if _is_light(palette) else 0.42
    sprites = []
    for _x, _y, radius, hue, *_rest in ORBS:
        small = max(radius // 2, 8)
        mask = Image.new("L", (small, small), 0)
        inset = small * 0.22
        ImageDraw.Draw(mask).ellipse((inset, inset, small - inset, small - inset), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(small * 0.14))
        mask = mask.resize((radius * 2, radius * 2), Image.BILINEAR)
        # The blur leaves a few levels at the sprite's edge, which shows as a
        # faint square on a plain page: take a floor off so the edge is 0.
        mask = mask.point(lambda v, k=strength: round(max(v - 16, 0) * 255 / 239 * k))
        sprite = Image.new("RGBA", mask.size, (*_shift(palette.accent, hue), 0))
        sprite.putalpha(mask)
        sprites.append(sprite)
    return sprites


def orb_position(index: int, seconds: float, width: float, height: float) -> tuple[float, float]:
    """Where orb ``index`` is after ``seconds`` of drifting: a slow loop
    around its home, never the same two loops in step."""
    across, down, _r, _h, dx, dy, period, phase = ORBS[index]
    angle = 2 * math.pi * seconds / period + phase
    return (across * width + dx * math.sin(angle),
            down * height + dy * math.sin(angle * 0.77 + phase * 1.7))


def ui_scale(widget) -> float:
    """Windows' display scaling as a factor: 1.0 at 100 %, 1.5 at 150 %."""
    try:
        factor = float(widget.tk.call("tk", "scaling")) / (96 / 72)
    except Exception:  # pragma: no cover
        return 1.0
    return min(max(factor, 1.0), 3.0)


# -- the widget ----------------------------------------------------------------
class ProfileHeader(tk.Canvas):  # pragma: no cover - drawing needs a real Tk
    """Everything above is drawn here. ``later`` must be a thread-safe way to
    run a function on Tk's thread (the window's inbox)."""

    def __init__(self, master, palette: theme.Palette, *, name: str, avatar: str,
                 background: str, later, on_filter, on_hours, on_menu) -> None:
        super().__init__(master, height=EXPANDED, highlightthickness=0, borderwidth=0,
                         background=palette.background)
        # Fonts are in points and grow with Windows' display scaling; the
        # layout is in pixels, so it grows by the same factor.
        s = self._s = ui_scale(self)
        self.expanded, self.collapsed = round(EXPANDED * s), round(COLLAPSED * s)
        self.big, self.small = round(AVATAR_BIG * s), round(AVATAR_SMALL * s)
        self.configure(height=self.expanded)
        self.palette = palette
        self.name, self.avatar_path, self.background_path = name, avatar, background
        self.later = later
        self.on_filter, self.on_hours, self.on_menu = on_filter, on_hours, on_menu
        self.counts = Counts()
        self.active = "all"
        self.collapse = 0.0
        self._collapsed = False
        self._fold = motion.Tween(self)
        self._enter_tween = motion.Tween(self)
        self._enter = [1.0, 1.0, 1.0]
        self._entered = False
        self._width = 0
        self._quiet_until = 0.0
        self._frames: list = []  # (PhotoImage, ms)
        self._frame_index = 0
        self._loading = 0  # which load is current; older ones are dropped
        self._anim_job = None
        self._orb_clock = 0.0
        self._orb_last = None
        self._orb_images: list = []
        self._counters: list[dict] = []
        self._hover_key = None
        self._build()
        self.bind("<Configure>", self._resized)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda _e: self._hover(None))
        self.bind("<Button-1>", self._click)
        self.bind("<Button-3>", lambda e: self.on_menu(e))
        self.load_background()

    # -- building ---------------------------------------------------------------
    def _build(self) -> None:
        from PIL import ImageTk

        self.delete("all")
        palette = self.palette
        self.configure(background=palette.background)
        self._bg_item = self.create_image(0, 0, anchor="center", tags=("bg",))
        self._orb_images = [ImageTk.PhotoImage(s, master=self) for s in orb_sprites(palette)]
        self._orb_items = [self.create_image(-999, -999, image=img, tags=("orb",))
                           for img in self._orb_images]
        self._rule = self.create_line(0, 0, 0, 0, fill=palette.border)
        self._avatars = {
            size: ImageTk.PhotoImage(avatar_image(self.avatar_path, size, palette, self.name),
                                     master=self)
            for size in (self.big, self.small)
        }
        self._avatar_item = self.create_image(0, 0, anchor="nw", image=self._avatars[self.big])
        self._name_item = self.create_text(0, 0, anchor="nw", text=self.name or "Your library",
                                           font=("Segoe UI", 20, "bold"), fill=palette.text)
        hint = "" if self.name else "Right-click here to set your name, avatar and background"
        self._hint_item = self.create_text(0, 0, anchor="nw", text=hint,
                                           font=("Segoe UI", 9), fill=palette.muted)
        self._build_counters()
        if self._frames:  # a rebuild (new name) keeps the picture already decoded
            self.itemconfigure(self._bg_item, image=self._frames[self._frame_index][0])
        self._show_background_mode()
        self._place()

    def _build_counters(self) -> None:
        for counter in self._counters:
            for key in ("number", "label", "bar"):
                self.delete(counter[key])
        self._counters = []
        palette = self.palette
        number_font = ("Segoe UI", 15, "bold")
        label_font = ("Segoe UI", 8, "bold")
        number_metrics, label_metrics = (tkfont.Font(root=self, font=number_font),
                                         tkfont.Font(root=self, font=label_font))
        measure, measure_label = number_metrics.measure, label_metrics.measure
        # Segoe's line box has room above the digits; trim a little so the
        # caption hugs its number.
        self._number_h = round(number_metrics.metrics("linespace") * 0.86)
        self._label_h = label_metrics.metrics("linespace")
        for key, number, label in counter_items(self.counts):
            on = key == self.active
            colour = palette.accent if on else palette.text
            item = self.create_text(0, 0, anchor="nw", text=number, font=number_font,
                                    fill=colour)
            caption = self.create_text(0, 0, anchor="nw", text=label.upper(), font=label_font,
                                       fill=palette.accent if on else palette.muted)
            bar = motion.round_rect(self, 0, 0, 1, 1, 2, fill=palette.accent, outline="",
                                    state="normal" if on else "hidden")
            width = max(measure(number), measure_label(label.upper()))
            self._counters.append({"key": key, "number": item, "label": caption, "bar": bar,
                                   "width": width, "box": (0, 0, 0, 0),
                                   "fade": motion.ColourFade(self, [item], colour)})

    # -- where everything goes ------------------------------------------------------
    def _place(self) -> None:
        c = self.collapse
        width = self._width or self.winfo_width() or 1
        height = lerp(self.expanded, self.collapsed, c)
        bg_mix = theme._mix
        self.coords(self._bg_item, width / 2, height / 2)
        for index, item in enumerate(self._orb_items):
            x, y = orb_position(index, self._orb_clock, width, self.expanded)
            self.coords(item, x, y - (self.expanded - height) / 2)
        self.coords(self._rule, 0, height - 1, width, height - 1)

        k = self._s
        avatar_rise = ENTRANCE_RISE_PX * k * (1 - self._enter[0])
        big = c < 0.5
        size = self.big if big else self.small
        self.itemconfigure(self._avatar_item, image=self._avatars[size],
                           state="normal" if self._enter[0] > 0 else "hidden")
        ax = lerp(26 * k, 18 * k, c)
        ay = lerp((self.expanded - self.big) / 2 - 18 * k, (self.collapsed - self.small) / 2, c)
        self.coords(self._avatar_item, ax, ay + avatar_rise)

        text_x = (26 + 22) * k + self.big
        name_fade = min(max(1 - c * 2, 0), 1) * self._enter[1]
        rise = ENTRANCE_RISE_PX * k * (1 - self._enter[1])
        self.coords(self._name_item, text_x, (26 - c * 30) * k + rise)
        self.coords(self._hint_item, text_x, (62 - c * 30) * k + rise)
        # Faded to the page colour it would still show over the orbs: hide it.
        shown = "normal" if name_fade > 0.02 else "hidden"
        self.itemconfigure(self._name_item, state=shown,
                           fill=bg_mix(self.palette.background, self.palette.text, name_fade))
        self.itemconfigure(self._hint_item, state=shown,
                           fill=bg_mix(self.palette.background, self.palette.muted, name_fade))

        x = lerp(text_x, 38 * k + self.small, c)
        gap = self._number_h  # the caption sits right under its number
        tall = gap + self._label_h
        top = lerp(self.expanded - tall - 26 * k, (self.collapsed - tall) / 2, c)
        for index, counter in enumerate(self._counters):
            part = staggered(self._enter[2], index, count=len(self._counters)) \
                if self._enter[2] < 1 else 1.0
            rise = ENTRANCE_RISE_PX * k * (1 - part)
            self.coords(counter["number"], x, top + rise)
            self.coords(counter["label"], x, top + gap + rise)
            on = counter["key"] == self.active
            self.itemconfigure(counter["number"],
                               fill=bg_mix(self.palette.background, counter["fade"].colour, part))
            self.itemconfigure(counter["label"], fill=bg_mix(
                self.palette.background, self.palette.accent if on else self.palette.muted, part))
            motion.move_round_rect(self, counter["bar"], x, top + tall + 3 * k + rise,
                                   x + counter["width"], top + tall + 6 * k + rise, 2)
            counter["box"] = (x - 6 * k, top - 4 * k,
                              x + counter["width"] + 6 * k, top + tall + 8 * k)
            x += counter["width"] + 30 * k

    # -- state from the window --------------------------------------------------------
    def update_counts(self, counts: Counts, active: str) -> None:
        changed = [i[:2] for i in counter_items(counts)] != \
                  [i[:2] for i in counter_items(self.counts)]
        self.counts = counts
        if changed or active != self.active:
            self.active = active
            self._build_counters()
            self._place()

    def recolor(self, palette: theme.Palette) -> None:
        self.palette = palette
        self._build()
        self.load_background()

    def set_profile(self, *, name: str, avatar: str, background: str) -> None:
        reload = background != self.background_path
        self.name, self.avatar_path, self.background_path = name, avatar, background
        self._build()
        if reload:
            self.load_background()

    def set_collapsed(self, collapsed: bool) -> None:
        """Fold to the slim bar (scrolled down) or open again (back at the top)."""
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        start, end = self.collapse, 1.0 if collapsed else 0.0

        def step(t: float) -> None:
            self.collapse = lerp(start, end, t)
            self.configure(height=round(lerp(self.expanded, self.collapsed, self.collapse)))
            self._place()

        self._fold.run(step, COLLAPSE_MS)

    def scrolling(self) -> None:
        """The library is moving: the background rests until it settles."""
        self._quiet_until = time.monotonic() + 0.25

    def entrance(self) -> None:
        """Avatar, then name, then the counters one after another, rising into
        place - once, when the window first shows."""
        if self._entered:
            return
        self._entered = True
        if motion.REDUCED:
            return
        self._enter = [0.0, 0.0, 0.0]
        self._place()
        count = len(self._counters)
        total = ENTRANCE_MS + STAGGER_MS * (count + 1)

        def step(t: float) -> None:
            self._enter = [staggered(t, 0, total_ms=ENTRANCE_MS, count=count + 2),
                           staggered(t, 1, total_ms=ENTRANCE_MS, count=count + 2),
                           min(max((t * total - 2 * STAGGER_MS) / max(total - 2 * STAGGER_MS, 1),
                                   0.0), 1.0)]
            self._place()

        self._enter_tween.run(step, total, linear=True, done=self._arrived)

    def _arrived(self) -> None:
        self._enter = [1.0, 1.0, 1.0]
        self._place()

    # -- the background --------------------------------------------------------------
    def load_background(self) -> None:
        """Decode the chosen picture off Tk's thread; the orbs until it is ready
        (and for good, if there is none or it will not open)."""
        self._loading += 1
        ticket = self._loading
        self._frames = []
        self._show_background_mode()
        path = self.background_path
        if not path or not Path(path).is_file():
            self._run_animation()
            return
        size = (max(self.winfo_screenwidth(), 800), self.expanded)
        palette = self.palette

        def work() -> None:
            try:
                frames = load_frames(path, size, palette)
            except Exception:
                log.warning("cannot read the header background %s", path, exc_info=True)
                frames = []
            self.later(lambda: self._decoded(ticket, frames))

        threading.Thread(target=work, daemon=True).start()
        self._run_animation()

    def _decoded(self, ticket: int, frames: list) -> None:
        """Turn the decoded frames into Tk images a few per tick, so a long GIF
        never freezes the window while it arrives."""
        if ticket != self._loading or not frames:
            return
        from PIL import ImageTk

        ready: list = []

        def chunk(start: int = 0) -> None:
            if ticket != self._loading:
                return
            for picture, ms in frames[start:start + 3]:
                ready.append((ImageTk.PhotoImage(picture, master=self), ms))
            if start + 3 < len(frames):
                self.after(1, chunk, start + 3)
                return
            self._frames = ready
            self._frame_index = 0
            self.itemconfigure(self._bg_item, image=ready[0][0])
            self._show_background_mode()
            self._run_animation()

        chunk()

    def _show_background_mode(self) -> None:
        has_picture = bool(self._frames)
        self.itemconfigure(self._bg_item, state="normal" if has_picture else "hidden")
        for item in getattr(self, "_orb_items", []):
            self.itemconfigure(item, state="hidden" if has_picture else "normal")

    def _resting(self) -> bool:
        if motion.REDUCED or self.collapse >= 1.0 or time.monotonic() < self._quiet_until:
            return True
        with contextlib.suppress(Exception):
            if self.winfo_toplevel().state() in ("iconic", "withdrawn"):
                return True
            return not self.winfo_viewable()
        return True

    def _run_animation(self) -> None:
        if self._anim_job is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._anim_job)
            self._anim_job = None
        if len(self._frames) == 1:
            return  # a still picture: nothing to run
        self._orb_last = None
        self._tick()

    def _tick(self) -> None:
        self._anim_job = None
        if self._resting():
            self._orb_last = None
            self._anim_job = self.after(250, self._tick)  # look again, cheaply
            return
        if self._frames:
            self._frame_index = (self._frame_index + 1) % len(self._frames)
            image, ms = self._frames[self._frame_index]
            self.itemconfigure(self._bg_item, image=image)
            self._anim_job = self.after(ms, self._tick)
            return
        now = time.monotonic()
        if self._orb_last is not None:
            self._orb_clock += min(now - self._orb_last, 0.2)
        self._orb_last = now
        width = self._width or self.winfo_width() or 1
        height = lerp(self.expanded, self.collapsed, self.collapse)
        for index, item in enumerate(self._orb_items):
            x, y = orb_position(index, self._orb_clock, width, self.expanded)
            self.coords(item, x, y - (self.expanded - height) / 2)
        self._anim_job = self.after(ORB_FRAME_MS, self._tick)

    def stop(self) -> None:
        self._loading += 1
        if self._anim_job is not None:
            with contextlib.suppress(Exception):
                self.after_cancel(self._anim_job)
            self._anim_job = None

    # -- pointer ------------------------------------------------------------------------
    def _resized(self, event) -> None:
        if event.width != self._width:
            self._width = event.width
            self._place()

    def _counter_at(self, x: float, y: float):
        for counter in self._counters:
            x0, y0, x1, y1 = counter["box"]
            if x0 <= x <= x1 and y0 <= y <= y1:
                return counter
        return None

    def _motion(self, event) -> None:
        counter = self._counter_at(event.x, event.y)
        self._hover(counter["key"] if counter else None)

    def _hover(self, key) -> None:
        if key == self._hover_key:
            return
        self._hover_key = key
        self.configure(cursor="hand2" if key else "")
        for counter in self._counters:
            on = counter["key"] == self.active or counter["key"] == key
            counter["fade"].to(self.palette.accent if on else self.palette.text)

    def _click(self, event) -> None:
        counter = self._counter_at(event.x, event.y)
        if counter is None:
            return
        if counter["key"] == "hours":
            self.on_hours()
        else:
            self.on_filter(counter["key"])
