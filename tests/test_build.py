import random

import numpy as np
import pytest
import soundfile as sf

from mpckey import build, pgm, theory


def _write_tone(path, freq=220.0, dur=0.2, sr=44100):
    t = np.linspace(0, dur, int(dur * sr), endpoint=False)
    tone = 0.3 * np.sin(2 * np.pi * freq * t)
    sf.write(path, tone, sr, subtype="PCM_16")


def _range_bytes(data, pad_idx, slot_idx=0):
    off = pgm.PADS_OFFSET + pad_idx * pgm.PAD_SIZE + slot_idx * pgm.SAMPLE_SIZE
    return data[off + 18], data[off + 19]


def _level_byte(data, pad_idx, slot_idx=0):
    off = pgm.PADS_OFFSET + pad_idx * pgm.PAD_SIZE + slot_idx * pgm.SAMPLE_SIZE
    return data[off + 17]


def test_build_scale_program_fills_64_pads(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "scale_out"

    pgm_path = build.build_scale_program(str(sample), theory.note_name_to_pc("C"), "major",
                                          out_dir, "TESTSCALE")

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 64
    assert _range_bytes(pgm_path.read_bytes(), 0) == (0, 127)


def test_build_scale_program_defaults_to_level_70_and_is_manually_settable(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)

    default_path = build.build_scale_program(str(sample), theory.note_name_to_pc("C"), "major",
                                              tmp_path / "scale_default", "DEFAULTLVL")
    assert build.DEFAULT_LEVEL == 70
    assert _level_byte(default_path.read_bytes(), 0) == 70

    manual_path = build.build_scale_program(str(sample), theory.note_name_to_pc("C"), "major",
                                             tmp_path / "scale_manual", "MANUALLVL", level=45)
    assert _level_byte(manual_path.read_bytes(), 0) == 45


def test_build_custom_program_level_is_settable(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "custom_level_out"

    pgm_path = build.build_custom_program(
        [str(sample), None, None, None], {0: 60}, theory.note_name_to_pc("C"),
        out_dir, "CUSTOMLVL", level=55)
    assert _level_byte(pgm_path.read_bytes(), 0) == 55


def test_build_chop_program_level_is_settable(tmp_path):
    sr = 44100
    tone = 0.3 * np.sin(np.linspace(0, 20, int(0.1 * sr)))
    data = np.concatenate([np.zeros(int(0.05 * sr)), tone, np.zeros(int(0.05 * sr))])
    out_dir = tmp_path / "chop_level_out"

    pgm_path, _dropped = build.build_chop_program(data, [0.5], out_dir, "CHOPLVL", level=90)
    assert _level_byte(pgm_path.read_bytes(), 0) == 90


def test_build_chord_program_level_is_settable(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "chord_level_out"

    pgm_path = build.build_chord_program(str(sample), theory.note_name_to_pc("A"), "minor", 4,
                                          out_dir, "CHORDLVL", level=60)
    assert _level_byte(pgm_path.read_bytes(), 0) == 60


def test_build_midi_map_program_has_no_samples_and_unique_notes(tmp_path):
    out_dir = tmp_path / "midi_map_out"

    pgm_path = build.build_midi_map_program(theory.note_name_to_pc("C"), "major", out_dir, "MIDIMAP")

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 0  # no audio at all in this mode

    data = pgm_path.read_bytes()
    major_pcs = {0, 2, 4, 5, 7, 9, 11}
    notes = []
    for pad_idx in range(pgm.PAD_COUNT):
        assert _sample_name(data, pad_idx) == ""  # confirmed fine on hardware: still sends MIDI
        note = data[pgm.MIDI_SECTION_OFFSET + pad_idx]
        assert note % 12 in major_pcs
        notes.append(note)

    assert notes == sorted(notes)
    assert len(set(notes)) == pgm.PAD_COUNT  # all unique -- no reverse-table collisions

    reverse_offset = pgm.MIDI_SECTION_OFFSET + pgm.PAD_MIDI_NOTE_SIZE
    for pad_idx, note in enumerate(notes):
        assert data[reverse_offset + note] == pad_idx


def test_build_midi_chord_map_program_spreads_each_chord_across_a_row(tmp_path):
    out_dir = tmp_path / "midi_chord_map_out"
    root_pc = theory.note_name_to_pc("C")

    pgm_path = build.build_midi_chord_map_program(root_pc, "major", 4, out_dir, "MIDICHORD")

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 0  # no audio in this mode either

    data = pgm_path.read_bytes()
    ref_midi = theory.nearest_root_midi(root_pc)
    for chord_idx, degree in enumerate(theory.ROW4_DEGREES):
        expected = theory.chord_notes(ref_midi, root_pc, "major", degree)
        for slot_idx, expected_note in enumerate(expected):
            pad_idx = chord_idx * 4 + slot_idx
            assert _sample_name(data, pad_idx) == ""  # pure MIDI trigger, no sample
            assert data[pgm.MIDI_SECTION_OFFSET + pad_idx] == expected_note

    # Pads past the 4 chords x 4 pads used are untouched (own pad-index baseline).
    assert data[pgm.MIDI_SECTION_OFFSET + 16] == 16


def test_build_midi_chord_map_program_row8_uses_32_pads(tmp_path):
    out_dir = tmp_path / "midi_chord_map_row8_out"
    pgm_path = build.build_midi_chord_map_program(
        theory.note_name_to_pc("A"), "minor", 8, out_dir, "MIDICHORD8")
    data = pgm_path.read_bytes()
    # Every pad across all 8 chords (32 pads) got a real chord-tone note,
    # not left at the reset_all_pad_notes baseline of its own index --
    # chord tones can coincidentally equal a pad's own index, so check the
    # whole set matches theory's own computation instead of a single pad.
    ref_midi = theory.nearest_root_midi(theory.note_name_to_pc("A"))
    for chord_idx, degree in enumerate(theory.ROW8_DEGREES):
        expected = theory.chord_notes(ref_midi, theory.note_name_to_pc("A"), "minor", degree)
        for slot_idx, expected_note in enumerate(expected):
            pad_idx = chord_idx * 4 + slot_idx
            assert data[pgm.MIDI_SECTION_OFFSET + pad_idx] == expected_note


@pytest.mark.parametrize("root_pc,mode,ref_midi", [(0, "major", 60), (9, "minor", 57), (0, "dorian", 0)])
def test_build_midi_chord_map_program_row16_uses_all_pads(tmp_path, root_pc, mode, ref_midi):
    progress = []
    pgm_path = build.build_midi_chord_map_program(
        root_pc, mode, 16, tmp_path, "MIDICHORD16", ref_midi,
        lambda done, total: progress.append((done, total)))
    data = pgm_path.read_bytes()
    chords = theory.midi_chord_map_notes(ref_midi, root_pc, mode, 16)
    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert not list(tmp_path.glob("*.WAV"))
    assert list(data[pgm.MIDI_SECTION_OFFSET:pgm.MIDI_SECTION_OFFSET + pgm.PAD_COUNT]) == [
        note for chord in chords for note in chord]
    assert all(_sample_name(data, pad_idx) == "" for pad_idx in range(pgm.PAD_COUNT))
    assert progress == [(i, 16) for i in range(1, 17)]


@pytest.mark.parametrize("root", [-1, 108, 127])
def test_build_midi_chord_map_row16_rejects_out_of_range_notes(tmp_path, root):
    with pytest.raises(ValueError, match="0-127"):
        build.build_midi_chord_map_program(0, "major", 16, tmp_path, "BAD", root)
    assert not list(tmp_path.iterdir())


def test_build_midi_chord_map_program_rejects_bad_row_size(tmp_path):
    with pytest.raises(ValueError):
        build.build_midi_chord_map_program(0, "major", 5, tmp_path, "BAD")


def test_build_chord_program_fills_row8(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "chord_out"

    pgm_path = build.build_chord_program(str(sample), theory.note_name_to_pc("A"), "minor", 8,
                                          out_dir, "TESTCHORD")

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 32


def test_build_chop_program_assigns_pads_and_reports_no_drops(tmp_path):
    sr = 44100
    tone = 0.3 * np.sin(np.linspace(0, 20, int(0.1 * sr)))
    data = np.concatenate([np.zeros(int(0.05 * sr)), tone, np.zeros(int(0.05 * sr))])
    out_dir = tmp_path / "chop_out"

    pgm_path, dropped = build.build_chop_program(data, [0.5], out_dir, "TESTCHOP")

    assert dropped == 0
    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 2


def test_build_chop_program_shuffle_pads_keeps_same_chops_different_order(tmp_path):
    sr = 44100
    seg_len = int(0.1 * sr)
    levels = [0.1, 0.2, 0.3, 0.4]
    data = np.concatenate([np.full(seg_len, level) for level in levels])
    markers = [0.25, 0.5, 0.75]

    def pad_levels(out_dir, **kwargs):
        pgm_path, _dropped = build.build_chop_program(data, markers, out_dir, "SHUFTEST", **kwargs)
        pgm_data = pgm_path.read_bytes()
        result = []
        for pad_idx in range(len(levels)):
            name = _sample_name(pgm_data, pad_idx)
            wav, _sr = sf.read(out_dir / f"{name}.WAV")
            result.append(round(float(np.mean(np.abs(wav))), 2))
        return result

    sequential = pad_levels(tmp_path / "noshuf")
    assert sequential == levels

    shuffled = pad_levels(tmp_path / "shuf", shuffle_pads=True, rng=random.Random(0))
    assert sorted(shuffled) == sorted(levels)  # same chops
    assert shuffled != levels  # just reassigned to different pads


def test_build_chop_program_drops_excess_past_64_pads(tmp_path):
    sr = 44100
    data = np.zeros(sr)  # 1 second; markers alone define the chop count
    markers = sorted(i / 100 for i in range(1, 100))  # 99 markers -> 100 chops
    out_dir = tmp_path / "chop_overflow_out"

    pgm_path, dropped = build.build_chop_program(data, markers, out_dir, "TESTOVERFLOW")

    assert dropped == 100 - pgm.PAD_COUNT
    assert len(list(out_dir.glob("*.WAV"))) == pgm.PAD_COUNT


def test_cross_program_sample_names_dont_collide(tmp_path):
    sample_a = tmp_path / "a.wav"
    sample_b = tmp_path / "b.wav"
    _write_tone(sample_a, freq=220.0)
    _write_tone(sample_b, freq=440.0)
    shared_dir = tmp_path / "shared"

    build.build_scale_program(str(sample_a), theory.note_name_to_pc("C"), "major",
                               shared_dir, "RHODES_CMAJ_SC")
    build.build_scale_program(str(sample_b), theory.note_name_to_pc("C"), "major",
                               shared_dir, "PLUCK_CMAJ_SC")

    assert len(list(shared_dir.glob("*.WAV"))) == 128  # no overwrites between the two programs


def test_output_routing_byte_written_per_pad(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "output_out"

    pgm_path = build.build_scale_program(str(sample), theory.note_name_to_pc("C"), "major",
                                          out_dir, "TESTOUT", output=pgm.OUTPUT_CHANNEL_3)

    data = pgm_path.read_bytes()
    off = pgm.PADS_OFFSET + pgm.OUTPUT_OFFSET_IN_PAD
    assert data[off] == pgm.OUTPUT_CHANNEL_3


def _sample_name(data, pad_idx):
    off = pgm.PADS_OFFSET + pad_idx * pgm.PAD_SIZE
    return data[off:off + 16].rstrip(b"\x00").decode("ascii")


def test_build_custom_program_uses_each_pads_own_bank_sample(tmp_path):
    sample_a = tmp_path / "a.wav"
    sample_c = tmp_path / "c.wav"
    _write_tone(sample_a, freq=220.0)
    _write_tone(sample_c, freq=330.0)
    out_dir = tmp_path / "custom_out"

    bank_samples = [str(sample_a), None, str(sample_c), None]
    pad_notes = {
        0: 60,   # bank A
        5: 64,   # bank A
        20: 67,  # bank B -- no sample, should be skipped
        35: 67,  # bank C
    }

    pgm_path = build.build_custom_program(bank_samples, pad_notes, theory.note_name_to_pc("C"),
                                           out_dir, "TESTCUSTOM")

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 3  # pad 20 skipped, no bank B sample

    data = pgm_path.read_bytes()
    for pad_idx in (0, 5, 35):
        assert _sample_name(data, pad_idx) != ""
        assert _range_bytes(data, pad_idx) == (0, 127)
    assert _sample_name(data, 20) == ""  # unresolved pad stays empty


def test_build_custom_program_duplicate_note_same_bank_stays_distinct(tmp_path):
    """
    Regression test: two different pads in the same bank assigned the same
    note (e.g. via "Copy notes") used to collide once the combined label
    hit the 16-char PGM name-field cap -- _unique_name's disambiguating
    suffix got silently truncated back off when written into the PGM,
    leaving the second pad's entry pointing at the first pad's file
    instead of its own (which does exist on disk, just unreferenced).
    """
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "dup_note_out"

    pgm_path = build.build_custom_program(
        [str(sample), None, None, None], {0: 60, 1: 60}, theory.note_name_to_pc("C"),
        out_dir, "SOMEWHATLONGPROGRAMNAME")

    data = pgm_path.read_bytes()
    name0 = _sample_name(data, 0)
    name1 = _sample_name(data, 1)

    assert name0 != name1
    assert (out_dir / f"{name0}.WAV").exists()
    assert (out_dir / f"{name1}.WAV").exists()


def _midi_note(data, pad_idx):
    return data[pgm.MIDI_SECTION_OFFSET + pad_idx]


def _note_pad_reverse(data, note):
    return data[pgm.MIDI_SECTION_OFFSET + pgm.PAD_MIDI_NOTE_SIZE + note]


def test_build_custom_program_same_note_across_banks_stays_independently_reachable(tmp_path):
    """
    Regression test: assigning the same musical note to pads in different
    banks (exactly what "Copy notes" produces) used to leave only the
    highest pad index reachable via the MIDI note -> pad reverse-lookup
    table, since the hardware's table can only hold one pad per note and
    build_custom_program was writing the literal musical note into every
    assigned pad's midi_note field. Each pad now gets its own pad index as
    its MIDI note instead, decoupled from the note used for pitch-shifting,
    so every assigned pad stays independently reachable regardless of how
    many other pads (in this or any other bank) share the same note.
    """
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "same_note_banks_out"

    bank_samples = [str(sample), str(sample), None, None]
    pad_notes = {0: 60, 16: 60}  # Bank A pad0 and Bank B pad16, same note

    pgm_path = build.build_custom_program(bank_samples, pad_notes, theory.note_name_to_pc("C"),
                                           out_dir, "SAMENOTE")
    data = pgm_path.read_bytes()

    note0, note16 = _midi_note(data, 0), _midi_note(data, 16)
    assert note0 != note16
    assert _note_pad_reverse(data, note0) == 0
    assert _note_pad_reverse(data, note16) == 16


def test_build_scale_program_has_no_stale_factory_default_notes(tmp_path):
    """
    clear_all_pads() never touched the per-pad midi_note field, only
    sample slots -- any pad a build function doesn't explicitly assign a
    note to kept the factory template's leftover value (e.g. pad 36
    defaults to note 60), which could silently steal the MIDI reverse-
    lookup table's one slot for that note away from a pad that actually
    has a sample. reset_all_pad_notes() gives every pad a safe baseline
    (its own pad index) before any mode-specific assignment runs.
    """
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "no_stale_out"

    # Only 2 pads assigned -- the other 62 must not retain factory defaults.
    pgm_path = build.build_custom_program([str(sample), None, None, None], {0: 60},
                                           theory.note_name_to_pc("C"), out_dir, "NOSTALE")
    data = pgm_path.read_bytes()

    assert _midi_note(data, 36) == 36  # not the factory default (60)
    assert _note_pad_reverse(data, 36) == 36  # pad 36's own (baseline) note, unstolen


def test_build_custom_program_no_assigned_pads_writes_empty_program(tmp_path):
    out_dir = tmp_path / "custom_empty_out"
    pgm_path = build.build_custom_program([None, None, None, None], {}, 0, out_dir, "EMPTY")
    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 0


def test_play_mode_byte_written_per_pad(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "playmode_out"

    pgm_path = build.build_scale_program(str(sample), theory.note_name_to_pc("C"), "major",
                                          out_dir, "TESTPM", play_mode=build.PLAY_MODE_NOTE_ON)

    data = pgm_path.read_bytes()
    off = pgm.PADS_OFFSET + 22  # play_mode byte within sample slot 0
    assert data[off] == build.PLAY_MODE_NOTE_ON


def test_unique_name_never_exceeds_max_len_even_with_many_collisions():
    base = "A" * 16  # already at the cap -- no room to just append a suffix
    used = set()
    names = [build._unique_name(base, used) for _ in range(12)]

    assert len(names) == len(set(names))  # all distinct
    assert all(len(n) <= 16 for n in names)  # never overflows the PGM field


def _simulated_dos_short_name(long_name, used_short_names):
    """A faithful-enough simulation of Windows/DOS 8.3 short-name generation,
    to check our own names don't collide once a filesystem auto-truncates
    them -- the MPC1000 almost certainly resolves files this way
    internally, even though it displays the long name from the PGM."""
    valid = "".join(c for c in long_name.upper() if c.isalnum())
    base6 = valid[:6] if valid else "NONAME"
    candidate = base6
    n = 1
    while candidate in used_short_names:
        n += 1
        suffix = f"~{n}"
        candidate = f"{base6[:8 - len(suffix)]}{suffix}"
    used_short_names.add(candidate)
    return candidate


def test_custom_program_names_survive_8_3_short_name_truncation(tmp_path):
    """
    Regression test: item_tag (bank+pad) must come before the program tag
    in each filename, not after -- otherwise every file in one build
    shares a long common prefix and would only differ, under 8.3 short-
    name truncation, by an auto-incrementing suffix neither we nor the
    PGM control. That's indistinguishable in principle from the earlier
    truncation bug (same-bank-same-note collision), just happening a
    layer down, at the filesystem rather than the PGM's own field.
    """
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "shortname_out"

    bank_samples = [str(sample)] * 4
    pad_notes = {i * 16: 60 for i in range(4)}  # same note, every bank

    build.build_custom_program(bank_samples, pad_notes, theory.note_name_to_pc("C"),
                                out_dir, "MYCUSTOMPROGRAM")

    wavs = sorted(w.stem for w in out_dir.glob("*.WAV"))
    assert len(wavs) == 4

    used_short_names = set()
    short_names = [_simulated_dos_short_name(name, used_short_names) for name in wavs]
    assert len(short_names) == len(set(short_names))


def test_generate_drum_variations_unchecked_options_stay_at_baseline():
    variations = build.generate_drum_variations(4)
    for var in variations:
        assert var["semitone_shift"] == 0.0
        assert var["level"] == build.DRUM_VAR_BASE_LEVEL
        assert var["attack"] == build.DRUM_VAR_BASE_ATTACK
        assert var["decay"] == build.DRUM_VAR_BASE_DECAY
        assert var["filter_type"] == pgm.FILTER_OFF
        assert var["filter_freq"] == build.DRUM_VAR_BASE_FILTER_FREQ
        assert var["filter_res"] == build.DRUM_VAR_BASE_FILTER_RES


def test_generate_drum_variations_checked_options_jitter_within_bounds():
    variations = build.generate_drum_variations(
        8, vary_pitch=True, pitch_intensity=100, vary_volume=True, volume_intensity=100,
        vary_envelope=True, envelope_intensity=100, vary_filter=True, filter_intensity=100,
        rng=random.Random(0))

    assert len(variations) == 8
    max_cents = build.MAX_PITCH_CENTS / 100
    for var in variations:
        assert -max_cents <= var["semitone_shift"] <= max_cents
        assert 1 <= var["level"] <= 127
        assert 0 <= var["attack"] <= 127
        assert 0 <= var["decay"] <= 127
        assert var["filter_type"] == pgm.FILTER_LOWPASS
        assert 0 <= var["filter_freq"] <= 127
        assert 0 <= var["filter_res"] <= 127

    # Not all identical -- actually randomized, not just clamped to one edge.
    assert len({v["level"] for v in variations}) > 1


def test_generate_drum_variations_pitch_never_lands_imperceptibly_near_zero():
    """
    Regression test: a plain symmetric uniform(-max, max) draw lands near
    zero exactly as often as near the edges, so with only a handful of
    pads it's easy for one or two to come out as an inaudible fraction of
    a cent even at 100% intensity -- this is what a hardware test reported
    as "pitch did not seem to work" (a couple of the 8 draws happened to
    be only a few cents, imperceptible on a short drum hit, even though
    the rest were clearly audible). Every draw must now keep at least
    MIN_JITTER_FRACTION of the available range.
    """
    variations = build.generate_drum_variations(
        50, vary_pitch=True, pitch_intensity=100, rng=random.Random(0))
    max_cents = build.MAX_PITCH_CENTS
    min_cents = build.MIN_JITTER_FRACTION * max_cents
    for var in variations:
        cents = abs(var["semitone_shift"] * 100)
        assert min_cents - 1e-9 <= cents <= max_cents + 1e-9


def test_generate_drum_variations_zero_intensity_is_still_at_baseline():
    variations = build.generate_drum_variations(
        4, vary_pitch=True, pitch_intensity=0, vary_volume=True, volume_intensity=0,
        rng=random.Random(0))
    for var in variations:
        assert var["semitone_shift"] == 0.0
        assert var["level"] == build.DRUM_VAR_BASE_LEVEL


def test_generate_drum_variations_same_rng_seed_is_reproducible():
    a = build.generate_drum_variations(6, vary_pitch=True, pitch_intensity=50, rng=random.Random(42))
    b = build.generate_drum_variations(6, vary_pitch=True, pitch_intensity=50, rng=random.Random(42))
    assert a == b


def test_generate_drum_variations_base_level_is_settable_and_jitter_centers_on_it():
    # Volume unchecked -- every pad should land exactly on the chosen base.
    variations = build.generate_drum_variations(4, base_level=40)
    assert all(var["level"] == 40 for var in variations)

    # Volume checked -- jitter should center on the chosen base, not the
    # module's own default constant.
    varied = build.generate_drum_variations(
        30, vary_volume=True, volume_intensity=100, base_level=40, rng=random.Random(0))
    levels = [v["level"] for v in varied]
    assert all(1 <= lvl <= 127 for lvl in levels)
    assert abs(sum(levels) / len(levels) - 40) < 10  # centered near 40, not near 70 or 100


def test_build_drum_variation_program_assigns_pads_in_chosen_bank(tmp_path):
    sample = tmp_path / "kick.wav"
    _write_tone(sample)
    out_dir = tmp_path / "drumvar_out"

    variations = build.generate_drum_variations(
        4, vary_pitch=True, pitch_intensity=50, vary_volume=True, volume_intensity=50,
        vary_envelope=True, envelope_intensity=50, vary_filter=True, filter_intensity=50,
        rng=random.Random(1))

    pgm_path = build.build_drum_variation_program(
        str(sample), variations, out_dir, "DRUMVAR", bank_idx=2)

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 4

    data = pgm_path.read_bytes()
    bank_offset = 2 * 16
    for i, var in enumerate(variations):
        pad_idx = bank_offset + i
        assert _sample_name(data, pad_idx) != ""
        off = pgm.PADS_OFFSET + pad_idx * pgm.PAD_SIZE
        assert data[off + pgm.ATTACK_OFFSET_IN_PAD] == var["attack"]
        assert data[off + pgm.DECAY_OFFSET_IN_PAD] == var["decay"]
        assert data[off + pgm.FILTER1_TYPE_OFFSET_IN_PAD] == var["filter_type"]
        assert data[off + pgm.FILTER1_FREQ_OFFSET_IN_PAD] == var["filter_freq"]
        assert data[off + pgm.FILTER1_RES_OFFSET_IN_PAD] == var["filter_res"]
    # Pads outside the chosen bank are untouched.
    assert _sample_name(data, 0) == ""


def test_build_drum_variation_program_pads_stay_individually_addressable(tmp_path):
    """Each variation pad keeps its own pad-index MIDI note (same baseline
    as every other build function) so round-robin assignment across pads
    -- the whole point of this feature -- stays reachable via MIDI too."""
    sample = tmp_path / "kick.wav"
    _write_tone(sample)
    out_dir = tmp_path / "drumvar_notes_out"

    variations = build.generate_drum_variations(4)
    pgm_path = build.build_drum_variation_program(str(sample), variations, out_dir, "DRUMVAR")
    data = pgm_path.read_bytes()

    for pad_idx in range(4):
        assert _midi_note(data, pad_idx) == pad_idx
        assert _note_pad_reverse(data, pad_idx) == pad_idx


def test_build_drum_variation_program_rejects_bad_variation_counts(tmp_path):
    sample = tmp_path / "kick.wav"
    _write_tone(sample)
    with pytest.raises(ValueError):
        build.build_drum_variation_program(str(sample), [], tmp_path / "out", "EMPTY")
    with pytest.raises(ValueError):
        build.build_drum_variation_program(
            str(sample), build.generate_drum_variations(17), tmp_path / "out2", "TOOMANY")


def test_build_drum_kit_program_writes_each_pad_its_own_sample(tmp_path):
    kick = tmp_path / "kick.wav"
    snare = tmp_path / "snare.wav"
    _write_tone(kick, freq=100.0)
    _write_tone(snare, freq=400.0)
    out_dir = tmp_path / "drumkit_out"

    pad_settings = {
        0: {"sample_path": str(kick), "force_mono": False,
            "play_mode": build.PLAY_MODE_ONE_SHOT, "output": pgm.OUTPUT_STEREO},
        16: {"sample_path": str(snare), "force_mono": True,
             "play_mode": build.PLAY_MODE_NOTE_ON, "output": pgm.OUTPUT_CHANNEL_1},
    }
    pgm_path = build.build_drum_kit_program(pad_settings, out_dir, "TESTKIT")

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 2

    data = pgm_path.read_bytes()
    assert _sample_name(data, 0) != ""
    assert _sample_name(data, 16) != ""
    assert _sample_name(data, 1) == ""  # unassigned pad stays empty

    off0 = pgm.PADS_OFFSET + 0 * pgm.PAD_SIZE
    off16 = pgm.PADS_OFFSET + 16 * pgm.PAD_SIZE
    assert data[off0 + 22] == build.PLAY_MODE_ONE_SHOT
    assert data[off16 + 22] == build.PLAY_MODE_NOTE_ON
    assert data[pgm.PADS_OFFSET + pgm.OUTPUT_OFFSET_IN_PAD] == pgm.OUTPUT_STEREO
    assert data[off16 + pgm.OUTPUT_OFFSET_IN_PAD] == pgm.OUTPUT_CHANNEL_1


def test_build_drum_kit_program_level_defaults_and_is_overridable_per_pad(tmp_path):
    kick = tmp_path / "kick.wav"
    snare = tmp_path / "snare.wav"
    _write_tone(kick, freq=100.0)
    _write_tone(snare, freq=400.0)
    out_dir = tmp_path / "drumkit_level_out"

    pad_settings = {
        0: {"sample_path": str(kick)},  # no "level" key -> falls back to DEFAULT_LEVEL
        16: {"sample_path": str(snare), "level": 110},
    }
    pgm_path = build.build_drum_kit_program(pad_settings, out_dir, "KITLVL")
    data = pgm_path.read_bytes()
    assert _level_byte(data, 0) == build.DEFAULT_LEVEL == 70
    assert _level_byte(data, 16) == 110

    # Mono setting actually applied to the written audio.
    mono_wav = next(w for w in out_dir.glob("*.WAV") if "SNARE" in w.stem)
    mono_data, _sr = sf.read(mono_wav)
    assert mono_data.ndim == 1


def test_build_drum_kit_program_pads_stay_individually_addressable(tmp_path):
    kick = tmp_path / "kick.wav"
    _write_tone(kick)
    out_dir = tmp_path / "drumkit_notes_out"
    pad_settings = {i: {"sample_path": str(kick)} for i in (0, 1, 16, 32)}

    pgm_path = build.build_drum_kit_program(pad_settings, out_dir, "NOTETEST")
    data = pgm_path.read_bytes()
    for pad_idx in (0, 1, 16, 32):
        assert _midi_note(data, pad_idx) == pad_idx
        assert _note_pad_reverse(data, pad_idx) == pad_idx


def test_build_drum_kit_program_names_dont_collide_across_pads(tmp_path):
    """Two samples with the same filename stem (from different folders,
    e.g. two kits each with their own 'kick.wav') must not collide."""
    dir_a = tmp_path / "kit_a"
    dir_b = tmp_path / "kit_b"
    dir_a.mkdir()
    dir_b.mkdir()
    kick_a = dir_a / "kick.wav"
    kick_b = dir_b / "kick.wav"
    _write_tone(kick_a, freq=100.0)
    _write_tone(kick_b, freq=500.0)
    out_dir = tmp_path / "drumkit_dupname_out"

    pad_settings = {
        0: {"sample_path": str(kick_a)},
        1: {"sample_path": str(kick_b)},
    }
    pgm_path = build.build_drum_kit_program(pad_settings, out_dir, "DUPNAME")
    data = pgm_path.read_bytes()
    name0 = _sample_name(data, 0)
    name1 = _sample_name(data, 1)
    assert name0 != name1
    assert (out_dir / f"{name0}.WAV").exists()
    assert (out_dir / f"{name1}.WAV").exists()

