"""Orchestrates turning one dropped sample + a key into a pad layout, then
renders the pitched WAV files and writes the matching .PGM program."""

import random
from pathlib import Path

from . import audio, pgm, theory, waveform

PLAY_MODE_ONE_SHOT = 0
PLAY_MODE_NOTE_ON = 1
FULL_VELOCITY = (0, 127)  # (range_lower, range_upper)
CHOP_BASE_MIDI_NOTE = 36  # arbitrary ascending-chromatic base; chops have no "key"
DEFAULT_LEVEL = 70  # a sample slot's "level" (gain) byte, 0-127; 100 is unity/full

# Factory-template baselines for the drum-variation hardware fields below
# (confirmed against mpckey/resources/default_template.pgm) -- an unchecked
# "vary" option leaves a variation at exactly these, same as a pad this app
# doesn't otherwise touch.
DRUM_VAR_BASE_LEVEL = DEFAULT_LEVEL
DRUM_VAR_BASE_ATTACK = 0
DRUM_VAR_BASE_DECAY = 5
DRUM_VAR_BASE_FILTER_FREQ = 100
DRUM_VAR_BASE_FILTER_RES = 0

# How far each "intensity" (0-100) can push a variation away from baseline.
# Picked as reasonable, conservative starting points for a subtle
# humanizing effect -- same unverified-scaling caveat as pgm.py's
# ATTACK_OFFSET_IN_PAD: tune these by ear against real hardware.
MAX_PITCH_CENTS = 50  # a half semitone at 100% intensity
MAX_LEVEL_JITTER = 40
MAX_ATTACK_JITTER = 30  # attack only ever increases from the instant baseline
MAX_DECAY_JITTER = 40
MAX_FILTER_FREQ_JITTER = 40
MAX_FILTER_RES_JITTER = 30  # resonance only ever increases from the baseline 0

# A plain uniform(-max, max) draw lands near zero exactly as often as near
# the edges -- with only a handful of variations (as few as 2), it's easy
# for one or two to randomly come out close enough to baseline to sound
# like "nothing changed" even with intensity cranked to 100%, especially
# for a subtle property like pitch on a short, percussive drum hit. This
# floor keeps every draw's magnitude clearly present (40-100% of the max
# for the given intensity) while still randomizing direction and exact
# amount above that floor.
MIN_JITTER_FRACTION = 0.4


def _signed_jitter(rng, max_magnitude):
    """A random value whose magnitude is never below MIN_JITTER_FRACTION
    of max_magnitude, with a random sign -- for a property that can push
    either above or below its baseline (pitch, level, decay, filter freq)."""
    if max_magnitude <= 0:
        return 0.0
    magnitude = rng.uniform(MIN_JITTER_FRACTION * max_magnitude, max_magnitude)
    return magnitude if rng.random() < 0.5 else -magnitude


def _one_sided_jitter(rng, max_magnitude):
    """Like _signed_jitter, but only ever increases from baseline (attack,
    filter resonance) -- no sign flip needed."""
    if max_magnitude <= 0:
        return 0.0
    return rng.uniform(MIN_JITTER_FRACTION * max_magnitude, max_magnitude)


def _unique_name(base, used_names, max_len=16):
    """
    Disambiguate `base` against `used_names` by appending a counter -- but
    shrink `base` itself to make room for it, rather than appending past
    max_len and relying on a later truncation step to clean it up. That
    later truncation (pgm.sanitize_sample_name, applied when the name is
    written into the PGM's fixed-width sample-name field) doesn't know a
    suffix was ever added: it would just cut it back off, leaving two
    different pads' names identical in the PGM even though their actual
    WAV files on disk differ -- so whichever pad lost its suffix ends up
    silently pointing at the other pad's audio.
    """
    name = base[:max_len]
    n = 1
    while name in used_names:
        n += 1
        suffix = str(n)
        name = f"{base[:max_len - len(suffix)]}{suffix}"
    used_names.add(name)
    return name


def _program_sample_label(program_name, item_tag):
    """
    Combine an item tag (note name, chord slot, chop index, or Custom
    mode's bank+pad) with a program-specific tag, item tag FIRST, so
    same-named samples from different programs don't collide if their
    WAVs end up copied into the same folder on the MPC1000 -- the program
    tag is sized dynamically so the item tag (the actual identifying
    info) is never the part cut by the 16-char hardware sample-name limit.

    Item tag goes first rather than last because the MPC1000 almost
    certainly resolves sample files via old-style 8.3 short names
    internally (standard for hardware this age) even though it displays
    the full name from the PGM -- so every file sharing one long common
    prefix (the program tag) would only differ in an auto-incrementing
    short-name suffix neither we nor the PGM control, risking exactly the
    kind of "shows the right name, plays the wrong audio" mismatch this
    ordering avoids by making files distinct within their first few
    characters regardless of write order.
    """
    reserve = len(item_tag) + 1  # +1 for the separator
    program_tag = pgm.sanitize_sample_name(program_name)[:max(1, 16 - reserve)]
    return pgm.sanitize_sample_name(f"{item_tag}_{program_tag}")


def _write_pitched_sample(base_audio, semitone_shift, out_dir, label, used_names):
    name = _unique_name(pgm.sanitize_sample_name(label), used_names)
    pitched = audio.render_pitched(base_audio, semitone_shift)
    audio.write_wav(Path(out_dir) / f"{name}.WAV", pitched)
    return name


def build_scale_program(sample_path, root_pc, mode, out_dir, program_name,
                         sample_root_midi=None, progress=None, force_mono=False,
                         play_mode=PLAY_MODE_ONE_SHOT, output=pgm.OUTPUT_STEREO,
                         level=DEFAULT_LEVEL):
    """
    Fill all 64 pads with the dragged-in sample, pitched to every scale note
    of `mode` (major/minor) rooted at `root_pc`, spread across every octave
    the 64-pad grid can hold.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    base_audio, _sr = audio.format_for_mpc(sample_path, force_mono=force_mono)
    ref_midi = sample_root_midi or theory.nearest_root_midi(root_pc)
    notes = theory.scale_window(root_pc, mode, ref_midi, count=pgm.PAD_COUNT)

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    pgm.reset_all_pad_notes(buf)

    used_names = set()
    total = len(notes)
    for pad_idx, note in enumerate(notes):
        label = _program_sample_label(program_name, theory.midi_to_name(note))
        name = _write_pitched_sample(base_audio, note - ref_midi, out_dir, label, used_names)
        pgm.set_sample_slot(buf, pad_idx, 0, name, level=level,
                             range_lower=FULL_VELOCITY[0], range_upper=FULL_VELOCITY[1],
                             play_mode=play_mode)
        pgm.set_pad_midi_note(buf, pad_idx, note)
        pgm.set_pad_output(buf, pad_idx, output)
        if progress:
            progress(pad_idx + 1, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path


def build_midi_map_program(root_pc, mode, out_dir, program_name,
                            sample_root_midi=None, progress=None):
    """
    No sample, no audio at all -- just every ascending note of the chosen
    key/scale written into all 64 pads' MIDI note field, for using the
    pad grid purely as a scale-constrained MIDI controller to trigger an
    external synth over MIDI out. Confirmed on hardware that a pad with no
    sample assigned still sends its MIDI note correctly when hit, so
    sample_name is left genuinely empty rather than needing a placeholder.

    `sample_root_midi` repurposes the "sample's root note" concept as
    "which note the 64-pad window is centered on" -- there's no sample
    here, just a center point for theory.scale_window.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ref_midi = sample_root_midi or theory.nearest_root_midi(root_pc)
    notes = theory.scale_window(root_pc, mode, ref_midi, count=pgm.PAD_COUNT)

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    pgm.reset_all_pad_notes(buf)

    total = len(notes)
    for pad_idx, note in enumerate(notes):
        pgm.set_pad_midi_note(buf, pad_idx, note)
        if progress:
            progress(pad_idx + 1, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path


def build_midi_chord_map_program(root_pc, mode, row_size, out_dir, program_name,
                                  sample_root_midi=None, progress=None):
    """
    No sample, no audio -- like build_midi_map_program, but for triggering
    whole chords rather than single notes. A pad can only ever send one
    MIDI note per hit (there's no mechanism, unlike the sample-based Chord
    row modes' 4 layered sample slots, for a single pad to fire more than
    one note at once), so instead each chord's notes (root/third/fifth/
    octave-root, or seventh) are spread across one row of 4 adjacent pads -- press all
    4 together, like playing a chord on a piano, to send the whole chord
    to an external synth over MIDI out. `row_size` selects 4 or 8 triads,
    or 8 triads followed by 8 diatonic seventh chords (16 chords total).

    `sample_root_midi` repurposes "sample's root note" as the center pitch
    the chords are built around, same as build_midi_map_program.
    """
    ref_midi = (theory.nearest_root_midi(root_pc)
                if sample_root_midi is None else sample_root_midi)
    chords = theory.midi_chord_map_notes(ref_midi, root_pc, mode, row_size)
    if row_size == 16 and any(not 0 <= note <= 127 for chord in chords for note in chord):
        raise ValueError("MIDI chord notes must be in the 0-127 range; choose another root note")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    pgm.reset_all_pad_notes(buf)

    total = len(chords)
    for chord_idx, chord in enumerate(chords):
        for slot_idx, note in enumerate(chord):
            pgm.set_pad_midi_note(buf, chord_idx * 4 + slot_idx, note)
        if progress:
            progress(chord_idx + 1, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path


def build_custom_program(bank_samples, pad_notes, root_pc, out_dir, program_name,
                          progress=None, force_mono=False,
                          play_mode=PLAY_MODE_ONE_SHOT, output=pgm.OUTPUT_STEREO,
                          level=DEFAULT_LEVEL):
    """
    Fills only the pads the user explicitly assigned a note to, each pitched
    from its own bank's sample -- unlike build_scale_program's single shared
    sample across all 64 pads.

    `bank_samples`: 4 entries (bank A-D), each a sample path or None.
    `pad_notes`: {pad_idx (0-63): midi_note} for just the assigned pads;
    a pad whose bank has no sample is silently skipped (nothing to pitch
    it from). Each bank's sample is assumed to sit at the key's root pitch
    near middle C, the same assumption build_scale_program makes.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    bank_audio = {}
    ref_midi = theory.nearest_root_midi(root_pc)
    for bank_idx, sample_path in enumerate(bank_samples):
        if sample_path:
            bank_audio[bank_idx], _sr = audio.format_for_mpc(sample_path, force_mono=force_mono)

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    # Every pad keeps its own pad-index as its MIDI note (see
    # reset_all_pad_notes) rather than the "musical" note chosen below --
    # Custom mode's whole point is letting the same note exist on more
    # than one bank/pad (e.g. via "Copy notes"), and the hardware's MIDI
    # note -> pad reverse-lookup table can only hold one pad per note. If
    # we wrote the musical note into that field, only one of the pads
    # sharing it would ever be reachable (the highest pad index always
    # wins), even though each pad's own sample/pitch is set correctly.
    pgm.reset_all_pad_notes(buf)

    used_names = set()
    items = sorted(pad_notes.items())
    total = len(items)
    done = 0
    for pad_idx, note in items:
        bank_idx = pad_idx // 16
        base_audio = bank_audio.get(bank_idx)
        if base_audio is not None:
            # The pad offset (not just bank+note) is embedded so two pads
            # never produce the same tag -- unlike the other build modes,
            # Custom mode lets the same note be assigned to more than one
            # pad in the same bank (including via "Copy notes"), which
            # would otherwise collide.
            pad_offset = pad_idx % 16
            item_tag = f"B{bank_idx + 1}P{pad_offset + 1}_{theory.midi_to_name(note)}"
            label = _program_sample_label(program_name, item_tag)
            name = _write_pitched_sample(base_audio, note - ref_midi, out_dir, label, used_names)
            pgm.set_sample_slot(buf, pad_idx, 0, name, level=level,
                                 range_lower=FULL_VELOCITY[0], range_upper=FULL_VELOCITY[1],
                                 play_mode=play_mode)
            pgm.set_pad_output(buf, pad_idx, output)
        done += 1
        if progress:
            progress(done, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path


def build_chop_program(formatted_audio, markers, out_dir, program_name,
                        progress=None, play_mode=PLAY_MODE_ONE_SHOT, sample_name="CHOP",
                        output=pgm.OUTPUT_STEREO, shuffle_pads=False, rng=None,
                        level=DEFAULT_LEVEL):
    """
    Slice `formatted_audio` (already run through audio.format_for_mpc) at the
    given marker fractions (0..1, sorted or not) into chops, trim silence off
    each, and assign them to pads starting at pad 1, continuing across banks
    up to 64 pads. No pitch-shifting -- chops play at their original pitch.

    `sample_name` is a short tag identifying the source acapella (e.g. its
    filename), baked into each chop's own name so the reference survives
    even if `program_name` is later renamed to something unrelated.

    `shuffle_pads` randomly reorders which pad gets which chop (the chops
    themselves are unchanged, just their pad positions) -- a "fun random"
    option for happy-accident remixing; `rng` lets tests pin the shuffle.

    Returns (pgm_path, dropped_count) so the caller can warn if there were
    more chops than pads.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ranges = waveform.chop_boundaries(markers, formatted_audio.shape[0])
    dropped = max(0, len(ranges) - pgm.PAD_COUNT)
    ranges = ranges[:pgm.PAD_COUNT]
    if shuffle_pads:
        ranges = waveform.shuffle_ranges(ranges, rng)

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    pgm.reset_all_pad_notes(buf)

    used_names = set()
    total = len(ranges)
    for pad_idx, (start, end) in enumerate(ranges):
        segment = audio.trim_silence(formatted_audio[start:end])
        label = _program_sample_label(program_name, f"{sample_name}{pad_idx + 1}")
        name = _unique_name(label, used_names)
        audio.write_wav(Path(out_dir) / f"{name}.WAV", segment)
        pgm.set_sample_slot(buf, pad_idx, 0, name, level=level,
                             range_lower=FULL_VELOCITY[0], range_upper=FULL_VELOCITY[1],
                             play_mode=play_mode)
        pgm.set_pad_midi_note(buf, pad_idx, min(127, CHOP_BASE_MIDI_NOTE + pad_idx))
        pgm.set_pad_output(buf, pad_idx, output)
        if progress:
            progress(pad_idx + 1, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path, dropped


def build_chord_program(sample_path, root_pc, mode, row_size, out_dir, program_name,
                         sample_root_midi=None, progress=None, force_mono=False,
                         play_mode=PLAY_MODE_ONE_SHOT, output=pgm.OUTPUT_STEREO,
                         level=DEFAULT_LEVEL):
    """
    Fill the first `row_size` pads (4 or 8) with diatonic chords built from
    the dragged-in sample: each pad layers root/third/fifth/octave-root with
    full-velocity overlap so all four sound together on one hit. `level`
    applies to each of the 4 layers individually -- pushing it high risks
    clipping once they all sum together on one hit, since there's no
    headroom reduction built in beyond whatever level you choose.
    """
    if row_size not in (4, 8):
        raise ValueError("row_size must be 4 or 8")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    base_audio, _sr = audio.format_for_mpc(sample_path, force_mono=force_mono)
    ref_midi = sample_root_midi or theory.nearest_root_midi(root_pc)
    degrees = theory.ROW4_DEGREES if row_size == 4 else theory.ROW8_DEGREES

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    pgm.reset_all_pad_notes(buf)

    used_names = set()
    total = len(degrees)
    for pad_idx, degree in enumerate(degrees):
        root_n, third_n, fifth_n, octave_n = theory.chord_notes(ref_midi, root_pc, mode, degree)
        chord_tag = theory.chord_label(mode, degree)
        for slot_idx, note in enumerate((root_n, third_n, fifth_n, octave_n)):
            item_tag = f"P{pad_idx + 1}_{chord_tag}_{slot_idx}"
            label = _program_sample_label(program_name, item_tag)
            name = _write_pitched_sample(base_audio, note - ref_midi, out_dir, label, used_names)
            pgm.set_sample_slot(buf, pad_idx, slot_idx, name, level=level,
                                 range_lower=FULL_VELOCITY[0], range_upper=FULL_VELOCITY[1],
                                 play_mode=play_mode)
        pgm.set_pad_midi_note(buf, pad_idx, root_n)
        pgm.set_pad_output(buf, pad_idx, output)
        if progress:
            progress(pad_idx + 1, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path


def generate_drum_variations(count, vary_pitch=False, pitch_intensity=0,
                              vary_volume=False, volume_intensity=0,
                              vary_envelope=False, envelope_intensity=0,
                              vary_filter=False, filter_intensity=0,
                              base_level=DRUM_VAR_BASE_LEVEL, rng=None):
    """
    Randomized per-pad parameter sets for "humanizing" repeated hits of one
    drum sample across `count` pads -- small variations in pitch, level,
    envelope (Attack/Decay), and filter (Type/Freq/Resonance), each
    independently toggled and scaled by its own 0-100 intensity.

    `base_level` is the pad level (0-127) every variation starts from --
    every pad gets exactly this when Volume isn't checked, and Volume's
    jitter is centered on it (not a fixed constant), so the overall
    loudness of the whole kit is still directly controllable regardless
    of whether Volume variation is on.

    Deliberately separate from build_drum_variation_program: generate once,
    then reuse the same list for both preview and the actual build, so
    what gets auditioned is exactly what gets exported rather than a fresh
    random draw at build time. Pass the same `rng` (e.g. random.Random(seed))
    to reproduce a specific set of variations.

    Returns a list of `count` dicts (semitone_shift, level, attack, decay,
    filter_type, filter_freq, filter_res) ready to hand straight to
    audio.render_pitched / pgm.set_sample_slot / set_pad_envelope /
    set_pad_filter. An unchecked parameter stays at the factory baseline
    for every variation.
    """
    rng = rng or random.Random()
    variations = []
    for _ in range(count):
        semitone_shift = 0.0
        if vary_pitch:
            max_cents = pitch_intensity / 100 * MAX_PITCH_CENTS
            semitone_shift = _signed_jitter(rng, max_cents) / 100

        level = base_level
        if vary_volume:
            max_jitter = volume_intensity / 100 * MAX_LEVEL_JITTER
            level = max(1, min(127, round(base_level + _signed_jitter(rng, max_jitter))))

        attack, decay = DRUM_VAR_BASE_ATTACK, DRUM_VAR_BASE_DECAY
        if vary_envelope:
            max_attack = envelope_intensity / 100 * MAX_ATTACK_JITTER
            max_decay = envelope_intensity / 100 * MAX_DECAY_JITTER
            attack = max(0, min(127, round(DRUM_VAR_BASE_ATTACK + _one_sided_jitter(rng, max_attack))))
            decay = max(0, min(127, round(DRUM_VAR_BASE_DECAY + _signed_jitter(rng, max_decay))))

        filter_type = pgm.FILTER_OFF
        filter_freq, filter_res = DRUM_VAR_BASE_FILTER_FREQ, DRUM_VAR_BASE_FILTER_RES
        if vary_filter:
            filter_type = pgm.FILTER_LOWPASS
            max_freq_jitter = filter_intensity / 100 * MAX_FILTER_FREQ_JITTER
            max_res_jitter = filter_intensity / 100 * MAX_FILTER_RES_JITTER
            filter_freq = max(0, min(127, round(
                DRUM_VAR_BASE_FILTER_FREQ + _signed_jitter(rng, max_freq_jitter))))
            filter_res = max(0, min(127, round(
                DRUM_VAR_BASE_FILTER_RES + _one_sided_jitter(rng, max_res_jitter))))

        variations.append({
            "semitone_shift": semitone_shift,
            "level": level,
            "attack": attack,
            "decay": decay,
            "filter_type": filter_type,
            "filter_freq": filter_freq,
            "filter_res": filter_res,
        })
    return variations


def build_drum_variation_program(sample_path, variations, out_dir, program_name, bank_idx=0,
                                  progress=None, force_mono=False,
                                  play_mode=PLAY_MODE_ONE_SHOT, output=pgm.OUTPUT_STEREO):
    """
    Renders `variations` (from generate_drum_variations) across pads
    1..len(variations) of the given bank (0-3), each a slightly pitched/
    leveled/enveloped/filtered take on the same dropped drum hit -- for
    round-robin use (manually alternating pads, or via a sequencer) on
    hardware like the MPC1000 that has no built-in round-robin engine of
    its own. Each pad keeps its own pad-index as its MIDI note (see
    reset_all_pad_notes), so every variation stays individually addressable.
    """
    if not 1 <= len(variations) <= 16:
        raise ValueError("variations must assign between 1 and 16 pads (one bank)")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    base_audio, _sr = audio.format_for_mpc(sample_path, force_mono=force_mono)

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    pgm.reset_all_pad_notes(buf)

    used_names = set()
    total = len(variations)
    for i, var in enumerate(variations):
        pad_idx = bank_idx * 16 + i
        label = _program_sample_label(program_name, f"VAR{i + 1}")
        name = _write_pitched_sample(base_audio, var["semitone_shift"], out_dir, label, used_names)
        pgm.set_sample_slot(buf, pad_idx, 0, name, level=var["level"],
                             range_lower=FULL_VELOCITY[0], range_upper=FULL_VELOCITY[1],
                             play_mode=play_mode)
        pgm.set_pad_envelope(buf, pad_idx, var["attack"], var["decay"])
        pgm.set_pad_filter(buf, pad_idx, var["filter_type"], var["filter_freq"], var["filter_res"])
        pgm.set_pad_output(buf, pad_idx, output)
        if progress:
            progress(i + 1, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path


def build_drum_kit_program(pad_settings, out_dir, program_name, progress=None):
    """
    Fills each assigned pad with its own drum-kit sample, one per pad, no
    pitch-shifting (each plays at its own natural pitch, like a chop).

    `pad_settings`: {pad_idx: {"sample_path", "force_mono", "play_mode",
    "output", "level"}} -- fully resolved per-pad settings (bank defaults
    already merged with any per-pad overrides by the caller, e.g. the GUI
    tab). "level" defaults to DEFAULT_LEVEL if omitted.
    Every sample is run through audio.format_for_mpc, so an arbitrary kit
    pulled together from anywhere (mixed sample rates/bit depths/channel
    counts) comes out MPC1000-ready the same way every other mode here
    does. Each pad keeps its own pad-index as its MIDI note (see
    reset_all_pad_notes), same baseline as every other build function.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    buf = pgm.load_template()
    pgm.clear_all_pads(buf)
    pgm.reset_all_pad_notes(buf)

    used_names = set()
    items = sorted(pad_settings.items())
    total = len(items)
    for done, (pad_idx, settings) in enumerate(items, start=1):
        base_audio, _sr = audio.format_for_mpc(
            settings["sample_path"], force_mono=settings.get("force_mono", False))
        item_tag = Path(settings["sample_path"]).stem.upper()
        cleaned_tag = "".join(c for c in item_tag if c.isalnum()) or "PAD"
        label = _program_sample_label(program_name, cleaned_tag[:10])
        name = _unique_name(pgm.sanitize_sample_name(label), used_names)
        audio.write_wav(Path(out_dir) / f"{name}.WAV", base_audio)
        pgm.set_sample_slot(buf, pad_idx, 0, name, level=settings.get("level", DEFAULT_LEVEL),
                             range_lower=FULL_VELOCITY[0], range_upper=FULL_VELOCITY[1],
                             play_mode=settings.get("play_mode", PLAY_MODE_ONE_SHOT))
        pgm.set_pad_output(buf, pad_idx, settings.get("output", pgm.OUTPUT_STEREO))
        if progress:
            progress(done, total)

    pgm.rebuild_note_pad_table(buf)
    pgm_path = out_dir / f"{program_name}.PGM"
    pgm.write_program(buf, pgm_path)
    return pgm_path
