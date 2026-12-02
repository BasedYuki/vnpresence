"""Application paths and global configuration."""

from __future__ import annotations

import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

APP_NAME = "VNPresence"

#: The Discord application VNPresence connects to, named "a Visual Novel".
#:
#: The activity carries the game's own name (see `use_activity_name`), so this
#: name is only what Discord falls back to when a client ignores that field.
#: An application id is public information, not a secret; users can override it
#: in config.yaml, or per game with `client_id`.
DEFAULT_CLIENT_ID = "1550587693673488434"

#: Small icon in the corner of the cover art. Any public https URL works, so
#: the project's own icon is served straight from the repository - no asset
#: upload, and no bumping into Discord's 300-asset limit. Set it to "" to turn
#: the corner icon off, or to an uploaded asset's key to use that instead.
#:
#: The ``?v=`` is not decoration. Discord does not load external images itself;
#: it proxies and caches them per URL, so replacing the file in the repository
#: leaves everyone looking at the old picture for as long as that cache lives.
#: Bump the number whenever assets/icon-256.png changes.
DEFAULT_SMALL_IMAGE = (
    "https://raw.githubusercontent.com/BasedYuki/vnpresence/main/assets/icon-256.png?v=2"
)


def config_dir() -> Path:
    """Per-user configuration directory."""
    override = os.environ.get("VNPRESENCE_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "vnpresence"


def games_dir() -> Path:
    return config_dir() / "games"


def cache_dir() -> Path:
    if sys.platform in ("win32", "darwin") or os.environ.get("VNPRESENCE_HOME"):
        return config_dir() / "cache"
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "vnpresence"


def config_file() -> Path:
    return config_dir() / "config.yaml"


@dataclass
class AppConfig:
    """Global settings. Every field has a sane default."""

    client_id: str = DEFAULT_CLIENT_ID
    #: Privacy mode given to newly added games. "full" shows the title and
    #: cover for everything; "auto" hides both for titles VNDB marks 18+.
    #: Existing games keep whatever is in their own profile.
    default_privacy: str = "full"
    #: Second presence line when a game provides nothing more specific.
    default_status_text: str = "Reading"
    #: Put the game's name in the activity itself, so the header reads
    #: "Playing Steins;Gate" instead of "Playing a Visual Novel". Current
    #: Discord clients honour this; set it to false on a very old client, where
    #: the name is ignored and the title belongs on the second line instead.
    #: Check yours with: python tools/probe_name_override.py
    use_activity_name: bool = True
    #: Text shown for the neutral activity in private mode.
    private_title: str = "Reading a visual novel"
    #: Show the "View on VNDB" button.
    show_buttons: bool = True
    #: Show the total time this game has been read next to the VNDB details -
    #: every session added up, not just the one on screen.
    show_playtime: bool = True
    #: Small image (icon) shown in the corner of the cover art.
    small_image: str = DEFAULT_SMALL_IMAGE
    #: Tooltip on that small icon. The game's name is already the header and
    #: the cover's tooltip, so this names the app instead of repeating it.
    small_text: str = "VNPresence"
    #: Seconds between presence updates. Discord rate-limits to 1 per 15s.
    update_interval: float = 15.0
    #: Seconds between process checks while a game is running.
    poll_interval: float = 2.0
    #: Seconds between scans in auto-detect mode (`vnpresence watch`).
    watch_interval: float = 5.0
    #: Treat 18+ titles as private when a game's privacy is "auto".
    nsfw_auto_private: bool = True
    #: Count reading time only while the game is the window you are actually
    #: using - the focused one, not merely a visible one. Click Discord on a
    #: second monitor and the total stops even though the novel is still on
    #: screen; the status line reads "Paused" and Discord's timer is taken
    #: away rather than left ticking beside it. Windows only: everywhere else
    #: there is no way to ask, so nothing is reported as paused and time keeps
    #: counting.
    focused_time_only: bool = True
    #: Also stop after this many seconds with no keyboard or mouse input at
    #: all, for the evening that ends with the novel still open. The time
    #: already counted during the idle stretch is taken back off the total,
    #: so walking away at 21:00 does not buy an hour of reading.
    #:
    #: Ten minutes by default because visual novels are not spreadsheets: a
    #: voiced scene in auto mode can run a long time without a single click.
    #: Set it to 0 to switch idle detection off and go by the focused window
    #: alone. Windows only.
    idle_after: float = 600.0
    #: Window colours: "midnight", "daylight", "kingdom-hearts", "ink-paper",
    #: "matcha", "rainy-night", "summer-dusk", "neon" or "crimson-moon".
    theme: str = "midnight"
    #: How the library is shown: "list" (a table, sortable) or "grid" (covers).
    library_view: str = "list"
    #: How wide each cover is in the grid, in pixels (90 to 300). The slider
    #: and Ctrl + mouse wheel change it.
    grid_cover_width: int = 150
    #: Open the window maximized. The size it was last left at is remembered
    #: in window_geometry, and used whenever this is off.
    start_maximized: bool = True
    window_geometry: str = ""
    #: Key that saves a screenshot of the game into its gallery while a
    #: session is running, e.g. "F8" or "Ctrl+Shift+S". Empty turns it off.
    #: Not F12: Windows reserves it for debuggers. Windows only.
    screenshot_hotkey: str = "F8"
    #: Where LEProc.exe (Locale Emulator) and ntleas.exe (NTLEA) are, for
    #: games set to launch through one of them. Asked for the first time a
    #: game needs it.
    locale_emulator_path: str = ""
    ntlea_path: str = ""
    #: Ask GitHub once a day whether a newer VNPresence has been released.
    #: The check is read-only and nothing is ever downloaded without a yes.
    check_updates: bool = True
    #: How long VNDB responses stay cached, in days.
    cache_days: int = 30
    #: Enabled plugin names; empty means "all installed plugins".
    enabled_plugins: list[str] = field(default_factory=list)
    #: The profile header over the library: a name, a round avatar and a
    #: background (a still picture, or an animated GIF / WebP). The pictures
    #: are copies inside the VNPresence folder's ``profile`` directory, so
    #: moving or deleting the original does not break them. Empty: defaults.
    profile_name: str = ""
    profile_avatar: str = ""
    profile_background: str = ""
    #: Which status the library is filtered to: "all", or one of backlog,
    #: playing, finished, completed, stalled, dropped.
    library_filter: str = "all"
    #: Turn the window's movement off: the tab slides, smooth scrolling, the
    #: header's entrance and drifting background, fades and the launch intro.
    #: Everything still works; it just arrives without moving.
    reduce_motion: bool = False
    #: Play a short intro while a game is starting (Play only). Off unless
    #: chosen; it never delays the game and closes when its window appears.
    launch_intro: bool = False

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        path = path or config_file()
        if not path.exists():
            return cls()
        data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        allowed = {f for f in cls.__dataclass_fields__}  # noqa: PLC0206
        return cls(**{k: v for k, v in data.items() if k in allowed})

    def save(self, path: Path | None = None) -> Path:
        path = path or config_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(asdict(self), sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        return path
