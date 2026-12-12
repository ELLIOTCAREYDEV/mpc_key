"""
Waveform peak-envelope math and marker bookkeeping, decoupled from tkinter so
the chop-boundary logic is testable without a live Canvas. The small
draw_* helpers below take an explicit width/height rather than introspecting
the canvas widget, so they work even before the window has been realized.
"""

import random

import numpy as np

MARKER_CLICK_TOLERANCE_PX = 8


def peak_envelope(data, width_px):
    """One (min, max) pair per horizontal pixel, for fast waveform rendering."""
    mono = data if data.ndim == 1 else data.mean(axis=1)
    n = len(mono)
    if n == 0 or width_px <= 0:
        return [(0.0, 0.0)] * max(width_px, 0)

    bounds = np.linspace(0, n, width_px + 1).astype(int)
    envelope = []
    for i in range(width_px):
        chunk = mono[bounds[i]:bounds[i + 1]]
        if len(chunk) == 0:
            envelope.append((0.0, 0.0))
        else:
            envelope.append((float(chunk.min()), float(chunk.max())))
    return envelope


def toggle_marker(markers, click_fraction, width_px):
    """
    Click near an existing marker removes it; otherwise adds a new one.
    Returns the updated, sorted marker list (fractions of total duration).
    """
    click_px = click_fraction * width_px
    for m in markers:
        if abs(m * width_px - click_px) <= MARKER_CLICK_TOLERANCE_PX:
            return sorted(x for x in markers if x != m)
    return sorted(markers + [click_fraction])


def random_markers(count, min_gap=0.01, rng=None):
    """
    `count` randomly-placed marker fractions (0..1), kept at least
    `min_gap` apart so no slice degenerates to almost nothing -- a quick,
    chaotic alternative to manually clicking or detect_transients when
    you just want the file chopped into pieces and want to hear what
    happens. Each call with a fresh `rng` gives a different cut.

    Returns fewer than `count` if there isn't room to space them all out
    (capped by 1/min_gap - 1); never raises.
    """
    rng = rng or random.Random()
    if count <= 0 or min_gap <= 0:
        return []
    max_possible = max(0, int(1.0 / min_gap) - 1)
    count = min(count, max_possible)

    markers = []
    attempts = 0
    while len(markers) < count and attempts < count * 50:
        candidate = rng.random()
        if all(abs(candidate - m) >= min_gap for m in markers):
            markers.append(candidate)
        attempts += 1
    return sorted(markers)


def shuffle_ranges(ranges, rng=None):
    """
    Randomly reorders a chop_boundaries() list -- the slices themselves
    are untouched, only which position (and so which pad) each one ends
    up assigned to. A quick way to scramble a chopped-up program for
    happy-accident remix/performance use.
    """
    rng = rng or random.Random()
    shuffled = list(ranges)
    rng.shuffle(shuffled)
    return shuffled


def chop_boundaries(markers, total_len):
    """
    Sorted marker fractions (0..1) -> list of (start_idx, end_idx) sample
    ranges covering the whole array, in order.
    """
    fracs = sorted(set(markers))
    bounds = [0] + [round(f * total_len) for f in fracs] + [total_len]
    ranges = []
    for i in range(len(bounds) - 1):
        start, end = bounds[i], bounds[i + 1]
        if end > start:
            ranges.append((start, end))
    return ranges


def draw_waveform(canvas, data, width, height, color="#3fa7ff"):
    canvas.delete("waveform")
    mid = height / 2
    for x, (lo, hi) in enumerate(peak_envelope(data, width)):
        y0 = mid - hi * mid * 0.95
        y1 = mid - lo * mid * 0.95
        canvas.create_line(x, y0, x, max(y1, y0 + 1), fill=color, tags="waveform")


def draw_markers(canvas, markers, width, height, color="#ff9500"):
    canvas.delete("marker")
    for frac in markers:
        x = frac * width
        canvas.create_line(x, 0, x, height, fill=color, width=2, tags="marker")


def draw_chop_labels(canvas, ranges, total_len, width, color="#ffffff"):
    canvas.delete("chop_label")
    if not total_len:
        return
    for index, (start, end) in enumerate(ranges):
        left, right = start * width / total_len, end * width / total_len
        if right - left >= 24:
            canvas.create_text((left + right) / 2, 10, text=str(index + 1),
                               fill=color, tags="chop_label")


def draw_playhead(canvas, fraction, width, height, color="#ffffff"):
    canvas.delete("playhead")
    x = fraction * width
    canvas.create_line(x, 0, x, height, fill=color, width=1, tags="playhead")
