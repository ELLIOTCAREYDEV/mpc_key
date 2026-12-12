import numpy as np

from mpckey import audio


def _dominant_freq(signal, sr):
    n = len(signal)
    windowed = signal * np.hanning(n)
    spectrum = np.abs(np.fft.rfft(windowed))
    freqs = np.fft.rfftfreq(n, 1 / sr)
    return freqs[np.argmax(spectrum)]


def _make_click_track(bpm, duration_s, sr=44100, click_ms=15):
    n_total = int(duration_s * sr)
    signal = np.zeros(n_total)
    beat_period = 60.0 / bpm
    click_len = int(click_ms / 1000 * sr)
    click = np.sin(2 * np.pi * 1000 * np.linspace(0, click_ms / 1000, click_len)) * np.hanning(click_len)
    t = 0.0
    while t < duration_s:
        start = int(t * sr)
        end = min(start + click_len, n_total)
        signal[start:end] += click[:end - start]
        t += beat_period
    return signal


def test_trim_silence_removes_leading_trailing_quiet():
    sr = 44100
    silence = np.zeros(int(0.1 * sr))
    tone = 0.5 * np.sin(2 * np.pi * 440 * np.linspace(0, 0.2, int(0.2 * sr)))
    data = np.concatenate([silence, tone, silence])
    trimmed = audio.trim_silence(data, threshold_db=-40.0, pad_ms=10.0, sample_rate=sr)
    assert len(trimmed) < len(data)


def test_trim_silence_all_silence_returns_unchanged():
    data = np.zeros(1000)
    assert len(audio.trim_silence(data)) == len(data)


def test_bpm_stretch_factor():
    assert audio.bpm_stretch_factor(120, 90) == 120 / 90
    assert audio.bpm_stretch_factor(90, 120) == 90 / 120


def test_time_stretch_identity_is_noop_copy():
    data = np.arange(100, dtype=float)
    stretched = audio.time_stretch(data, 1.0)
    assert np.array_equal(stretched, data)
    assert stretched is not data


def test_time_stretch_preserves_pitch_and_changes_length():
    sr = 44100
    freq = 440.0
    t = np.linspace(0, 2.0, int(2.0 * sr), endpoint=False)
    tone = 0.5 * np.sin(2 * np.pi * freq * t)

    stretched = audio.time_stretch(tone, 1.5, sr)
    expected_len = int(len(tone) * 1.5)
    assert abs(len(stretched) - expected_len) < sr * 0.05

    detected_freq = _dominant_freq(stretched, sr)
    assert abs(detected_freq - freq) / freq < 0.02


def test_time_stretch_stereo_channels_stay_correlated():
    sr = 44100
    t = np.linspace(0, 1.0, sr, endpoint=False)
    left = 0.5 * np.sin(2 * np.pi * 300 * t)
    right = left * 0.8
    stereo = np.stack([left, right], axis=1)

    stretched = audio.time_stretch(stereo, 1.3, sr)
    assert stretched.ndim == 2 and stretched.shape[1] == 2
    ratio = np.abs(stretched[:, 0]).mean() / np.abs(stretched[:, 1]).mean()
    assert 1.0 < ratio < 1.6


def test_detect_bpm_on_click_track():
    sr = 44100
    bpm = 120.0
    detected = audio.detect_bpm(_make_click_track(bpm, 10.0, sr), sr)
    assert abs(detected - bpm) < 2.0


def test_detect_bpm_returns_none_for_near_empty_input():
    assert audio.detect_bpm(np.zeros(10), 44100) is None


def test_mix_layers_sums_and_pads_to_longest():
    a = np.ones(100) * 0.5
    b = np.ones(150) * 0.3
    mixed = audio.mix_layers([a, b])
    assert len(mixed) == 150
    assert abs(np.max(np.abs(mixed)) - audio.PEAK_TARGET) < 1e-6


def test_mix_layers_handles_stereo():
    a = np.ones((80, 2)) * 0.4
    b = np.ones((120, 2)) * 0.2
    mixed = audio.mix_layers([a, b])
    assert mixed.shape == (120, 2)


def test_mix_layers_empty_list():
    assert len(audio.mix_layers([])) == 0


def _make_clicks(positions_s, duration_s, sr=44100, click_ms=10):
    n_total = int(duration_s * sr)
    signal = np.zeros(n_total)
    click_len = int(click_ms / 1000 * sr)
    click = np.hanning(click_len)
    for t in positions_s:
        start = int(t * sr)
        end = min(start + click_len, n_total)
        signal[start:end] += click[:end - start]
    return signal


def test_detect_transients_finds_distinct_onsets():
    sr = 44100
    duration = 2.5
    positions = [0.3, 0.9, 1.5, 2.1]
    signal = _make_clicks(positions, duration, sr)

    markers = audio.detect_transients(signal, sample_rate=sr, sensitivity=0.3)
    detected_times = [m * duration for m in markers]

    assert len(markers) == len(positions)
    for expected, detected in zip(positions, detected_times):
        assert abs(expected - detected) < 0.02


def test_detect_transients_empty_or_silent_input():
    assert audio.detect_transients(np.zeros(0)) == []
    assert audio.detect_transients(np.zeros(44100)) == []


def test_detect_transients_respects_min_gap():
    sr = 44100
    # Two "onsets" only 20ms apart -- closer than the default 120ms minimum
    # gap -- should collapse to at most one detected transient.
    signal = _make_clicks([0.5, 0.52], duration_s=1.0, sr=sr)
    markers = audio.detect_transients(signal, sample_rate=sr, sensitivity=0.2)
    assert len(markers) <= 1
