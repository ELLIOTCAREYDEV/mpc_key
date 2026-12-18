from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from mpckey import audio, pgm

pytest.importorskip("tkinter")
try:
    import sounddevice
except OSError:
    pytest.skip("PortAudio is not available", allow_module_level=True)

from mpckey.tab_chop import ChopTab


def _tab(data=None, markers=()):
    return SimpleNamespace(
        audio_data=data,
        markers=list(markers),
        chop_count_text=Mock(),
        pad_buttons={i: Mock() for i in range(pgm.PAD_COUNT)},
        player=Mock(),
        _on_stop=Mock(),
        level=Mock(get=Mock(return_value=100)),  # 100 = unity gain, segment unchanged
    )


def test_pad_grid_tracks_chops_and_clears_without_audio():
    tab = _tab(np.ones(100), [0.75, 0.25])
    ChopTab._update_chop_count(tab)
    tab.chop_count_text.set.assert_called_with("3 chops")
    tab.pad_buttons[0].config.assert_called_with(text="1", state="normal")
    tab.pad_buttons[2].config.assert_called_with(text="3", state="normal")
    tab.pad_buttons[3].config.assert_called_with(text="–", state="disabled")

    tab.markers = []
    ChopTab._update_chop_count(tab)
    tab.pad_buttons[1].config.assert_called_with(text="–", state="disabled")
    tab.audio_data = None
    ChopTab._update_chop_count(tab)
    tab.chop_count_text.set.assert_called_with("0 chops")
    tab.pad_buttons[0].config.assert_called_with(text="–", state="disabled")


def test_pad_grid_caps_assignments_at_64():
    tab = _tab(np.ones(100), [i / 100 for i in range(1, 100)])
    ChopTab._update_chop_count(tab)
    tab.chop_count_text.set.assert_called_with("100 chops (only first 64 will be assigned)")
    tab.pad_buttons[63].config.assert_called_with(text="64", state="normal")
    ChopTab._preview_pad(tab, 64)
    tab.player.play.assert_not_called()


def test_preview_plays_trimmed_current_stereo_slice():
    data = np.zeros((4000, 2))
    data[2200:2400] = (0.5, 0.25)
    tab = _tab(data, [0.5])
    ChopTab._preview_pad(tab, 1)
    tab._on_stop.assert_called_once()
    np.testing.assert_array_equal(tab.player.play.call_args.args[0],
                                  audio.trim_silence(data[2000:4000]))
    ChopTab._preview_pad(tab, 2)
    assert tab.player.play.call_count == 1


def test_stop_cancels_whole_file_playhead():
    tab = SimpleNamespace(_playhead_job="timer", after_cancel=Mock(),
                          player=Mock(), canvas=Mock())
    ChopTab._on_stop(tab)
    tab.after_cancel.assert_called_once_with("timer")
    assert tab._playhead_job is None
    tab.player.stop.assert_called_once()
    tab.canvas.delete.assert_called_once_with("playhead")
