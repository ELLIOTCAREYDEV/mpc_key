"""
Classifies drum samples by instrument family (kick/snare/hihat/etc.) from
their filename, and packs them across up to 4 banks of 16 pads -- grouping
same-family samples together (a kit's snares end up in one bank, its hats
in another) rather than scattering them across the grid. Pure logic, no
GUI/audio I/O, so the grouping can be tested without touching real files.
"""

from pathlib import Path

# Checked in order, first match wins. "hihat" deliberately matches both
# open and closed hat spellings (ohh/chh/"open hat"/"closed hat") so the
# two articulations of the same instrument land in one family together,
# not two separate ones -- e.g. 8 closed-hat + 8 open-hat samples are one
# 16-sample "hihat" group, not two 8-sample groups.
FAMILY_KEYWORDS = [
    ("kick", ["kick", "bassdrum", "bass_drum", "bass-drum", " bd", "_bd", "-bd"]),
    ("snare", ["snare", "rim", "clap", "clp", " sd", "_sd", "-sd"]),
    ("hihat", ["hihat", "hi-hat", "hi_hat", "hat", "hh", "chh", "ohh"]),
    ("tom", ["tom"]),
    ("cymbal", ["crash", "ride", "cymbal", "cym"]),
    ("percussion", ["perc", "shaker", "tamb", "conga", "bongo", "cowbell", "clave", "block"]),
]
OTHER_FAMILY = "other"
PADS_PER_BANK = 16
BANK_COUNT = 4


def classify_sample(path):
    """
    Best-effort instrument family from a sample's filename -- case-
    insensitive substring match against FAMILY_KEYWORDS, first match
    wins. Falls back to OTHER_FAMILY if nothing matches (misclassified
    or unmatched samples still get grouped together rather than
    scattered individually).
    """
    stem = f" {Path(path).stem.lower()} "  # padded so " bd"/" sd" can match at the edges too
    for family, keywords in FAMILY_KEYWORDS:
        if any(kw in stem for kw in keywords):
            return family
    return OTHER_FAMILY


def group_by_family(sample_paths):
    """{family: [sample_paths]}, samples kept in their original order
    within each family; families in first-encountered order."""
    groups = {}
    for path in sample_paths:
        groups.setdefault(classify_sample(path), []).append(path)
    return groups


def assign_to_banks(sample_paths, pads_per_bank=PADS_PER_BANK, bank_count=BANK_COUNT):
    """
    Groups `sample_paths` by instrument family and packs each family into
    its own bank wherever it fits, largest family first so the biggest
    groups claim a dedicated bank. If there are more distinct families
    than banks, the leftover families are merged together -- smallest
    first, into whichever bank has the most room -- rather than any of
    them being dropped outright. A family bigger than one bank's pad
    count is capped, with the excess reported as dropped.

    Returns (pad_assignments, dropped, bank_labels):
      - pad_assignments: {pad_idx: sample_path}, pad_idx 0-63
      - dropped: [sample_path, ...] that didn't fit anywhere
      - bank_labels: {bank_idx: "family" or "family + family2 + ..."},
        only for banks that received at least one sample
    """
    groups = group_by_family(sample_paths)
    families = sorted(groups.items(), key=lambda kv: -len(kv[1]))

    bank_remaining = [pads_per_bank] * bank_count
    bank_contents = [[] for _ in range(bank_count)]  # [(family, path), ...] per bank
    dropped = []

    # Pass 1: each family claims its own (still-empty) bank, if one with
    # room exists -- largest families go first, so they get first pick.
    unplaced = []
    for family, paths in families:
        placed = False
        for bank_idx in range(bank_count):
            if not bank_contents[bank_idx] and bank_remaining[bank_idx] > 0:
                take = paths[:bank_remaining[bank_idx]]
                dropped.extend(paths[len(take):])
                bank_contents[bank_idx].extend((family, p) for p in take)
                bank_remaining[bank_idx] -= len(take)
                placed = True
                break
        if not placed:
            unplaced.append((family, paths))

    # Pass 2: more distinct families than banks -- merge the leftovers
    # (smallest first) into whichever bank currently has the most room.
    unplaced.sort(key=lambda kv: len(kv[1]))
    for family, paths in unplaced:
        bank_idx = max(range(bank_count), key=lambda b: bank_remaining[b])
        take = paths[:bank_remaining[bank_idx]]
        dropped.extend(paths[len(take):])
        bank_contents[bank_idx].extend((family, p) for p in take)
        bank_remaining[bank_idx] -= len(take)

    pad_assignments = {}
    bank_labels = {}
    for bank_idx, entries in enumerate(bank_contents):
        if not entries:
            continue
        seen = []
        for family, _path in entries:
            if family not in seen:
                seen.append(family)
        bank_labels[bank_idx] = " + ".join(seen)
        for offset, (_family, path) in enumerate(entries):
            pad_assignments[bank_idx * pads_per_bank + offset] = path

    return pad_assignments, dropped, bank_labels
