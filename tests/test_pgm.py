from mpckey import pgm


def test_template_size():
    buf = pgm.load_template()
    assert len(buf) == pgm.TOTAL_SIZE == 10756


def test_sanitize_sample_name_truncates_and_cleans():
    assert pgm.sanitize_sample_name("abc") == "abc"
    assert len(pgm.sanitize_sample_name("x" * 30)) == 16
    assert pgm.sanitize_sample_name("a/b*c") == "a_b_c"


def test_set_sample_slot_round_trip():
    buf = pgm.load_template()
    pgm.set_sample_slot(buf, 0, 0, "HELLO", level=100, range_lower=0, range_upper=127,
                         tuning=12, play_mode=1)
    off = pgm.PADS_OFFSET
    assert buf[off:off + 16].rstrip(b"\x00") == b"HELLO"
    assert buf[off + 17] == 100
    # Hardware-verified order: lower bound byte comes first, then upper.
    assert buf[off + 18] == 0
    assert buf[off + 19] == 127
    assert buf[off + 22] == 1


def test_clear_sample_slot_uses_full_range_sentinel():
    buf = pgm.load_template()
    pgm.set_sample_slot(buf, 0, 0, "X", level=50, range_lower=10, range_upper=20)
    pgm.clear_sample_slot(buf, 0, 0)
    off = pgm.PADS_OFFSET
    assert buf[off:off + 16].rstrip(b"\x00") == b""
    assert buf[off + 17] == 0
    assert buf[off + 18] == 0
    assert buf[off + 19] == 127


def test_set_pad_midi_note_and_rebuild_table():
    buf = pgm.load_template()
    for pad_idx in range(pgm.PAD_COUNT):
        pgm.set_pad_midi_note(buf, pad_idx, pad_idx)  # distinct notes 0..63
    pgm.rebuild_note_pad_table(buf)

    reverse_offset = pgm.MIDI_SECTION_OFFSET + pgm.PAD_MIDI_NOTE_SIZE
    for pad_idx in range(pgm.PAD_COUNT):
        assert buf[reverse_offset + pad_idx] == pad_idx
    for note in range(64, 128):
        assert buf[reverse_offset + note] == pgm.NO_PAD


def test_set_pad_output_byte_offset():
    buf = pgm.load_template()
    pgm.set_pad_output(buf, 0, pgm.OUTPUT_PAIR_1_2)
    off = pgm.PADS_OFFSET + pgm.OUTPUT_OFFSET_IN_PAD
    assert buf[off] == pgm.OUTPUT_PAIR_1_2


def test_set_pad_envelope_byte_offsets_and_clamping():
    buf = pgm.load_template()
    pgm.set_pad_envelope(buf, 0, attack=20, decay=90)
    base = pgm.PADS_OFFSET
    assert buf[base + pgm.ATTACK_OFFSET_IN_PAD] == 20
    assert buf[base + pgm.DECAY_OFFSET_IN_PAD] == 90

    pgm.set_pad_envelope(buf, 0, attack=-5, decay=200)
    assert buf[base + pgm.ATTACK_OFFSET_IN_PAD] == 0
    assert buf[base + pgm.DECAY_OFFSET_IN_PAD] == 127


def test_set_pad_filter_byte_offsets_and_clamping():
    buf = pgm.load_template()
    pgm.set_pad_filter(buf, 0, pgm.FILTER_LOWPASS, freq=80, res=40)
    base = pgm.PADS_OFFSET
    assert buf[base + pgm.FILTER1_TYPE_OFFSET_IN_PAD] == pgm.FILTER_LOWPASS
    assert buf[base + pgm.FILTER1_FREQ_OFFSET_IN_PAD] == 80
    assert buf[base + pgm.FILTER1_RES_OFFSET_IN_PAD] == 40

    pgm.set_pad_filter(buf, 0, pgm.FILTER_HIGHPASS, freq=-10, res=999)
    assert buf[base + pgm.FILTER1_TYPE_OFFSET_IN_PAD] == pgm.FILTER_HIGHPASS
    assert buf[base + pgm.FILTER1_FREQ_OFFSET_IN_PAD] == 0
    assert buf[base + pgm.FILTER1_RES_OFFSET_IN_PAD] == 127


def test_factory_template_drum_variation_baselines():
    """
    Sanity-checks that the hand-picked baseline constants in build.py
    (DRUM_VAR_BASE_*) actually match the factory template's own defaults
    at these offsets -- if the template ever changes, this should catch
    the mismatch rather than silently humanizing against the wrong values.
    """
    buf = pgm.load_template()
    base = pgm.PADS_OFFSET
    assert buf[base + pgm.ATTACK_OFFSET_IN_PAD] == 0
    assert buf[base + pgm.DECAY_OFFSET_IN_PAD] == 5
    assert buf[base + pgm.FILTER1_TYPE_OFFSET_IN_PAD] == pgm.FILTER_OFF
    assert buf[base + pgm.FILTER1_FREQ_OFFSET_IN_PAD] == 100
    assert buf[base + pgm.FILTER1_RES_OFFSET_IN_PAD] == 0


def test_write_program_round_trip(tmp_path):
    buf = pgm.load_template()
    out = tmp_path / "test.PGM"
    pgm.write_program(buf, out)
    assert out.read_bytes() == bytes(buf)
