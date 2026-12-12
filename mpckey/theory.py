"""Music theory helpers: note/MIDI conversion, scales, and diatonic chords."""

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

SCALE_INTERVALS = {
    "major":      [0, 2, 4, 5, 7, 9, 11],   # Ionian
    "dorian":     [0, 2, 3, 5, 7, 9, 10],
    "phrygian":   [0, 1, 3, 5, 7, 8, 10],
    "lydian":     [0, 2, 4, 6, 7, 9, 11],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "minor":      [0, 2, 3, 5, 7, 8, 10],   # Aeolian
    "locrian":    [0, 1, 3, 5, 6, 8, 10],
}
MODE_ORDER = ["major", "dorian", "phrygian", "lydian", "mixolydian", "minor", "locrian"]
MODE_ABBREV = {
    "major": "MA", "dorian": "DO", "phrygian": "PH", "lydian": "LY",
    "mixolydian": "MX", "minor": "MI", "locrian": "LO",
}

BASE_NUMERALS = ["I", "II", "III", "IV", "V", "VI", "VII"]


def _triad_quality_and_numeral(intervals, degree_in_oct):
    """
    Derive a diatonic triad's quality and Roman numeral straight from the
    scale's own interval pattern, rather than hand-authoring a table per
    mode (easy to transcribe wrong, and doesn't scale to new modes).
    """
    n = len(intervals)

    def abs_semitone(deg):
        octave, pos = divmod(deg, n)
        return 12 * octave + intervals[pos]

    root = abs_semitone(degree_in_oct)
    third = abs_semitone(degree_in_oct + 2) - root
    fifth = abs_semitone(degree_in_oct + 4) - root
    numeral = BASE_NUMERALS[degree_in_oct]

    if (third, fifth) == (4, 7):
        return "maj", numeral
    if (third, fifth) == (3, 7):
        return "min", numeral.lower()
    if (third, fifth) == (3, 6):
        return "dim", numeral.lower()
    return "aug", numeral  # not hit by any of the 7 natural modes; safety fallback

ROW4_DEGREES = [0, 3, 4, 5]
ROW8_DEGREES = [0, 1, 2, 3, 4, 5, 6, 7]  # 7 = root chord, one octave up


def note_name_to_pc(name):
    """'C', 'C#', 'Db', etc -> pitch class 0-11."""
    flats = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
    name = flats.get(name, name)
    return NOTE_NAMES.index(name)


def midi_to_name(midi_note):
    """MIDI note number -> Akai-style name, e.g. 60 -> 'C3'."""
    pc = midi_note % 12
    octave = midi_note // 12 - 2
    return f"{NOTE_NAMES[pc]}{octave}"


def name_to_midi(name):
    """'C3' -> 60 (Akai-style octave numbering, middle C = C3 = MIDI 60)."""
    if len(name) > 1 and name[1] == "#":
        pc_name, octave_str = name[:2], name[2:]
    else:
        pc_name, octave_str = name[:1], name[1:]
    pc = note_name_to_pc(pc_name)
    octave = int(octave_str)
    return (octave + 2) * 12 + pc


def nearest_root_midi(root_pc, around_midi=60):
    """Find the MIDI note matching root_pc closest to around_midi."""
    candidates = [n for n in range(128) if n % 12 == root_pc]
    return min(candidates, key=lambda n: abs(n - around_midi))


def scale_window(root_pc, mode, ref_midi, count=64):
    """
    Full set of scale-note MIDI numbers (0-127), then a contiguous window of
    `count` of them centered as closely as possible on ref_midi.
    """
    intervals = SCALE_INTERVALS[mode]
    scale_pcs = {(root_pc + iv) % 12 for iv in intervals}
    all_notes = sorted(n for n in range(128) if n % 12 in scale_pcs)

    if len(all_notes) <= count:
        return all_notes

    idx = min(range(len(all_notes)), key=lambda i: abs(all_notes[i] - ref_midi))
    lo = idx - count // 2
    lo = max(0, min(lo, len(all_notes) - count))
    return all_notes[lo:lo + count]


def scale_notes_from(root_pc, mode, start_midi, count=16):
    """
    Up to `count` ascending scale-note MIDI numbers starting at or above
    start_midi, clipped to the valid 0-127 range (returns fewer than
    `count` if the scale runs out of room near the top of that range).
    """
    intervals = SCALE_INTERVALS[mode]
    scale_pcs = {(root_pc + iv) % 12 for iv in intervals}
    all_notes = sorted(n for n in range(128) if n % 12 in scale_pcs)

    start_idx = next((i for i, n in enumerate(all_notes) if n >= start_midi), len(all_notes))
    return all_notes[start_idx:start_idx + count]


def degree_to_midi(ref_midi, root_pc, mode, degree_offset):
    """
    Absolute scale-step offset (can exceed 6, meaning further octaves) from
    the scale's degree-0 (root) occurrence nearest ref_midi -> MIDI note.
    """
    intervals = SCALE_INTERVALS[mode]
    octave_offset, degree_in_oct = divmod(degree_offset, len(intervals))
    return ref_midi + 12 * octave_offset + intervals[degree_in_oct]


def chord_notes(ref_midi, root_pc, mode, degree_offset):
    """
    Diatonic triad built on the given scale degree, plus the root doubled an
    octave up as a 4th layer. Returns (root, third, fifth, octave_root).
    """
    root = degree_to_midi(ref_midi, root_pc, mode, degree_offset)
    third = degree_to_midi(ref_midi, root_pc, mode, degree_offset + 2)
    fifth = degree_to_midi(ref_midi, root_pc, mode, degree_offset + 4)
    return root, third, fifth, root + 12


def chord_label(mode, degree_offset):
    """Roman-numeral + quality label for display/filenames, e.g. 'IV_maj'."""
    intervals = SCALE_INTERVALS[mode]
    scale_len = len(intervals)
    degree_in_oct = degree_offset % scale_len
    quality, roman = _triad_quality_and_numeral(intervals, degree_in_oct)
    octave_tag = "_8ve" if degree_offset >= scale_len else ""
    return f"{roman}{octave_tag}_{quality}"
