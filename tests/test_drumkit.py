from mpckey import drumkit


def test_classify_sample_basic_keywords():
    assert drumkit.classify_sample("Kick_01.wav") == "kick"
    assert drumkit.classify_sample("SNARE_hard.wav") == "snare"
    assert drumkit.classify_sample("closed_hihat.wav") == "hihat"
    assert drumkit.classify_sample("open hat bright.wav") == "hihat"
    assert drumkit.classify_sample("crash1.wav") == "cymbal"
    assert drumkit.classify_sample("shaker_loop.wav") == "percussion"
    assert drumkit.classify_sample("weirdname123.wav") == drumkit.OTHER_FAMILY


def test_classify_sample_open_and_closed_hihat_are_the_same_family():
    """The user's own stated expectation: 8 closed-hat + 8 open-hat
    samples should be ONE 16-sample group, not two separate 8-sample
    groups, since they're the same instrument."""
    assert drumkit.classify_sample("chh_1.wav") == drumkit.classify_sample("ohh_1.wav")


def test_group_by_family_preserves_order_within_family():
    paths = ["kick_a.wav", "snare_a.wav", "kick_b.wav"]
    groups = drumkit.group_by_family(paths)
    assert groups["kick"] == ["kick_a.wav", "kick_b.wav"]
    assert groups["snare"] == ["snare_a.wav"]


def test_assign_to_banks_same_family_stays_in_one_bank():
    snares = [f"snare_{i}.wav" for i in range(8)]
    hats = [f"chh_{i}.wav" for i in range(4)] + [f"ohh_{i}.wav" for i in range(4)]
    pad_assignments, dropped, bank_labels = drumkit.assign_to_banks(snares + hats)

    assert not dropped
    snare_banks = {pad // 16 for pad, path in pad_assignments.items() if path in snares}
    hat_banks = {pad // 16 for pad, path in pad_assignments.items() if path in hats}
    assert len(snare_banks) == 1
    assert len(hat_banks) == 1
    assert snare_banks != hat_banks
    assert set(bank_labels.values()) == {"snare", "hihat"}


def test_assign_to_banks_caps_oversized_family_and_reports_dropped():
    snares = [f"snare_{i}.wav" for i in range(20)]
    pad_assignments, dropped, _labels = drumkit.assign_to_banks(snares)

    assigned_snares = [p for p in pad_assignments.values() if p in snares]
    assert len(assigned_snares) == 16
    assert len(dropped) == 4
    assert set(dropped) | set(assigned_snares) == set(snares)


def test_assign_to_banks_merges_leftover_families_when_more_than_4():
    families = {
        "kick": [f"kick_{i}.wav" for i in range(14)],
        "snare": [f"snare_{i}.wav" for i in range(14)],
        "hihat": [f"hh_{i}.wav" for i in range(14)],
        "tom": [f"tom_{i}.wav" for i in range(14)],
        "cymbal": [f"crash_{i}.wav" for i in range(2)],
        "percussion": [f"shaker_{i}.wav" for i in range(2)],
    }
    all_paths = [p for group in families.values() for p in group]
    pad_assignments, dropped, bank_labels = drumkit.assign_to_banks(all_paths)

    assert not dropped  # the two small leftover families (4 samples) fit somewhere
    assert len(pad_assignments) == len(all_paths)
    # The two small families must have merged into an existing bank rather
    # than claiming (or needing) a 5th/6th bank.
    assert len(bank_labels) <= 4
    assert any("+" in label for label in bank_labels.values())


def test_assign_to_banks_empty_input():
    pad_assignments, dropped, bank_labels = drumkit.assign_to_banks([])
    assert pad_assignments == {}
    assert dropped == []
    assert bank_labels == {}


def test_assign_to_banks_pads_within_a_bank_start_at_offset_zero():
    kicks = [f"kick_{i}.wav" for i in range(3)]
    pad_assignments, _dropped, _labels = drumkit.assign_to_banks(kicks)
    assigned_pads = sorted(pad_assignments)
    assert assigned_pads == [0, 1, 2]
