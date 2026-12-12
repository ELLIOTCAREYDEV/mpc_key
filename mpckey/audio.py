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


def mix_layers(layers, peak_target=PEAK_TARGET):
    """
    Sum several pitched layers (e.g. a chord pad's root/third/fifth/octave,
    each a different length since each is pitched differently), zero-padding
    the shorter ones to the longest, then peak-normalize -- a reasonable
    software approximation of what the hardware actually does when a pad's
    4 sample slots all fire together on one hit (full-velocity overlap).
    """
    if not layers:
        return np.zeros(0)
    max_len = max(layer.shape[0] for layer in layers)
    if layers[0].ndim == 1:
        padded = [np.pad(layer, (0, max_len - layer.shape[0])) for layer in layers]
    else:
        padded = [np.pad(layer, ((0, max_len - layer.shape[0]), (0, 0))) for layer in layers]
    mixed = sum(padded)
    return _normalize_peak(mixed, peak_target)


def detect_bpm(data, sample_rate=MPC_SAMPLE_RATE, bpm_range=(60.0, 200.0),
                frame_ms=25.0, hop_ms=10.0, preemphasis=0.97):
    """
    Rough tempo estimate via onset novelty + harmonic-aware autocorrelation.

    Tuned for vocal content specifically, which lacks drums' sharp, strongly
    periodic transients:
    - A pre-emphasis filter boosts higher frequencies first, where
      consonants/breath/sibilance show up more clearly than in the raw
      waveform -- sustained vowel energy otherwise dominates and smooths
      over exactly the onsets we want to track.
    - Novelty is computed on log-compressed frame energy rather than raw
      energy, so quieter syllable onsets contribute comparably to louder
      ones instead of being drowned out.
    - After finding the strongest peak, it keeps halving the lag (doubling
      the candidate BPM) as long as that faster candidate's own score stays
      comparably strong. True periodicity at a fast rate always also shows
      up at its slower integer multiples, but not necessarily the other way
      around, so when both look strong the faster one is the more likely
      fundamental -- the single biggest source of error on content without
      drums' sharp, strongly periodic onsets, which otherwise tends to
      settle on exactly half the true tempo.

    Still a best-effort estimate, not a proper beat tracker -- always meant
    to be a starting point the user can correct, never trusted blindly.
    """
    mono = data if data.ndim == 1 else data.mean(axis=1)
    if len(mono) < 2:
        return None

    preemphasized = np.empty_like(mono)
    preemphasized[0] = mono[0]
    preemphasized[1:] = mono[1:] - preemphasis * mono[:-1]

    frame_size = max(1, int(frame_ms / 1000 * sample_rate))
    hop = max(1, int(hop_ms / 1000 * sample_rate))

    n_frames = 1 + max(0, (len(preemphasized) - frame_size) // hop)
    if n_frames < 2:
        return None

    starts = np.arange(n_frames) * hop
    frames = np.lib.stride_tricks.sliding_window_view(preemphasized, frame_size)[starts]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    log_energy = np.log1p(rms * 50.0)

    novelty = np.diff(log_energy)
    novelty = np.maximum(novelty, 0.0)
    if len(novelty) >= 3:
        novelty = np.convolve(novelty, [0.25, 0.5, 0.25], mode="same")
    novelty = novelty - novelty.mean()

    frame_rate = sample_rate / hop
    min_lag = max(1, int(round(frame_rate * 60.0 / bpm_range[1])))
    max_lag = int(round(frame_rate * 60.0 / bpm_range[0]))
    max_lag = min(max_lag, len(novelty) - 1)
    if max_lag <= min_lag:
        return None

    autocorr = np.correlate(novelty, novelty, mode="full")
    autocorr = autocorr[len(autocorr) // 2:]
    autocorr = np.maximum(autocorr, 0.0)

    def score_at(lag):
        if 0 <= lag < len(autocorr):
            return autocorr[lag]
        return 0.0

    lags = np.arange(min_lag, max_lag + 1)
    scores = autocorr[min_lag:max_lag + 1].astype(float)
    if not np.any(scores > 0):
        return None

    best_lag = lags[int(np.argmax(scores))]
    best_score = scores.max()

    octave_bias = 0.6  # how strong a faster candidate's own score must be,
                        # relative to the best one, to be preferred over it
    candidate = best_lag
    while candidate // 2 >= min_lag:
        half = candidate // 2
        if score_at(half) >= octave_bias * best_score:
            candidate = half
        else:
            break
    best_lag = candidate

    return 60.0 * frame_rate / best_lag


def detect_transients(data, sample_rate=MPC_SAMPLE_RATE, sensitivity=0.5,
                       frame_ms=20.0, hop_ms=10.0, min_gap_ms=120.0):
    """
    Best-effort onset (transient) detection via energy-flux novelty peak-
    picking, for auto-placing chop markers instead of clicking the whole
    waveform by hand. Shares detect_bpm's novelty-curve approach (frame
    energy, log-compressed so quiet onsets aren't drowned out by loud
    ones, smoothed to suppress single-frame noise) but picks every local
    peak above a threshold rather than looking for one dominant period.

    `sensitivity` (0..1) trades missed transients for false positives: it
    sets how far above the novelty curve's own mean a peak must rise
    (in standard deviations) to count -- 0 is lenient (more markers, more
    false positives on sustained/noisy material), 1 is strict (only the
    most obvious hits). `min_gap_ms` enforces a minimum spacing between
    accepted peaks so one transient's energy ramp doesn't get counted as
    several adjacent ones.

    Returns sorted marker fractions (0..1), the same format
    waveform.toggle_marker/chop_boundaries already expect -- an empty
    list if the audio is silent, too short, or nothing clears the bar.
    """
    mono = data if data.ndim == 1 else data.mean(axis=1)
    n = len(mono)
    if n == 0:
        return []

    frame_size = max(1, int(frame_ms / 1000 * sample_rate))
    hop = max(1, int(hop_ms / 1000 * sample_rate))
    n_frames = 1 + max(0, (n - frame_size) // hop)
    if n_frames < 3:
        return []

    starts = np.arange(n_frames) * hop
    frames = np.lib.stride_tricks.sliding_window_view(mono, frame_size)[starts]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    log_energy = np.log1p(rms * 50.0)

    novelty = np.diff(log_energy)
    novelty = np.maximum(novelty, 0.0)
    if len(novelty) >= 3:
        novelty = np.convolve(novelty, [0.25, 0.5, 0.25], mode="same")

    if novelty.size < 3 or novelty.std() < 1e-9:
        return []

    sensitivity = max(0.0, min(1.0, sensitivity))
    threshold = novelty.mean() + (0.5 + 2.5 * sensitivity) * novelty.std()
    min_gap_frames = max(1, int(round(min_gap_ms / 1000 * sample_rate / hop)))

    peak_frames = []
    last_peak = -min_gap_frames
    for i in range(1, len(novelty) - 1):
        if novelty[i] < threshold:
            continue
        if novelty[i] < novelty[i - 1] or novelty[i] < novelty[i + 1]:
            continue  # only local maxima
        if i - last_peak < min_gap_frames:
            continue
        peak_frames.append(i)
        last_peak = i

    # novelty[i] is the energy jump into frame i+1, which starts at
    # starts[i + 1] -- that's the onset's actual sample position.
    fractions = sorted(min(0.999, starts[i + 1] / n) for i in peak_frames)
    return fractions


def bpm_stretch_factor(source_bpm, target_bpm):
    """
    How much longer (>1) or shorter (<1) the audio needs to become to go
    from source_bpm to target_bpm, e.g. 120 -> 90 needs factor 120/90 (longer).
    """
    return source_bpm / target_bpm


def _get_frame(arr, pos, frame_size):
    """A frame_size-length slice of `arr` starting at `pos` (1D or 2D),
    zero-padded at either end if `pos`/`pos+frame_size` falls outside `arr`."""
    end = pos + frame_size
    lo = max(pos, 0)
    hi = min(end, len(arr))
    if hi <= lo:
        frame = arr[0:0]
    else:
        frame = arr[lo:hi]
    pad_before = lo - pos
    pad_after = frame_size - len(frame) - pad_before
    if arr.ndim == 1:
        return np.pad(frame, (pad_before, pad_after))
    return np.pad(frame, ((pad_before, pad_after), (0, 0)))


def time_stretch(data, factor, sample_rate=MPC_SAMPLE_RATE,
                  frame_ms=30.0, overlap_ratio=0.5, tolerance_ms=15.0):
    """
    Pitch-preserving time-stretch via WSOLA (waveform similarity overlap-add):
    factor > 1 lengthens (slows down), factor < 1 shortens (speeds up), pitch
    stays put either way -- unlike render_pitched(), which deliberately ties
    the two together.

    Standard WSOLA: synthesis frames land at a fixed hop, but the analysis
    frame pulled for each one is taken from wherever (within a small search
    window around the "ideal" analysis position) best matches the tail of
    the previous frame, keeping waveforms aligned so overlap-add doesn't
    introduce phasey artifacts. For stereo, the search always uses a mono
    mixdown so both channels get sliced at identical positions and stay in
    phase with each other.
    """
    if abs(factor - 1.0) < 1e-6:
        return data.copy()

    mono_ref = data if data.ndim == 1 else data.mean(axis=1)
    n_in = len(mono_ref)
    if n_in == 0:
        return data.copy()

    frame_size = max(64, int(frame_ms / 1000 * sample_rate))
    hop_out = max(1, int(frame_size * (1 - overlap_ratio)))
    hop_in = hop_out / factor
    tolerance = max(0, int(tolerance_ms / 1000 * sample_rate))
    overlap_len = max(0, frame_size - hop_out)
    window = np.hanning(frame_size)

    n_out = int(n_in * factor) + frame_size
    buffer_len = n_out + frame_size  # headroom so a late frame never overflows the array
    out = np.zeros(buffer_len) if data.ndim == 1 else np.zeros((buffer_len, data.shape[1]))
    window_sum = np.zeros(buffer_len)

    synth_pos = 0
    analysis_pos = 0.0
    prev_ref_tail = None

    while synth_pos < n_out and analysis_pos < n_in + tolerance:
        ideal_pos = int(round(analysis_pos))

        if prev_ref_tail is not None and overlap_len > 0 and tolerance > 0:
            lo_search = max(-ideal_pos, -tolerance)
            search_start = ideal_pos + lo_search
            search_span = (tolerance - lo_search) + overlap_len
            region = _get_frame(mono_ref, search_start, search_span)
            windows = np.lib.stride_tricks.sliding_window_view(region, overlap_len)
            scores = windows @ prev_ref_tail
            best_offset = lo_search + int(np.argmax(scores))
            actual_pos = ideal_pos + best_offset
        else:
            actual_pos = ideal_pos

        frame = _get_frame(data, actual_pos, frame_size)
        windowed = frame * (window if data.ndim == 1 else window[:, None])
        out[synth_pos:synth_pos + frame_size] += windowed
        window_sum[synth_pos:synth_pos + frame_size] += window

        if overlap_len > 0:
            ref_frame = _get_frame(mono_ref, actual_pos, frame_size)
            prev_ref_tail = ref_frame[-overlap_len:] * window[-overlap_len:]

        synth_pos += hop_out
        analysis_pos += hop_in

    window_sum = np.maximum(window_sum, 1e-8)
    out = out / window_sum if data.ndim == 1 else out / window_sum[:, None]

    target_len = int(n_in * factor)
    return out[:target_len]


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
