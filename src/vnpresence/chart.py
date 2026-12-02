"""The heatmap: one square per day, shaded by how long was read on it.

The geometry is worked out by :func:`heat_layout`, which knows nothing about
Tk - so the part that can be wrong (where a square goes, which months get a
label) is tested on its own, and :func:`draw_heatmap` only paints it. Used by
a game's page and, across the whole library, by the Stats window.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

HEAT_LEFT, HEAT_TOP, HEAT_GAP = 34, 20, 3


@dataclass(frozen=True)
class Cell:
    x0: float
    y0: float
    x1: float
    y1: float
    when: _dt.date
    seconds: float


def heat_layout(columns, width: int) -> tuple[list[Cell], list[tuple[float, str]], float]:
    """Where each day's square goes; month labels along the top; the height
    the whole thing needs at this width."""
    weeks = max(len(columns), 1)
    size = max(min((width - HEAT_LEFT) / weeks - HEAT_GAP, 18.0), 6.0)
    cells, months, last_month = [], [], None
    for w, column in enumerate(columns):
        x0 = HEAT_LEFT + w * (size + HEAT_GAP)
        for d, (day, seconds) in enumerate(column):
            if seconds is None:
                continue
            y0 = HEAT_TOP + d * (size + HEAT_GAP)
            cells.append(Cell(x0, y0, x0 + size, y0 + size, day, seconds))
        first = column[0][0]
        if first.month != last_month:
            if last_month is not None or first.day <= 7:
                months.append((x0, first.strftime("%b")))
            last_month = first.month
    return cells, months, HEAT_TOP + 7 * (size + HEAT_GAP)


def shade(palette, level: int) -> str:
    """Nothing is a quiet square; each level is a stronger share of the accent."""
    from .theme import _mix

    if level <= 0:
        return _mix(palette.surface, palette.border, 0.85)
    return _mix(palette.surface, palette.accent, (0.32, 0.55, 0.78, 1.0)[min(level, 4) - 1])


def draw_heatmap(canvas, columns, palette) -> list[Cell]:  # pragma: no cover - needs Tk
    from .stats import level

    canvas.delete("all")
    width = int(canvas.winfo_width() or canvas.cget("width"))
    cells, months, height = heat_layout(columns, width)
    canvas.configure(height=height + 4)
    small = ("Segoe UI", 8)
    for x, text in months:
        canvas.create_text(x, HEAT_TOP - 10, text=text, anchor="w", fill=palette.muted, font=small)
    if cells:
        size = cells[0].x1 - cells[0].x0
        for row, text in ((0, "Mon"), (2, "Wed"), (4, "Fri")):
            canvas.create_text(HEAT_LEFT - 6, HEAT_TOP + row * (size + HEAT_GAP) + size / 2,
                               text=text, anchor="e", fill=palette.muted, font=small)
    for index, cell in enumerate(cells):
        canvas.create_rectangle(cell.x0, cell.y0, cell.x1, cell.y1, outline="",
                                fill=shade(palette, level(cell.seconds)),
                                tags=("cell", f"c{index}"))
    return cells


def draw_bars(canvas, values: list[tuple[str, float]], palette, *,
              label=None) -> None:  # pragma: no cover - needs Tk
    """A plain column per value, labels underneath - the Stats window's months
    and years. The geometry comes from :func:`bar_layout`."""
    canvas.delete("all")
    width = int(canvas.winfo_width() or canvas.cget("width"))
    height = int(canvas.winfo_height() or canvas.cget("height"))
    small = ("Segoe UI", 8)
    for x0, y0, x1, y1, name, value in bar_layout(values, width, height):
        canvas.create_rectangle(x0, y0, x1, y1, fill=palette.accent if value else
                                shade(palette, 0), outline="")
        canvas.create_text((x0 + x1) / 2, height - 8, text=name, fill=palette.muted, font=small)
        if value and label is not None:
            canvas.create_text((x0 + x1) / 2, y0 - 8, text=label(value), fill=palette.text,
                               font=small)


#: Room under the columns for their names and above them for their values.
BAR_BOTTOM, BAR_TOP = 18, 18


BAR_MAX_SLOT = 96.0


def bar_layout(values: list[tuple[str, float]], width: int, height: int,
               ) -> list[tuple[float, float, float, float, str, float]]:
    """(x0, y0, x1, y1, name, value) for each column. An empty column is a
    2-pixel stub on the baseline, so a gap still reads as a month."""
    count = max(len(values), 1)
    # A column never gets wider than BAR_MAX_SLOT: two years of data stay two
    # neat columns on the left instead of two slabs across the card.
    slot = min(max(width, 10) / count, BAR_MAX_SLOT)
    gap = max(min(slot * 0.3, 12.0), 2.0)
    base = max(height - BAR_BOTTOM, BAR_TOP + 2)
    top = max((v for _n, v in values), default=0.0) or 1.0
    out = []
    for index, (name, value) in enumerate(values):
        x0 = index * slot + gap / 2
        x1 = (index + 1) * slot - gap / 2
        y0 = base - max((value / top) * (base - BAR_TOP), 2.0)
        out.append((x0, y0, x1, base, name, value))
    return out
