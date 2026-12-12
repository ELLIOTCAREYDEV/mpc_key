import random

import numpy as np
from unittest.mock import Mock

from mpckey import waveform


def test_chop_boundaries_basic():
    ranges = waveform.chop_boundaries([0.25, 0.5, 0.75], 1000)
    assert ranges == [(0, 250), (250, 500), (500, 750), (750, 1000)]


def test_chop_boundaries_no_markers_covers_whole_range():
    assert waveform.chop_boundaries([], 1000) == [(0, 1000)]


def test_chop_boundaries_drops_zero_length_slivers():
    ranges = waveform.chop_boundaries([0.5, 0.5000001], 1000)
    assert all(end > start for start, end in ranges)


def test_draw_chop_labels_matches_range_order_and_skips_narrow_slices():
    canvas = Mock()
    waveform.draw_chop_labels(canvas, [(0, 10), (10, 11), (11, 100)], 100, 400)
    assert [call.kwargs["text"] for call in canvas.create_text.call_args_list] == ["1", "3"]
    canvas.reset_mock()
    waveform.draw_chop_labels(canvas, [], 0, 100)
    canvas.create_text.assert_not_called()


def test_toggle_marker_add_then_remove_within_tolerance():
    markers = waveform.toggle_marker([], 0.3, 760)
    assert markers == [0.3]
    markers = waveform.toggle_marker(markers, 0.301, 760)
    assert markers == []


def test_toggle_marker_outside_tolerance_adds_new():
    markers = waveform.toggle_marker([0.3], 0.9, 760)
    assert markers == [0.3, 0.9]


def test_peak_envelope_shape_and_ordering():
    data = np.sin(np.linspace(0, 20, 1000))
    envelope = waveform.peak_envelope(data, 100)
    assert len(envelope) == 100
    assert all(lo <= hi for lo, hi in envelope)


def test_peak_envelope_handles_stereo():
    data = np.stack([np.ones(100), -np.ones(100)], axis=1)
    envelope = waveform.peak_envelope(data, 10)
    assert len(envelope) == 10
    # Mono mixdown of +1/-1 is 0 everywhere.
    assert all(lo == 0.0 and hi == 0.0 for lo, hi in envelope)


def test_random_markers_count_sorted_and_spaced():
    markers = waveform.random_markers(10, min_gap=0.02, rng=random.Random(0))
    assert len(markers) == 10
    assert markers == sorted(markers)
    assert all(b - a >= 0.02 for a, b in zip(markers, markers[1:]))
    assert all(0.0 <= m <= 1.0 for m in markers)


def test_random_markers_zero_count_is_empty():
    assert waveform.random_markers(0) == []


def test_random_markers_caps_when_min_gap_cant_fit_count():
    markers = waveform.random_markers(1000, min_gap=0.1, rng=random.Random(1))
    assert len(markers) <= 9  # floor(1/0.1) - 1


def test_random_markers_different_rng_gives_different_cut():
    a = waveform.random_markers(10, rng=random.Random(1))
    b = waveform.random_markers(10, rng=random.Random(2))
    assert a != b


def test_shuffle_ranges_keeps_same_elements_reorders_them():
    ranges = [(0, 10), (10, 20), (20, 30), (30, 40)]
    shuffled = waveform.shuffle_ranges(ranges, rng=random.Random(0))
    assert sorted(shuffled) == sorted(ranges)
    assert shuffled != ranges  # this seed happens to produce a different order


def test_shuffle_ranges_does_not_mutate_input():
    ranges = [(0, 10), (10, 20), (20, 30)]
    original = list(ranges)
    waveform.shuffle_ranges(ranges, rng=random.Random(0))
    assert ranges == original
