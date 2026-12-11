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


def test_play_mode_byte_written_per_pad(tmp_path):
    sample = tmp_path / "tone.wav"
    _write_tone(sample)
    out_dir = tmp_path / "playmode_out"

    pgm_path = build.build_scale_program(str(sample), theory.note_name_to_pc("C"), "major",
                                          out_dir, "TESTPM", play_mode=build.PLAY_MODE_NOTE_ON)

    data = pgm_path.read_bytes()
    off = pgm.PADS_OFFSET + 22  # play_mode byte within sample slot 0
    assert data[off] == build.PLAY_MODE_NOTE_ON
