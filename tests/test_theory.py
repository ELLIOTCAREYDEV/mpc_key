import pytest

from mpckey import theory


def test_note_name_to_pc_and_flats():
    assert theory.note_name_to_pc("C") == 0
    assert theory.note_name_to_pc("C#") == 1
    assert theory.note_name_to_pc("Db") == 1


def test_midi_name_round_trip():
    assert theory.midi_to_name(60) == "C3"
    assert theory.name_to_midi("C3") == 60
    assert theory.midi_to_name(61) == "C#3"
    assert theory.name_to_midi("C#3") == 61


def test_nearest_root_midi_exact_match():
    assert theory.nearest_root_midi(0, around_midi=60) == 60  # C at midi 60 exactly


def test_scale_window_returns_64_in_range_notes():
    notes = theory.scale_window(0, "major", 60, count=64)
    assert len(notes) == 64
    major_pcs = {0, 2, 4, 5, 7, 9, 11}
    assert all(n % 12 in major_pcs for n in notes)
    assert notes == sorted(notes)


def test_scale_notes_from_starts_at_the_given_octave_and_ascends():
    start_midi = theory.name_to_midi("C2")
    notes = theory.scale_notes_from(0, "major", start_midi, count=16)
    assert len(notes) == 16
    assert theory.midi_to_name(notes[0]) == "C2"
    assert notes == sorted(notes)
    major_pcs = {0, 2, 4, 5, 7, 9, 11}
    assert all(n % 12 in major_pcs for n in notes)


def test_scale_notes_from_returns_fewer_near_top_of_midi_range():
    notes = theory.scale_notes_from(0, "major", 120, count=16)
    assert 0 < len(notes) < 16
    assert all(n <= 127 for n in notes)


def test_chord_notes_builds_root_third_fifth_octave():
    root, third, fifth, octave = theory.chord_notes(60, 0, "major", 0)
    assert root == 60
    assert octave == root + 12
    assert third - root == 4  # major third
    assert fifth - root == 7  # perfect fifth


@pytest.mark.parametrize("mode", theory.MODE_ORDER)
def test_midi_chord_map_sevenths_follow_each_mode(mode):
    chords = theory.midi_chord_map_notes(60, 0, mode, 16)
    intervals = theory.SCALE_INTERVALS[mode]

    assert len(chords) == 16
    for degree in range(8):
        scale_note = lambda step: 60 + 12 * (step // 7) + intervals[step % 7]
        assert chords[degree] == (scale_note(degree), scale_note(degree + 2),
                                  scale_note(degree + 4), scale_note(degree) + 12)
        assert chords[degree + 8] == tuple(scale_note(degree + step) for step in (0, 2, 4, 6))


def test_midi_chord_map_includes_major_and_half_diminished_sevenths():
    chords = theory.midi_chord_map_notes(60, 0, "major", 16)
    assert chords[8] == (60, 64, 67, 71)
    assert chords[14] == (71, 74, 77, 81)
    assert chords[15] == (72, 76, 79, 83)


# Hand-verified against the interval math for each of the 7 church modes
# (see theory._triad_quality_and_numeral); major/minor also match the
# hand-authored tables these replaced.
EXPECTED_CHORD_LABELS = {
    "major":      ["I_maj", "ii_min", "iii_min", "IV_maj", "V_maj", "vi_min", "vii_dim"],
    "dorian":     ["i_min", "ii_min", "III_maj", "IV_maj", "v_min", "vi_dim", "VII_maj"],
    "phrygian":   ["i_min", "II_maj", "III_maj", "iv_min", "v_dim", "VI_maj", "vii_min"],
    "lydian":     ["I_maj", "II_maj", "iii_min", "iv_dim", "V_maj", "vi_min", "vii_min"],
    "mixolydian": ["I_maj", "ii_min", "iii_dim", "IV_maj", "v_min", "vi_min", "VII_maj"],
    "minor":      ["i_min", "ii_dim", "III_maj", "iv_min", "v_min", "VI_maj", "VII_maj"],
    "locrian":    ["i_dim", "II_maj", "iii_min", "iv_min", "V_maj", "VI_maj", "vii_min"],
}


@pytest.mark.parametrize("mode", list(EXPECTED_CHORD_LABELS))
def test_chord_label_sequence_per_mode(mode):
    labels = [theory.chord_label(mode, degree) for degree in range(7)]
    assert labels == EXPECTED_CHORD_LABELS[mode]


def test_chord_label_octave_bonus_pad():
    # Row-of-8 mode's 8th pad is the root chord one octave up (degree 7).
    assert theory.chord_label("major", 7) == "I_8ve_maj"
