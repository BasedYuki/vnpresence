"""0.19: a status for every game, the library's numbers, the game brief, and
the pieces of the profile header that are not drawing."""

from __future__ import annotations

import datetime as dt

import pytest
from PIL import Image

from vnpresence import brief, chart, easing, library_stats, status, theme
from vnpresence.config import AppConfig
from vnpresence.journal import Journal, Route
from vnpresence.library import Library
from vnpresence.models import GameMetadata, GameProfile
from vnpresence.playtime import Entry
from vnpresence.session_log import Session

TODAY = dt.date(2026, 12, 2)


@pytest.fixture
def profile_header():
    """Imported late: the module draws with Tk, and test_gui_logic swaps a stub
    tkinter in at collection time - a top-level import here would beat it."""
    from vnpresence import profile_header

    return profile_header


def game(game_id="sg", **kw):
    return GameProfile(id=game_id, title=kw.pop("title", game_id.upper()), **kw)


# -- status ------------------------------------------------------------------
def test_an_old_profile_needs_no_migration():
    profile = GameProfile.from_dict({"title": "Air"})
    assert profile.status == ""
    assert status.effective(profile, 0) == status.BACKLOG
    assert status.effective(profile, 3600) == status.PLAYING


def test_an_unknown_status_falls_back_instead_of_refusing_the_profile():
    profile = GameProfile.from_dict({"title": "Air", "status": "wishlisted"})
    assert profile.status == ""
    assert GameProfile.from_dict({"title": "Air", "status": "Finished"}).status == "finished"


def test_status_and_dates_survive_a_save(tmp_path):
    library = Library(tmp_path)
    profile = game()
    status.change(profile, status.FINISHED, TODAY)
    library.save(profile)
    again = library.get("sg")
    assert again.status == "finished"
    assert again.finished_at == "2026-12-02" and again.started_at == "2026-12-02"
    # A profile without a status writes no status key at all.
    library.save(game("air"))
    assert "status" not in (tmp_path / "air.yaml").read_text(encoding="utf-8")


def test_yaml_dates_written_by_hand_load_as_text(tmp_path):
    (tmp_path / "air.yaml").write_text("title: Air\nstatus: finished\nfinished_at: 2025-03-01\n",
                                       encoding="utf-8")
    assert Library(tmp_path).get("air").finished_at == "2025-03-01"


def test_dates_are_stamped_the_first_time_only():
    profile = game()
    status.change(profile, status.FINISHED, TODAY)
    status.change(profile, status.PLAYING, TODAY + dt.timedelta(days=30))
    status.change(profile, status.COMPLETED, TODAY + dt.timedelta(days=60))
    assert profile.finished_at == "2026-12-02"  # reading it again did not move it
    assert profile.completed_at == "2027-01-31"
    assert status.change(profile, status.COMPLETED) is False  # no change, no stamp
    with pytest.raises(ValueError):
        status.change(profile, "wishlist")


def test_starting_a_backlog_game_makes_it_playing_and_nothing_else_moves():
    backlog = game(status="backlog")
    assert status.on_session_start(backlog, 0, TODAY) is True
    assert backlog.status == "playing" and backlog.started_at == "2026-12-02"
    never_chosen = game()
    assert status.on_session_start(never_chosen, 0, TODAY) is True
    for kept in ("finished", "dropped", "stalled", "completed"):
        profile = game(status=kept)
        assert status.on_session_start(profile, 0, TODAY) is False
        assert profile.status == kept


def test_completed_is_offered_when_the_last_route_is_ticked():
    profile = game(status="finished")
    assert status.offer_completed(profile, (3, 3))
    assert not status.offer_completed(profile, (2, 3))
    assert not status.offer_completed(profile, (0, 0))  # no routes, nothing to offer
    profile.status = "completed"
    assert not status.offer_completed(profile, (3, 3))


def test_vndb_labels_and_the_backlog_stays_local():
    assert status.vndb_label("playing") == 1
    assert status.vndb_label("finished") == status.vndb_label("completed") == 2
    assert status.vndb_label("stalled") == 3 and status.vndb_label("dropped") == 4
    assert status.vndb_label("backlog") is None
    assert status.from_vndb(2) == "finished"  # never guessed up to completed
    assert status.from_vndb(None) is None


def test_a_backlog_game_without_a_file_cannot_play():
    assert not status.can_play(game())
    assert status.can_play(game(path="C:/g/game.exe"))


def test_the_backlog_is_never_sent_to_vndb(monkeypatch):
    from vnpresence import vndb_list

    sent = []
    monkeypatch.setattr(vndb_list, "set_status", lambda a, v, label: sent.append((v, label)))
    account = vndb_list.Account("t", "u1", "yuki", True)
    assert not vndb_list.sync_status(game(vndb_id="v1", status="backlog"), account=account,
                                     wait=True)
    assert vndb_list.sync_status(game(vndb_id="v1", status="dropped"), account=account,
                                 wait=True)
    assert sent == [("v1", 4)]
    # No account, a read-only one, or an unlinked game: nothing to send.
    assert not vndb_list.sync_status(game(vndb_id="v1", status="playing"), wait=True)
    assert not vndb_list.sync_status(game(vndb_id="v1", status="playing"), wait=True,
                                     account=vndb_list.Account("t", "u1", "yuki", False))
    assert not vndb_list.sync_status(game(status="playing"), account=account, wait=True)


def test_a_session_moves_its_backlog_game_to_playing():
    from vnpresence.session import GameSession

    library = Library()
    library.save(game(status="backlog", path="C:/g/game.exe"))
    session = GameSession(library.get("sg"), AppConfig())
    events = []
    session._mark_started(lambda kind, message: events.append(kind))
    assert library.get("sg").status == "playing"
    assert events == ["status"]
    session._mark_started(lambda kind, message: events.append(kind))
    assert events == ["status"]  # only once


# -- the library's numbers -----------------------------------------------------
def library_and_history():
    profiles = [game("a"), game("b", status="finished", finished_at="2025-06-01"),
                game("c", status="completed", completed_at="2026-02-01"),
                game("d", status="dropped"), game("e")]
    history = {
        "a": Entry(seconds=7200, sessions=2, days={"2026-12-01": 3600, "2026-12-02": 3600}),
        "b": Entry(seconds=36000, sessions=10, days={"2026-11-30": 1800}),
        "c": Entry(seconds=1800, sessions=1),
        "z": Entry(seconds=99999),  # a game no longer in the library
    }
    return profiles, history


def test_counters_count_every_status_and_the_hours():
    profiles, history = library_and_history()
    counts = library_stats.counts(profiles, history)
    assert counts.games == 5
    assert counts.get("playing") == 1  # a: time, no status chosen
    assert counts.get("backlog") == 1  # e: no time, no status chosen
    assert (counts.get("finished"), counts.get("completed"), counts.get("dropped")) == (1, 1, 1)
    assert counts.hours == 12  # 2h + 10h + 30m; z is not in the library
    assert library_stats.format_hours(1204 * 3600) == "1,204"


def test_a_filter_chip_shows_only_its_games():
    profiles, history = library_and_history()
    assert [p.id for p in library_stats.with_status(profiles, history, "backlog")] == ["e"]
    assert len(library_stats.with_status(profiles, history, "all")) == 5


def test_the_overview_is_the_whole_library_as_one_reader():
    profiles, history = library_and_history()
    o = library_stats.overview(profiles, history, TODAY)
    assert o.seconds == 45000 and o.sessions == 13 and o.games_played == 3
    assert o.average_session == pytest.approx(45000 / 13)
    assert (o.current_streak, o.longest_streak) == (3, 3)  # 30 Nov, 1 and 2 Dec
    assert o.best_day == (dt.date(2026, 12, 1), 3600.0)
    assert o.days_since == dt.date(2026, 11, 30)


def test_months_and_years_only_hold_recorded_days():
    entry = Entry(days={"2026-12-01": 3600, "2026-01-15": 1800, "2025-12-31": 900,
                        "junk": 5})
    months = library_stats.per_month(entry, 12, TODAY)
    assert len(months) == 12
    assert months[0][0] == dt.date(2026, 1, 1) and months[0][1] == 1800
    assert months[-1] == (dt.date(2026, 12, 1), 3600)
    assert library_stats.per_year(entry) == [(2025, 900.0), (2026, 5400.0)]


def test_a_late_evening_is_spread_over_the_hours_it_covered():
    evening = Session(dt.datetime(2026, 11, 30, 23, 30), dt.datetime(2026, 12, 1, 0, 30),
                      counted=1800)  # Monday night into Tuesday, half of it counted
    rhythm = library_stats.rhythm([evening])
    assert rhythm.hours[23] == pytest.approx(900)
    assert rhythm.hours[0] == pytest.approx(900)
    assert rhythm.weekdays[0] == pytest.approx(900) and rhythm.weekdays[1] == pytest.approx(900)
    assert rhythm.sessions_since == dt.date(2026, 11, 30)


def test_top_games_and_finished_per_year():
    profiles, history = library_and_history()
    assert [p.id for p, _s in library_stats.top_games(profiles, history, 2)] == ["b", "a"]
    assert library_stats.finished_per_year(profiles) == [(2025, 1), (2026, 1)]


# -- the brief ---------------------------------------------------------------------
META = GameMetadata(
    title="Steins;Gate", about="A lab of misfits. [spoiler]Kurisu dies.[/spoiler] Time "
    "travel by microwave goes wrong. " + "More. " * 80, length="Long (30-50h)",
    length_minutes=2400, developers=["5pb.", "Nitroplus", "Third"], rating=8.83,
    released="2009-10-15")


def test_the_brief_is_short_and_has_no_spoilers():
    text = brief.summary(META)
    assert "Kurisu" not in text
    assert text.startswith("A lab of misfits.")
    assert len(text) <= brief.SUMMARY_CHARS


def test_the_brief_says_where_you_are():
    journal = Journal([Route("Mayuri", True), Route("Kurisu"), Route("True end")])
    info = brief.build(game(status="playing"), META, Entry(seconds=12 * 3600), journal,
                       "Kurisu")
    assert ("Status", "Playing") in info.progress
    assert ("Routes", "1 / 3") in info.progress
    played = dict(info.progress)["Played"]
    assert "12h" in played and "30%" in played
    assert dict(info.facts)["Developer"] == "5pb., Nitroplus"
    assert dict(info.facts)["Released"] == "2009"
    assert info.left_off == "On Kurisu  ·  next: True end"


def test_a_private_game_keeps_only_your_own_facts():
    info = brief.build(game(), META, Entry(seconds=3600), Journal(), None, hide=True)
    assert info.summary == "" and info.facts == []
    assert "%" not in dict(info.progress)["Played"]  # VNDB's length would say which game


def test_every_route_done_is_said_plainly():
    journal = Journal([Route("A", True), Route("B", True)])
    assert brief.left_off(journal, None) == "every route finished"
    assert brief.left_off(Journal(), None) == ""


# -- config ----------------------------------------------------------------------------
def test_new_settings_round_trip_and_old_files_still_load(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("theme: neon\nsome_future_key: 1\n", encoding="utf-8")
    config = AppConfig.load(path)
    assert config.theme == "neon" and config.reduce_motion is False
    assert config.launch_intro is False and config.library_filter == "all"
    config.profile_name, config.reduce_motion = "Yuki", True
    config.save(path)
    again = AppConfig.load(path)
    assert again.profile_name == "Yuki" and again.reduce_motion is True


# -- the header, without drawing ------------------------------------------------------------
def test_on_hold_only_shows_when_something_is_on_hold(profile_header):
    profiles, history = library_and_history()
    counts = library_stats.counts(profiles, history)
    keys = [k for k, _n, _l in profile_header.counter_items(counts)]
    assert keys == ["all", "playing", "backlog", "finished", "completed", "dropped", "hours"]
    assert "stalled" not in dict(profile_header.chip_options(counts))
    assert "stalled" in dict(profile_header.chip_options(counts, current="stalled"))
    counts.by_status["stalled"] = 2
    assert "stalled" in [k for k, _n, _l in profile_header.counter_items(counts)]


def test_fast_gif_frames_fold_to_thirty_a_second(profile_header):
    plan = profile_header._keep([10] * 30, budget_frames=100)
    assert all(ms >= profile_header.MIN_FRAME_MS for _i, ms in plan)
    assert sum(ms for _i, ms in plan) == 300  # the animation keeps its length


def test_a_long_gif_is_thinned_to_the_memory_budget_not_slowed(profile_header):
    plan = profile_header._keep([100] * 90, budget_frames=30)
    assert len(plan) <= 30
    assert sum(ms for _i, ms in plan) == 9000


def test_an_animated_background_is_decoded_washed_and_sized(tmp_path, profile_header):
    frames = [Image.new("RGB", (64, 32), colour) for colour in ("red", "blue", "green")]
    gif = tmp_path / "bg.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=80, loop=0)
    palette = theme.get("midnight")
    out = profile_header.load_frames(gif, (200, 50), palette)
    assert len(out) == 3
    assert all(picture.size == (200, 50) and ms == 80 for picture, ms in out)
    still = tmp_path / "bg.png"
    frames[0].save(still)
    assert len(profile_header.load_frames(still, (200, 50), palette)) == 1


def test_a_chosen_picture_is_copied_so_moving_the_original_is_fine(tmp_path, profile_header):
    original = tmp_path / "me.png"
    Image.new("RGB", (8, 8), "red").save(original)
    stored = profile_header.store_picture(original, "avatar")
    original.unlink()
    assert stored.is_file() and stored.parent == profile_header.profile_dir()
    with pytest.raises(FileNotFoundError):
        profile_header.store_picture(tmp_path / "gone.png", "avatar")


def test_avatar_and_orbs_are_drawn_at_their_size(profile_header):
    palette = theme.get("daylight")
    assert profile_header.avatar_image(None, 84, palette, "Yuki").size == (84, 84)
    assert profile_header.initials("based yuki") == "BY"
    assert profile_header.initials("") == "VN"
    sprites = profile_header.orb_sprites(palette)
    assert len(sprites) == len(profile_header.ORBS)
    assert all(s.mode == "RGBA" for s in sprites)
    for sprite in sprites:  # no faint square around a glow
        alpha = sprite.getchannel("A")
        assert alpha.getpixel((0, 0)) == 0 and alpha.getpixel((sprite.width // 2, 0)) == 0


def test_the_orbs_drift_but_stay_near_home(profile_header):
    for index, orb in enumerate(profile_header.ORBS):
        for seconds in (0, 3.3, 17, 600):
            x, y = profile_header.orb_position(index, seconds, 1000, 172)
            assert abs(x - orb[0] * 1000) <= orb[4] and abs(y - orb[1] * 172) <= orb[5]


# -- movement and the Stats charts -------------------------------------------------------
def test_the_entrance_starts_each_part_a_little_later():
    first = easing.staggered(0.2, 0, count=3)
    third = easing.staggered(0.2, 2, count=3)
    assert first > third >= 0
    assert easing.staggered(1.0, 2, count=3) == 1.0


def test_a_fast_wheel_keeps_heading_on_and_stops_at_the_ends():
    assert easing.scroll_target(240, 120, 1000) == 360  # from where it was heading
    assert easing.scroll_target(40, -120, 1000) == 0
    assert easing.scroll_target(950, 120, 1000) == 1000


def test_month_bars_fit_the_canvas_and_an_empty_month_still_shows():
    bars = chart.bar_layout([("Jan", 0.0), ("Feb", 3600.0), ("Mar", 1800.0)], 300, 120)
    assert len(bars) == 3 and bars[-1][2] <= 300
    tallest = min(b[1] for b in bars)
    assert bars[1][1] == tallest
    assert bars[0][3] - bars[0][1] == pytest.approx(2.0)  # a stub, not nothing


def test_a_single_year_is_a_column_not_a_slab():
    (bar,) = chart.bar_layout([("2026", 3600.0)], 600, 120)
    assert bar[2] - bar[0] <= chart.BAR_MAX_SLOT
