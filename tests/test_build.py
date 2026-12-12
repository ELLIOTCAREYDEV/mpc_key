import numpy as np
import soundfile as sf

from mpckey import build, pgm, theory


def _write_tone(path, freq=220.0, dur=0.2, sr=44100):
    t = np.linspace(0, dur, int(dur * sr), endpoint=False)
    tone = 0.3 * np.sin(2 * np.pi * freq * t)
    sf.write(path, tone, sr, subtype="PCM_16")


def _range_bytes(data, pad_idx, slot_idx=0):
    off = pgm.PADS_OFFSET + pad_idx * pgm.PAD_SIZE + slot_idx * pgm.SAMPLE_SIZE
    return data[off + 18], data[off + 19]


def test_build_scale_program_fills_64_pads(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "scale_out"

    pgm_path = build.build_scale_program(str(sample), theory.note_name_to_pc("C"), "major",
                                          out_dir, "TESTSCALE")

    assert pgm_path.stat().st_size == pgm.TOTAL_SIZE
    assert len(list(out_dir.glob("*.WAV"))) == 64
    assert _range_bytes(pgm_path.read_bytes(), 0) == (0, 127)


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

