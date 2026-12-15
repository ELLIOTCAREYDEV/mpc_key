"""
Binary reader/writer for Akai MPC1000 '.PGM' v1.00 program files.

Layout (little-endian throughout), verified against the documented spec
(mybunnyhug.org/fileformats/pgm) and a decoded factory-default template:

  0x0000              Header (24 bytes): file size (u16), 2 pad, 16-byte
                       "MPC1000 PGM 1.00" type string, 4 pad.
  0x0018              64 pads x 164 bytes each (10496 bytes total):
                         - 4 sample slots x 24 bytes
                         - 68 bytes of pad-specific settings (left untouched;
                           template defaults are used as-is).
  0x2918              64 bytes: pad index -> MIDI note.
  0x2958              128 bytes: MIDI note -> pad index (64 = "no pad").
  0x29D8              44-byte program footer (program change, sliders).
  Total: 10756 bytes.

Each 24-byte sample slot: 16-byte name, 1 pad, level (u8), range_lower (u8),
range_upper (u8), tuning in cents (s16), play_mode (u8), 1 pad.
(The reference spec this was cross-checked against labels these two bytes
the other way around, but hardware testing confirmed the first of the pair
is the lower bound and the second is the upper bound.) An "empty" slot uses
the harmless default range_lower=0, range_upper=127 with an empty name and
level=0 -- it's the empty name/zero level that mark it unused, not the range.
"""

import struct
from importlib import resources

HEADER_SIZE = 24
PAD_SIZE = 164
SAMPLE_SIZE = 24
SAMPLES_PER_PAD = 4
PAD_COUNT = 64

PADS_OFFSET = HEADER_SIZE
MIDI_SECTION_OFFSET = PADS_OFFSET + PAD_COUNT * PAD_SIZE  # 10520
PAD_MIDI_NOTE_SIZE = 64
NOTE_PAD_SIZE = 128
FOOTER_OFFSET = MIDI_SECTION_OFFSET + PAD_MIDI_NOTE_SIZE + NOTE_PAD_SIZE  # 10712
FOOTER_SIZE = 44
TOTAL_SIZE = FOOTER_OFFSET + FOOTER_SIZE  # 10756

NO_PAD = 64

# Within each 164-byte pad block, the 96-byte sample section is followed by
# 68 bytes of pad-specific settings; "Output" sits at byte 49 of that
# section -- verified against the factory template (mixer_level=100,
# mixer_pan=50, output=0 at bytes 47/48/49). The 0/1/2 (Stereo/Pair 1-2/Pair
# 3-4) values are the ones the reference spec documents; 3-6 (individual
# mono channels 1-4) came directly from hardware confirmation, not the spec.
PAD_SPECIFIC_OFFSET = 96
OUTPUT_OFFSET_IN_PAD = PAD_SPECIFIC_OFFSET + 49

OUTPUT_STEREO = 0
OUTPUT_PAIR_1_2 = 1
OUTPUT_PAIR_3_4 = 2
OUTPUT_CHANNEL_1 = 3
OUTPUT_CHANNEL_2 = 4
OUTPUT_CHANNEL_3 = 5
OUTPUT_CHANNEL_4 = 6

# Volume envelope (Attack/Decay) and Filter 1 (Type/Freq/Resonance), within
# the same 68-byte pad-specific section as Output above. Offsets come from
# the mybunnyhug.org PGM spec, cross-checked against the factory template:
# its Output byte landed exactly where this codebase had already hardware-
# confirmed it (byte 49), which is good evidence the rest of this table's
# offsets are right too -- but unlike Output/velocity-range, the *scaling*
# of these values (e.g. whether a higher Filter Freq byte is brighter or
# darker, or the real attack/decay time curve) has NOT been hardware-
# verified by this codebase. Treat any effect as a starting point to dial
# in by ear on real hardware, not a guaranteed-correct mapping.
ATTACK_OFFSET_IN_PAD = PAD_SPECIFIC_OFFSET + 6
DECAY_OFFSET_IN_PAD = PAD_SPECIFIC_OFFSET + 7
FILTER1_TYPE_OFFSET_IN_PAD = PAD_SPECIFIC_OFFSET + 17
FILTER1_FREQ_OFFSET_IN_PAD = PAD_SPECIFIC_OFFSET + 18
FILTER1_RES_OFFSET_IN_PAD = PAD_SPECIFIC_OFFSET + 19

FILTER_OFF = 0
FILTER_LOWPASS = 1
FILTER_BANDPASS = 2
FILTER_HIGHPASS = 3

VALID_NAME_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"
    "!#$%&'()-@_{} "
)


def sanitize_sample_name(label):
    """Clamp a label to the PGM's 16-char name field and allowed charset."""
    cleaned = "".join(c if c in VALID_NAME_CHARS else "_" for c in label)
    return cleaned[:16]


def load_template():
    data = resources.files("mpckey.resources").joinpath("default_template.pgm").read_bytes()
    assert len(data) == TOTAL_SIZE, f"unexpected template size {len(data)}"
    return bytearray(data)


def _pad_sample_offset(pad_idx, slot_idx):
    return PADS_OFFSET + pad_idx * PAD_SIZE + slot_idx * SAMPLE_SIZE


def set_sample_slot(buf, pad_idx, slot_idx, name, level, range_lower, range_upper,
                     tuning=0, play_mode=0):
    offset = _pad_sample_offset(pad_idx, slot_idx)
    name_bytes = sanitize_sample_name(name).encode("ascii").ljust(16, b"\x00")
    buf[offset:offset + 16] = name_bytes
    buf[offset + 17] = level
    buf[offset + 18] = range_lower
    buf[offset + 19] = range_upper
    struct.pack_into("<h", buf, offset + 20, tuning)
    buf[offset + 22] = play_mode


def clear_sample_slot(buf, pad_idx, slot_idx):
    set_sample_slot(buf, pad_idx, slot_idx, "", level=0, range_lower=0, range_upper=127)


def clear_all_pads(buf):
    for pad_idx in range(PAD_COUNT):
        for slot_idx in range(SAMPLES_PER_PAD):
            clear_sample_slot(buf, pad_idx, slot_idx)


def set_pad_midi_note(buf, pad_idx, midi_note):
    buf[MIDI_SECTION_OFFSET + pad_idx] = max(0, min(127, midi_note))


def reset_all_pad_notes(buf):
    """
    Sets every pad's midi_note to its own pad index (0-63) -- a safe,
    inherently-unique baseline. clear_all_pads() only resets sample slots,
    never this field, so any pad a build function doesn't explicitly
    assign a note to keeps the factory template's leftover value (e.g.
    pad 36 defaults to note 60) -- which can silently steal the MIDI
    reverse-lookup table's single slot for that note away from a pad that
    actually has a sample, even though that stale pad has none. Call this
    before any mode-specific per-pad note assignment.
    """
    for pad_idx in range(PAD_COUNT):
        set_pad_midi_note(buf, pad_idx, pad_idx)


def set_pad_output(buf, pad_idx, output):
    offset = PADS_OFFSET + pad_idx * PAD_SIZE + OUTPUT_OFFSET_IN_PAD
    buf[offset] = output


def set_pad_envelope(buf, pad_idx, attack, decay):
    """Pad volume envelope (Attack/Decay, 0-127 each) -- see the caveat
    above ATTACK_OFFSET_IN_PAD about unverified value scaling."""
    base = PADS_OFFSET + pad_idx * PAD_SIZE
    buf[base + ATTACK_OFFSET_IN_PAD] = max(0, min(127, attack))
    buf[base + DECAY_OFFSET_IN_PAD] = max(0, min(127, decay))


def set_pad_filter(buf, pad_idx, filter_type, freq, res):
    """Pad Filter 1 (Type/Freq/Resonance, freq and res 0-127) -- see the
    caveat above ATTACK_OFFSET_IN_PAD about unverified value scaling."""
    base = PADS_OFFSET + pad_idx * PAD_SIZE
    buf[base + FILTER1_TYPE_OFFSET_IN_PAD] = filter_type
    buf[base + FILTER1_FREQ_OFFSET_IN_PAD] = max(0, min(127, freq))
    buf[base + FILTER1_RES_OFFSET_IN_PAD] = max(0, min(127, res))


def rebuild_note_pad_table(buf):
    """Recompute the MIDI-note -> pad reverse-lookup table from pad notes."""
    reverse = [NO_PAD] * 128
    for pad_idx in range(PAD_COUNT):
        note = buf[MIDI_SECTION_OFFSET + pad_idx]
        reverse[note] = pad_idx
    offset = MIDI_SECTION_OFFSET + PAD_MIDI_NOTE_SIZE
    struct.pack_into(f"<{NOTE_PAD_SIZE}B", buf, offset, *reverse)


def write_program(buf, out_path):
    assert len(buf) == TOTAL_SIZE
    with open(out_path, "wb") as f:
        f.write(bytes(buf))
