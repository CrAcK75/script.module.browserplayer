"""Tests of the playback in the browser: what ends it, and how Kodi and the page follow each other."""

from __future__ import annotations

import types

import pytest

from browserplayer import player as browser_player
from browserplayer.browser import Video

STOP, BACK, PAUSE, LEFT, RIGHT = (0xB2, 0), (0x08, 0), (0xB3, 0), (0x25, 0), (0x27, 0)
UP, DOWN, FORWARD, REWIND = (0x26, 0), (0x28, 0), (ord("F"), 0), (ord("R"), 0)
PLUS, F9, F8 = (0x6B, 0), (0x78, 0), (0x77, 0)
KODI_WINDOW = 5


class Stage:
    """The PC of the user: a clock, Kodi, the browser and the keys. ``script`` holds what happens at each step of the loop."""

    def __init__(self):
        self.now = 100.0
        self.steps = 0
        self.script: dict[int, list] = {}
        self.log: list = []
        self.playing = True
        self.paused = False
        self.full_screen = True
        self.time = float(browser_player.RESTING_SECONDS)
        self.aborted = False
        self.browser_open = True
        self.has_window = True
        self.screen_saver = False
        self.silent_for = ""
        self.close_actions: list = []
        self.in_front = True
        self.has_page = True
        self.video: Video | None = Video(paused=False, ended=False, time=1.0)
        self.keys: list = []
        self.registered = False
        self.offered_keys: tuple = ()
        self.repeated_keys: tuple = ()
        self.player: browser_player._BlackVideo | None = None
        self.open_error: OSError | None = None
        self.volume = 100
        self.muted = False
        # Volumes given to the page, and texts shown over it
        self.volumes: list = []
        self.texts: list = []

    def at(self, step, *actions):
        self.script[step] = list(actions)

    def set(self, **values):
        return lambda: vars(self).update(values)

    def on_kodi(self, name, *arguments):
        """Return an action that calls a method of the black video, which does not exist yet."""
        return lambda: getattr(self.player, name)(*arguments)

    def wait(self, seconds):
        self.now += seconds
        self.steps += 1
        assert self.steps < 2000, "the playback never ends"
        for action in self.script.get(self.steps, []):
            action()
        return self.aborted

    def condition(self, name):
        return {"Player.Paused": self.paused, "VideoPlayer.IsFullscreen": self.full_screen, "System.ScreenSaverActive": self.screen_saver}[name]


@pytest.fixture
def stage(monkeypatch):
    """Replace Kodi, Windows and the browser."""
    stage = Stage()

    class FakeBrowser:
        def __init__(self, executable, profile, url, screen):
            if stage.open_error:
                raise stage.open_error
            stage.log.append(("open", executable, url, screen))

        is_open = staticmethod(lambda: stage.browser_open)
        has_window = staticmethod(lambda: stage.has_window)
        is_in_front = staticmethod(lambda: stage.in_front)
        has_page = staticmethod(lambda: stage.has_page)
        video = staticmethod(lambda: stage.video)
        set_volume = staticmethod(lambda volume, muted: stage.volumes.append((volume, muted)))
        show_text = staticmethod(stage.texts.append)

        def close(self):
            stage.log.append(("close",))
            for action in stage.close_actions:
                action()

        def __getattr__(self, name):
            def record(*arguments):
                stage.log.append((name, *arguments))
                if name in ("pause", "resume") and stage.video:
                    stage.video = Video(name == "pause", stage.video.ended, stage.video.time)

            return record

    class FakeKeys:
        def __init__(self, keys, repeated):
            stage.offered_keys = (*keys, *repeated)
            stage.repeated_keys = tuple(repeated)

        def register(self, enabled):
            stage.registered = enabled

        def pressed(self):
            pressed, stage.keys = stage.keys, []
            return pressed if stage.registered else []

    def stop(self):
        stage.playing = False
        stage.log.append(("kodi stop",))

    def pause(self):
        stage.paused = not stage.paused
        stage.log.append(("kodi pause",))
        (self.onPlayBackPaused if stage.paused else self.onPlayBackResumed)()

    def seek(self, seconds):
        stage.log.append(("kodi seek", seconds))
        offset, stage.time = seconds - stage.time, seconds
        self.onPlayBackSeek(int(seconds * 1000), int(offset * 1000))

    def act(action):
        if action == "Action(Mute)":
            stage.muted = not stage.muted
        else:
            stage.volume += {"Action(VolumeUp)": 10, "Action(VolumeDown)": -10}[action]

    def request(method, params):
        assert (method, params) == ("Application.GetProperties", {"properties": ["volume", "muted"]})
        return {"result": {"volume": stage.volume, "muted": stage.muted}} if stage.volume is not None else {"error": {}}

    monkeypatch.setattr(browser_player.kodi, "request", request)
    player = browser_player._BlackVideo
    monkeypatch.setattr(player, "isPlaying", lambda self: stage.playing, raising=False)
    monkeypatch.setattr(player, "getTime", lambda self: stage.time, raising=False)
    monkeypatch.setattr(player, "stop", stop, raising=False)
    monkeypatch.setattr(player, "pause", pause, raising=False)
    monkeypatch.setattr(player, "seekTime", seek, raising=False)
    monkeypatch.setattr(browser_player, "Browser", FakeBrowser)
    fake_time = types.SimpleNamespace(monotonic=lambda: stage.now)
    monkeypatch.setattr(browser_player, "time", fake_time)
    monitor = types.SimpleNamespace(waitForAbort=stage.wait, abortRequested=lambda: stage.aborted)
    kodi = {
        "Player": browser_player.xbmc.Player,
        "Monitor": lambda: monitor,
        "getCondVisibility": stage.condition,
        "executebuiltin": act,
        "sleep": lambda milliseconds: stage.wait(milliseconds / 1000),
        "audioSuspend": lambda: stage.log.append(("silence",)),
        "audioResume": lambda: stage.log.append(("sound",)),
    }
    home = types.SimpleNamespace(
        getProperty=lambda name: stage.silent_for,
        setProperty=lambda name, value: stage.set(silent_for=value)(),
        clearProperty=lambda name: stage.set(silent_for="")(),
    )
    monkeypatch.setattr(browser_player, "xbmc", types.SimpleNamespace(**kodi))
    monkeypatch.setattr(browser_player, "xbmcgui", types.SimpleNamespace(Window=lambda window_id: home, ListItem=lambda path: path))
    monkeypatch.setattr(browser_player.win32, "HotKeys", FakeKeys)
    monkeypatch.setattr(browser_player.win32, "browser_path", lambda: "chrome.exe")
    monkeypatch.setattr(browser_player.win32, "process_window", lambda process_id: KODI_WINDOW)
    monkeypatch.setattr(browser_player.win32, "screen_rectangle", lambda window: (0, 0, 1920, 1080))
    monkeypatch.setattr(browser_player.win32, "bring_to_front", lambda window: stage.log.append(("front", window)))
    monkeypatch.setattr(browser_player.kodi, "tell", lambda text: stage.log.append(("message", text)))
    monkeypatch.setattr(browser_player.kodi, "profile_path", lambda: "profile")
    monkeypatch.setattr(browser_player.kodi, "black_video_path", lambda: "C:/addon/resources/black.avi")
    return stage


def _play(stage, starts=True, is_live=False, page_script=""):
    """Play a page; Kodi starts the black video at the first step, unless ``starts`` is False."""

    def start_kodi(path):
        stage.log.append(("kodi play", path.rsplit("/", 1)[-1]))

    original = browser_player._BlackVideo.__init__

    def remember(self):
        original(self)
        stage.player = self

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(browser_player._BlackVideo, "__init__", remember)
        if starts:
            stage.script.setdefault(1, []).insert(0, lambda: (stage.player.onPlayBackStarted(), stage.player.onAVStarted()))
        return browser_player.play("https://site.example/film", start_kodi, is_live, page_script)


def _names(stage):
    return [entry[0] for entry in stage.log]


@pytest.mark.parametrize("key", [STOP, BACK])
def test_stop_and_back_close_the_browser_and_show_kodi(stage, key):
    stage.at(30, stage.set(keys=[key]))

    assert _play(stage)

    assert stage.log[:3] == [("kodi play", "black.avi"), ("silence",), ("open", "chrome.exe", "https://site.example/film", (0, 0, 1920, 1080))]
    assert stage.log[3:] == [("kodi stop",), ("sound",), ("close",), ("front", KODI_WINDOW)]
    assert not stage.registered


def test_stop_asked_on_kodi_closes_the_browser(stage):
    stage.at(30, stage.set(playing=False))

    _play(stage)

    assert _names(stage)[3:] == ["sound", "close", "front"]


@pytest.mark.parametrize("ending", [{"playing": False}, {"keys": [STOP]}, {"browser_open": False}])
def test_video_started_while_the_browser_closes_is_left_alone(stage, ending):
    """Kodi says that it is playing before the script receives the event of the start."""
    stage.at(30, stage.set(**ending))
    stage.close_actions = [stage.set(playing=True)]

    _play(stage)

    assert stage.playing


def test_silence_of_a_newer_playback_is_not_ended(stage):
    stage.at(30, stage.on_kodi("onPlayBackStarted"), stage.set(silent_for="another"))

    _play(stage)

    assert "sound" not in _names(stage)


def test_back_asked_on_kodi_closes_the_browser(stage):
    stage.at(30, stage.set(full_screen=False))

    _play(stage)

    assert _names(stage)[3:] == ["kodi stop", "sound", "close", "front"]


def test_screen_saver_over_a_paused_film_is_not_a_back(stage):
    stage.at(30, stage.set(full_screen=False, screen_saver=True))
    stage.at(40, stage.set(full_screen=True, screen_saver=False))
    stage.at(50, stage.set(browser_open=False))

    _play(stage)

    assert stage.steps == 50


def test_channel_kept_in_a_small_window_is_not_a_back(stage):
    stage.full_screen = False
    stage.at(30, stage.set(browser_open=False))

    _play(stage)

    assert stage.steps == 30


def test_new_video_closes_the_browser_and_goes_on(stage):
    stage.at(30, stage.on_kodi("onPlayBackStarted"))

    _play(stage)

    assert "kodi stop" not in _names(stage)
    assert "close" in _names(stage)


def test_browser_closed_by_the_user_stops_kodi(stage):
    stage.at(30, stage.set(browser_open=False))

    _play(stage)

    assert "kodi stop" in _names(stage)
    assert "message" not in _names(stage)


def test_browser_that_ends_without_a_window_is_told_to_the_user(stage):
    stage.has_window = False
    stage.at(5, stage.set(browser_open=False))

    _play(stage)

    assert stage.log[-1] == ("message", browser_player.PAGE_FAILED_STRING_ID)


def test_end_of_the_film_closes_the_browser(stage):
    stage.at(30, stage.set(video=Video(paused=False, ended=True, time=5400)))

    _play(stage)

    assert "kodi stop" in _names(stage)
    assert stage.now - 101 > browser_player.VIDEO_MISSING_TIMEOUT_SECONDS


def test_end_of_an_advertisement_does_not_close_the_browser(stage):
    stage.at(30, stage.set(video=Video(paused=False, ended=True, time=30)))
    stage.at(80, stage.set(video=Video(paused=False, ended=False, time=1)))
    stage.at(400, stage.set(keys=[STOP]))

    _play(stage)

    assert stage.steps == 400


def test_page_left_without_a_video_closes_the_browser(stage):
    stage.at(30, stage.set(video=None))

    _play(stage)

    assert stage.now - 101 > browser_player.VIDEO_MISSING_TIMEOUT_SECONDS
    assert "message" not in _names(stage)


@pytest.mark.parametrize("state", [{"video": None}, {"has_page": False}, {"video": Video(paused=True, ended=False, time=0)}])
def test_video_that_does_not_start_is_told_to_the_user(stage, state):
    vars(stage).update(state)

    assert _play(stage)

    assert stage.now - 100 > browser_player.PAGE_START_TIMEOUT_SECONDS
    assert _names(stage)[3:] == ["kodi stop", "sound", "close", "front", "message"]
    assert stage.log[-1] == ("message", browser_player.PAGE_FAILED_STRING_ID)


def test_browser_that_cannot_be_started_is_told_after_stopping_kodi(stage):
    stage.open_error = OSError("refused")

    assert _play(stage)

    assert _names(stage) == ["kodi play", "silence", "kodi stop", "sound", "message"]


def test_without_a_browser_kodi_plays_nothing(stage, monkeypatch):
    monkeypatch.setattr(browser_player.win32, "browser_path", lambda: "")

    assert not _play(stage)

    assert stage.log == [("message", browser_player.BROWSER_MISSING_STRING_ID)]


def test_keys_are_left_to_the_user_in_another_window_which_stays_in_front(stage):
    stage.at(20, stage.set(in_front=False, keys=[BACK]))
    stage.at(40, stage.set(playing=False))

    _play(stage)

    assert stage.steps == 40
    assert "front" not in _names(stage)


def test_pause_key_pauses_the_page_and_kodi_then_plays_them(stage):
    stage.at(20, stage.set(keys=[PAUSE]))
    stage.at(40, stage.set(keys=[PAUSE]))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert _names(stage)[3:7] == ["pause", "kodi pause", "resume", "kodi pause"]


def test_pause_asked_on_kodi_is_repeated_in_the_page(stage):
    stage.at(20, stage.on_kodi("pause"))
    stage.at(40, stage.on_kodi("pause"))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert _names(stage)[3:7] == ["kodi pause", "pause", "kodi pause", "resume"]


def test_pause_key_after_a_pause_made_in_the_page_plays_it(stage):
    stage.at(20, stage.set(video=Video(paused=True, ended=False, time=9)))
    stage.at(40, stage.set(keys=[PAUSE]))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert _names(stage)[3:6] == ["kodi pause", "resume", "kodi pause"]


def test_pause_asked_before_the_page_starts_is_not_left_on_kodi(stage):
    stage.video = None
    stage.at(5, stage.on_kodi("pause"))
    stage.at(20, stage.set(video=Video(paused=False, ended=False, time=1)))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert not stage.paused


def test_arrows_and_jumps_on_kodi_move_a_film(stage):
    stage.at(20, stage.set(keys=[LEFT, RIGHT]))
    stage.at(40, stage.on_kodi("onPlayBackSeek", 120000, 30000))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert [entry for entry in stage.log if entry[0] == "skip"] == [("skip", -10), ("skip", 10), ("skip", 30)]


def test_up_down_and_fast_forward_make_longer_jumps(stage):
    stage.at(20, stage.set(keys=[UP, DOWN, FORWARD, REWIND]))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert [entry for entry in stage.log if entry[0].startswith("skip")] == [("skip_big_step", 1), ("skip_big_step", -1), ("skip", 60), ("skip", -60)]


def test_volume_keys_change_kodi_and_the_page_follows(stage):
    stage.at(20, stage.set(keys=[F9, F9]))
    stage.at(30, stage.set(keys=[PLUS]))
    stage.at(40, stage.set(keys=[F8]))
    stage.at(50, stage.set(keys=[F8]))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert list(dict.fromkeys(stage.volumes)) == [(1.0, False), (0.2512, False), (0.5012, False), (0.5012, True)]
    assert stage.volumes[-1] == (0.5012, False)
    assert {PLUS, F9} <= set(stage.repeated_keys)
    assert not {F8, UP, LEFT} & set(stage.repeated_keys)
    assert stage.texts == ["\U0001f50a 80%", "\U0001f50a 90%", "\U0001f507", "\U0001f50a 90%"]


def test_page_starts_with_the_volume_of_kodi_and_follows_an_app(stage):
    stage.volume, stage.muted = 50, True
    stage.at(40, stage.set(volume=0, muted=False))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert (stage.volumes[0], stage.volumes[-1]) == ((0.0316, True), (0.0, False))
    assert stage.texts == ["\U0001f507", "\U0001f50a 0%"]


def test_film_without_sound_from_the_start_tells_it(stage):
    stage.volume = 0
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert stage.texts == ["\U0001f50a 0%"]


def test_page_keeps_its_volume_when_kodi_does_not_tell_its_own(stage):
    stage.volume = None
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert (stage.volumes, stage.texts) == ([], [])


def test_live_channel_leaves_the_arrows_and_ignores_the_jumps(stage):
    stage.at(40, stage.on_kodi("onPlayBackSeek", 120000, 30000))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage, is_live=True)

    assert not {LEFT, RIGHT, UP, DOWN, FORWARD, REWIND} & set(stage.offered_keys)
    assert {PLUS, F9, F8} <= set(stage.offered_keys)
    assert "skip" not in _names(stage)


def test_black_video_goes_back_to_its_place_without_moving_the_page(stage):
    stage.at(20, stage.set(time=140.0))
    stage.at(60, stage.set(keys=[STOP]))

    _play(stage)

    assert _names(stage)[3:5] == ["kodi seek", "kodi stop"]


def test_script_of_the_page_runs_once_when_the_video_starts(stage):
    stage.video = None
    stage.at(20, stage.set(video=Video(paused=False, ended=False, time=1)))
    stage.at(90, stage.set(keys=[STOP]))

    _play(stage, page_script="choose()")

    assert [entry for entry in stage.log if entry[0] == "run"] == [("run", "choose()")]


def test_kodi_that_quits_only_closes_the_browser(stage):
    stage.at(30, stage.set(aborted=True))

    _play(stage)

    assert _names(stage)[3:] == ["sound", "close"]
