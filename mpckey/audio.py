"""Audio loading and formatting for the MPC1000 (44.1kHz / 16-bit PCM WAV)."""

import numpy as np
import soundfile as sf

MPC_SAMPLE_RATE = 44100
MPC_MAX_CHANNELS = 2
PEAK_TARGET = 0.98
MAX_RENDER_SECONDS = 4.0
FADE_OUT_SECONDS = 0.02


def load_sample(path):
    """Load an audio file as float64 samples, shape (n,) or (n, channels)."""
    data, sr = sf.read(path, always_2d=False, dtype="float64")
    return data, sr


def _resample_linear(data, new_length):
    if new_length < 1:
        new_length = 1
    old_length = data.shape[0]
    if old_length == new_length:
        return data.copy()
    old_idx = np.arange(old_length)
    new_idx = np.linspace(0, old_length - 1, new_length)
    if data.ndim == 1:
        return np.interp(new_idx, old_idx, data)
    channels = [np.interp(new_idx, old_idx, data[:, c]) for c in range(data.shape[1])]
    return np.stack(channels, axis=1)


def _to_stereo_or_mono(data):
    if data.ndim == 1:
        return data
    channels = data.shape[1]
    if channels <= MPC_MAX_CHANNELS:
        return data
    # Downmix anything beyond stereo by averaging the extra channels in.
    left = data[:, 0::2].mean(axis=1)
    right = data[:, 1::2].mean(axis=1)
    return np.stack([left, right], axis=1)


def to_mono(data):
    """Downmix any multi-channel audio to a single channel by averaging."""
    if data.ndim == 1:
        return data
    return data.mean(axis=1)


def _normalize_peak(data, target=PEAK_TARGET):
    peak = np.max(np.abs(data))
    if peak <= 1e-9:
        return data
    return data * (target / peak)


def format_for_mpc(path, force_mono=False):
    """
    Load an input sample and return (data, sample_rate) resampled to
    44.1kHz, downmixed to mono/stereo (or forced to mono), and
    peak-normalized.
    """
    data, sr = load_sample(path)
    data = _to_stereo_or_mono(data)
    if force_mono:
        data = to_mono(data)
    if sr != MPC_SAMPLE_RATE:
        new_length = round(data.shape[0] * MPC_SAMPLE_RATE / sr)
        data = _resample_linear(data, new_length)
    data = _normalize_peak(data)
    return data, MPC_SAMPLE_RATE


def _cap_length(data, sample_rate=MPC_SAMPLE_RATE):
    """
    Pitching far down stretches a short stab to many seconds, which would
    blow past the MPC1000's limited sample RAM across 64 pads. Truncate
    with a short fade-out rather than let that happen.
    """
    max_samples = int(MAX_RENDER_SECONDS * sample_rate)
    if data.shape[0] <= max_samples:
        return data
    data = data[:max_samples].copy()
    fade_len = min(int(FADE_OUT_SECONDS * sample_rate), data.shape[0])
    fade = np.linspace(1.0, 0.0, fade_len)
    if data.ndim == 2:
        fade = fade[:, None]
    data[-fade_len:] *= fade
    return data


def render_pitched(data, semitone_shift):
    """
    Pitch-shift by resampling (classic sampler-style: pitch and duration
    both change together, matching how the MPC1000 itself retunes samples).
    """
    if semitone_shift == 0:
        return data.copy()
    ratio = 2 ** (semitone_shift / 12)
    new_length = round(data.shape[0] / ratio)
    return _cap_length(_resample_linear(data, new_length))


def write_wav(path, data, sample_rate=MPC_SAMPLE_RATE):
    sf.write(str(path), data, sample_rate, subtype="PCM_16")


def trim_silence(data, threshold_db=-40.0, pad_ms=10.0, sample_rate=MPC_SAMPLE_RATE):
    """
    Trim leading/trailing silence based on an amplitude threshold, keeping a
    little padding so attacks aren't clipped. Keeps a chop tight (and its
    file small) without touching the audible content in between.
    """
    threshold = 10 ** (threshold_db / 20)
    envelope = np.abs(data) if data.ndim == 1 else np.abs(data).max(axis=1)

    above = np.where(envelope >= threshold)[0]
    if len(above) == 0:
        return data  # all silence -- nothing sensible to trim to

    pad_samples = int(pad_ms / 1000 * sample_rate)
    start = max(0, above[0] - pad_samples)
    end = min(len(data), above[-1] + 1 + pad_samples)
    return data[start:end]
