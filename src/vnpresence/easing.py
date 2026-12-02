"""The timing of every movement in the window, away from Tk so it can be tested.

:func:`ease_out_cubic` is fast at the start and settles gently at the end, the
way a physical thing comes to rest; :func:`frames` is that curve sampled once
per frame at about 60 a second.
"""

from __future__ import annotations

#: One frame at ~60 fps.
FRAME_MS = 16
#: How long a slide takes.
SLIDE_MS = 240
#: How far a tab's page rises as it appears.
RISE_PX = 14
#: A colour easing into its hover shade, and a window fading in.
HOVER_MS = 150
FADE_MS = 150
#: One notch of the mouse wheel gliding the shelf instead of jumping it.
SCROLL_MS = 180
#: The profile header: folding away as the library scrolls, and each part of
#: it rising into place when the window opens (one after another, ``STAGGER_MS``
#: apart).
COLLAPSE_MS = 200
ENTRANCE_MS = 420
STAGGER_MS = 90
ENTRANCE_RISE_PX = 12


def ease_out_cubic(t: float) -> float:
    """0 -> 0, 1 -> 1, quick out of the gate and soft on arrival."""
    t = min(max(t, 0.0), 1.0)
    return 1 - (1 - t) ** 3


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def frames(duration_ms: int = SLIDE_MS) -> list[float]:
    """The eased progress at each frame of a movement, ending exactly at 1."""
    count = max(round(duration_ms / FRAME_MS), 1)
    return [ease_out_cubic(i / count) for i in range(1, count + 1)]


def staggered(t: float, index: int, total_ms: int = ENTRANCE_MS,
              stagger_ms: int = STAGGER_MS, count: int = 1) -> float:
    """Progress of the ``index``-th of ``count`` parts in an entrance that
    starts each part ``stagger_ms`` after the one before. ``t`` is the
    whole entrance's linear progress, 0 to 1; the result is eased."""
    span = total_ms + stagger_ms * max(count - 1, 0)
    start = index * stagger_ms
    return ease_out_cubic((t * span - start) / max(total_ms, 1))


def scroll_target(pending: float, delta: float, top: float) -> float:
    """Where a glide should end after one more notch: from where the last one
    was heading, not where it has got to, so fast scrolling keeps its speed.
    Clamped to the content."""
    return min(max(pending + delta, 0.0), max(top, 0.0))
