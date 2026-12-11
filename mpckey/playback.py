"""
Thin wrapper around sounddevice for whole-file play/stop + elapsed time,
kept separate from the GUI so chop-boundary math stays testable without a
live audio device.
"""

import time

import sounddevice as sd

from .audio import MPC_SAMPLE_RATE


class Player:
    def __init__(self):
        self._start_time = None
        self._duration = 0.0

    def play(self, data, sample_rate=MPC_SAMPLE_RATE):
        sd.stop()
        sd.play(data, sample_rate)
        self._start_time = time.monotonic()
        self._duration = data.shape[0] / sample_rate

    def stop(self):
        sd.stop()
        self._start_time = None

    def is_playing(self):
        if self._start_time is None:
            return False
        if self.elapsed_seconds() >= self._duration:
            self._start_time = None
            return False
        return True

    def elapsed_seconds(self):
        if self._start_time is None:
            return 0.0
        return time.monotonic() - self._start_time

    def duration_seconds(self):
        return self._duration
