"""Test of the black video shipped with the addon."""

from __future__ import annotations

import make_black_video
from browserplayer import kodi, player


def test_shipped_video_is_the_one_of_the_tool():
    assert kodi.black_video_path().replace("\\", "/").endswith("resources/black.avi")
    assert make_black_video.TARGET.name == "black.avi"
    assert make_black_video.TARGET.read_bytes() == make_black_video.build()


def test_video_leaves_room_for_the_jumps_around_the_resting_position():
    assert make_black_video.SECONDS > 4 * player.RESTING_SECONDS
    # Kodi remembers the position of a video after 180 seconds
    assert player.RESTING_SECONDS + player.RESTING_MARGIN_SECONDS < 180
