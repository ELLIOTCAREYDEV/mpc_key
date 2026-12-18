"""Key Mapper tab: set a key, drag in a stab, export an MPC1000-ready program."""

import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from . import audio, build, pgm, theory
from .dnd import DND_FILES, HAVE_DND
from .playback import Player
from .scrollable import ScrollableFrame

MIDI_CHORD_MAP_SIZES = {"midi_chord4": 4, "midi_chord8": 8, "midi_chord16": 16}

OUTPUT_CHOICES = [
    ("stereo", "Stereo", pgm.OUTPUT_STEREO),
    ("pair_1_2", "Pair 1-2", pgm.OUTPUT_PAIR_1_2),
    ("pair_3_4", "Pair 3-4", pgm.OUTPUT_PAIR_3_4),
    # Individual mono outputs -- only meaningful when the sample is mono
    # (naturally, or via "Convert to mono"); a stereo sample routed to a
    # single channel will just play whatever that file's own channel is.
    ("channel_1", "Channel 1", pgm.OUTPUT_CHANNEL_1),
    ("channel_2", "Channel 2", pgm.OUTPUT_CHANNEL_2),
    ("channel_3", "Channel 3", pgm.OUTPUT_CHANNEL_3),
    ("channel_4", "Channel 4", pgm.OUTPUT_CHANNEL_4),
]
OUTPUT_VALUE_BY_KEY = {key: value for key, _label, value in OUTPUT_CHOICES}
OUTPUT_LABEL_BY_KEY = {key: label for key, label, _value in OUTPUT_CHOICES}

DEFAULT_OUTPUT_DIR = Path.home() / "Desktop" / "MPC1000 Programs"


def build_output_picker(parent, variable):
    """
    An "Output:" label + dropdown over OUTPUT_CHOICES, shared by both tabs
    since there are too many choices (7, once individual mono channels are
    included) to lay out as a row of radio buttons.

    `variable` holds the canonical key (e.g. "channel_1"); a separate
    display StringVar backs the button itself so it always shows the
    pretty label ("Channel 1") rather than the raw key.
    """
    display_var = tk.StringVar(value=OUTPUT_LABEL_BY_KEY[variable.get()])

    def select(key):
        variable.set(key)
        display_var.set(OUTPUT_LABEL_BY_KEY[key])

    output_frame = ttk.Frame(parent)
    ttk.Label(output_frame, text="Output:").pack(side="left")
    menu_button = ttk.OptionMenu(output_frame, display_var, display_var.get())
    menu = menu_button["menu"]
    menu.delete(0, "end")
    for key, label, _value in OUTPUT_CHOICES:
        menu.add_command(label=label, command=lambda k=key: select(k))
    menu_button.pack(side="left", padx=(8, 0))
    return output_frame


class KeyMapperTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)

        self.sample_path = tk.StringVar()
        self.bank_sample_paths = [tk.StringVar(value="") for _ in range(4)]
        self.bank_sample_display = [tk.StringVar(value="(none)") for _ in range(4)]
        self.pad_notes = {}  # pad_idx (0-63) -> midi_note, only for assigned pads
        self.custom_pad_buttons = {}  # pad_idx -> its button in Custom mode's pad grid
        self.octave_buttons = {}  # octave -> its picker button
        self.note_buttons = {}  # pitch class -> its picker button
        self.active_custom_pad = None  # pad_idx currently selected for editing, or None
        self.picker_octave = 3  # current picker selection -- combines with picker_note_pc
        self.picker_note_pc = None  # pitch class 0-11; set once the note row is first built
        self.copy_from_bank = tk.StringVar(value="A")
        self.copy_to_bank = tk.StringVar(value="B")
        self.autofill_bank = tk.StringVar(value="A")
        self.autofill_start_octave = tk.DoubleVar(value=2.0)
        self.preview_pad_buttons = {}  # pad_idx -> its read-only preview-grid button
        self.preview_player = Player()
        self.key_root = tk.StringVar(value="C")
        self.key_mode = tk.StringVar(value="major")
        self.export_mode = tk.StringVar(value="scale")
        self.auto_root = tk.BooleanVar(value=True)
        self.force_mono = tk.BooleanVar(value=False)
        self.play_mode = tk.StringVar(value="one_shot")
        self.output_routing = tk.StringVar(value="stereo")
        self.level = tk.IntVar(value=build.DEFAULT_LEVEL)
        self.manual_root_note = tk.StringVar(value="C3")
        self.program_name = tk.StringVar(value="CMAJ_SC")
        self.output_dir = tk.StringVar(value=str(DEFAULT_OUTPUT_DIR))
        self.status_text = tk.StringVar(value="Pick a key, drop in a sample, then Build.")

        self._auto_name_dirty = False
        self._build_ui()
        self.manual_root_note.trace_add("write", lambda *_args: self._refresh_preview_grid())

    # -- UI construction -----------------------------------------------

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        frame = ttk.Frame(self.scroll.content)
        frame.pack(fill="both", expand=True, **pad)
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        row = 0

        ttk.Label(frame, text="Key", font=("", 11, "bold")).grid(row=row, column=0, sticky="w")
        row += 1
        key_frame = ttk.Frame(frame)
        key_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.OptionMenu(key_frame, self.key_root, self.key_root.get(), *theory.NOTE_NAMES,
                       command=self._on_key_changed).pack(side="left")
        mode_menu = ttk.OptionMenu(key_frame, self.key_mode, self.key_mode.get())
        menu = mode_menu["menu"]
        menu.delete(0, "end")
        for mode_key in theory.MODE_ORDER:
            menu.add_command(label=mode_key.capitalize(),
                              command=lambda m=mode_key: self._select_mode(m))
        mode_menu.pack(side="left", padx=(10, 0))
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Export mode", font=("", 11, "bold")).grid(row=row, column=0, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="Full scale across all 64 pads (all octaves of the key)",
                         variable=self.export_mode, value="scale",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="Chord row — 4 pads (I – IV – V – vi)",
                         variable=self.export_mode, value="chord4",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="Chord row — 8 pads (all 7 diatonic chords + octave)",
                         variable=self.export_mode, value="chord8",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="Custom — different sample per bank, pick notes per pad",
                         variable=self.export_mode, value="custom",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="MIDI Note Map — no sample, triggers an external synth over MIDI",
                         variable=self.export_mode, value="midi_map",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="MIDI Chord Map — 4 pads/chord (I – IV – V – vi), press a row "
                                     "together",
                         variable=self.export_mode, value="midi_chord4",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="MIDI Chord Map — 4 pads/chord, all 7 diatonic chords + octave",
                         variable=self.export_mode, value="midi_chord8",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Radiobutton(frame, text="MIDI Chord Map — 16 triads and seventh chords, all 64 pads",
                         variable=self.export_mode, value="midi_chord16",
                         command=self._on_key_changed).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        self.root_note_section = ttk.Frame(frame)
        self.root_note_section.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(self.root_note_section, text="Sample's root note", font=("", 11, "bold")).pack(
            anchor="w")
        root_frame = ttk.Frame(self.root_note_section)
        root_frame.pack(anchor="w")
        ttk.Checkbutton(root_frame, text="Auto (matches the key, near middle C)",
                         variable=self.auto_root, command=self._toggle_manual_root).pack(side="left")
        self.manual_root_entry = ttk.Entry(root_frame, textvariable=self.manual_root_note, width=6,
                                            state="disabled")
        self.manual_root_entry.pack(side="left", padx=(10, 0))
        ttk.Label(root_frame, text="e.g. C3, D#4").pack(side="left", padx=(4, 0))
        row += 1

        self.mono_section = ttk.Frame(frame)
        self.mono_section.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(self.mono_section, text="Convert to mono (downmix stereo samples)",
                         variable=self.force_mono).pack(anchor="w")
        row += 1

        self.play_mode_section = ttk.Frame(frame)
        self.play_mode_section.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(self.play_mode_section, text="Play mode:").pack(side="left")
        ttk.Radiobutton(self.play_mode_section, text="One Shot", variable=self.play_mode,
                         value="one_shot").pack(side="left", padx=(8, 0))
        ttk.Radiobutton(self.play_mode_section, text="Note On", variable=self.play_mode,
                         value="note_on").pack(side="left", padx=(8, 0))
        row += 1

        self.output_picker_section = build_output_picker(frame, self.output_routing)
        self.output_picker_section.grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        self.level_section = ttk.Frame(frame)
        self.level_section.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(self.level_section, text="Level:").pack(side="left")
        ttk.Scale(self.level_section, from_=0, to=127, orient="horizontal", length=160,
                  variable=self.level, command=self._on_level_slider_changed).pack(
            side="left", padx=(8, 4))
        self.level_value_label = ttk.Label(self.level_section, text=str(self.level.get()), width=3)
        self.level_value_label.pack(side="left")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        self.single_sample_section = ttk.Frame(frame)
        self.single_sample_section.grid(row=row, column=0, columnspan=2, sticky="ew")
        self.single_sample_section.columnconfigure(0, weight=1)
        ttk.Label(self.single_sample_section, text="Sample", font=("", 11, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w")
        self.drop_zone = tk.Label(self.single_sample_section,
                                   text="Drag an audio file here, or click to browse",
                                   relief="groove", width=50, height=3, bg="#f0f0f0", fg="#444")
        self.drop_zone.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.drop_zone.bind("<Button-1>", lambda e: self._browse_sample())
        if HAVE_DND:
            self.drop_zone.drop_target_register(DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self._on_drop)
        ttk.Label(self.single_sample_section, textvariable=self.sample_path).grid(
            row=2, column=0, columnspan=2, sticky="w")

        self.custom_section = ttk.Frame(frame)
        self.custom_section.grid(row=row, column=0, columnspan=2, sticky="ew")
        self._build_custom_section(self.custom_section)
        row += 1

        self.preview_section = ttk.Frame(frame)
        self.preview_section.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self._build_preview_section(self.preview_section)
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Program name").grid(row=row, column=0, sticky="w")
        row += 1
        self.program_entry = ttk.Entry(frame, textvariable=self.program_name, width=40)
        self.program_entry.grid(row=row, column=0, columnspan=2, sticky="ew")
        self.program_entry.bind("<KeyRelease>", lambda e: setattr(self, "_auto_name_dirty", True))
        row += 1

        ttk.Label(frame, text="Output folder").grid(row=row, column=0, sticky="w")
        row += 1
        out_frame = ttk.Frame(frame)
        out_frame.grid(row=row, column=0, columnspan=2, sticky="ew")
        out_frame.columnconfigure(0, weight=1)
        ttk.Entry(out_frame, textvariable=self.output_dir).grid(row=0, column=0, sticky="ew")
        ttk.Button(out_frame, text="Browse…", command=self._browse_output).grid(row=0, column=1, padx=(6, 0))
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        self.build_button = ttk.Button(frame, text="Build", command=self._on_build)
        self.build_button.grid(row=row, column=0, sticky="w")
        self.open_folder_button = ttk.Button(frame, text="Open Folder…",
                                              command=self._open_output_folder, state="disabled")
        self.open_folder_button.grid(row=row, column=1, sticky="w")
        row += 1

        self.progress = ttk.Progressbar(frame, length=400, mode="determinate")
        self.progress.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        row += 1

        ttk.Label(frame, textvariable=self.status_text, wraplength=400).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(4, 0))

        self._on_key_changed()

    def _build_custom_section(self, parent):
        for col in range(4):
            parent.columnconfigure(col, weight=1)

        bank_letters = [chr(65 + i) for i in range(4)]

        # A plain (non-ttk) button is used everywhere in this section --
        # for the pad grid and both picker rows -- because its assignment
        # state is shown via background color/relief, which ttk's themed
        # buttons don't reliably expose cross-platform. Grabbed once here
        # so "unhighlight" can restore the exact platform default rather
        # than guessing a named color that might not exist on this theme.
        probe = tk.Button(parent)
        self._button_default_bg = probe.cget("background")
        probe.destroy()

        autofill_frame = ttk.Frame(parent)
        autofill_frame.grid(row=0, column=0, columnspan=4, pady=(0, 4))
        ttk.Label(autofill_frame, text="Auto-fill Bank").pack(side="left")
        ttk.OptionMenu(autofill_frame, self.autofill_bank, self.autofill_bank.get(),
                       *bank_letters).pack(side="left", padx=(4, 8))
        ttk.Label(autofill_frame, text="starting at octave").pack(side="left")
        self.autofill_octave_label = ttk.Label(autofill_frame, text="2", width=3)
        ttk.Scale(autofill_frame, from_=-2, to=6, orient="horizontal", length=140,
                  variable=self.autofill_start_octave,
                  command=self._on_autofill_slider_changed).pack(side="left", padx=(4, 4))
        self.autofill_octave_label.pack(side="left", padx=(0, 8))
        ttk.Button(autofill_frame, text="Fill", command=self._on_autofill_bank).pack(side="left")

        copy_frame = ttk.Frame(parent)
        copy_frame.grid(row=1, column=0, columnspan=4, pady=(0, 8))
        ttk.Label(copy_frame, text="Copy notes from Bank").pack(side="left")
        ttk.OptionMenu(copy_frame, self.copy_from_bank, self.copy_from_bank.get(),
                       *bank_letters).pack(side="left", padx=(4, 4))
        ttk.Label(copy_frame, text="to Bank").pack(side="left")
        ttk.OptionMenu(copy_frame, self.copy_to_bank, self.copy_to_bank.get(),
                       *bank_letters).pack(side="left", padx=(4, 4))
        ttk.Button(copy_frame, text="Copy", command=self._on_copy_bank_notes).pack(side="left", padx=(6, 0))

        # The note-assignment picker: click a pad below to select it, then
        # click an octave and a note here -- either one immediately (re)
        # assigns and previews the selected pad, so both can be clicked in
        # any order while auditioning different notes for it.
        picker_frame = ttk.Frame(parent)
        picker_frame.grid(row=2, column=0, columnspan=4, pady=(0, 8))
        self.picker_status = tk.StringVar(value="Click a pad below, then an octave + note to assign it.")
        ttk.Label(picker_frame, textvariable=self.picker_status).grid(
            row=0, column=0, columnspan=2, sticky="w")

        ttk.Label(picker_frame, text="Octave:").grid(row=1, column=0, sticky="e", padx=(0, 4))
        octave_row = ttk.Frame(picker_frame)
        octave_row.grid(row=1, column=1, sticky="w")
        for octave in range(-2, 9):
            btn = tk.Button(octave_row, text=str(octave), width=3,
                             command=lambda o=octave: self._on_octave_picked(o))
            btn.pack(side="left", padx=1)
            self.octave_buttons[octave] = btn

        ttk.Label(picker_frame, text="Note:").grid(row=2, column=0, sticky="e", padx=(0, 4))
        self.note_row = ttk.Frame(picker_frame)
        self.note_row.grid(row=2, column=1, sticky="w")

        ttk.Button(picker_frame, text="Clear Pad", command=self._on_clear_active_pad).grid(
            row=3, column=1, sticky="w", pady=(4, 0))

        for bank_idx in range(4):
            bank_frame = ttk.Frame(parent)
            bank_frame.grid(row=4, column=bank_idx, padx=4, sticky="n")

            ttk.Label(bank_frame, text=f"Bank {chr(65 + bank_idx)}", font=("", 10, "bold")).pack()
            drop = tk.Label(bank_frame, text="Drop sample\nor click", relief="groove", width=14,
                             height=2, bg="#f0f0f0", fg="#444")
            drop.pack(pady=(2, 2))
            drop.bind("<Button-1>", lambda e, b=bank_idx: self._browse_bank_sample(b))
            if HAVE_DND:
                drop.drop_target_register(DND_FILES)
                drop.dnd_bind("<<Drop>>", lambda e, b=bank_idx: self._on_bank_drop(b, e))
            ttk.Label(bank_frame, textvariable=self.bank_sample_display[bank_idx],
                      wraplength=100, font=("", 7)).pack()

            grid_frame = ttk.Frame(bank_frame)
            grid_frame.pack(pady=(4, 0))
            for r in range(4):
                for c in range(4):
                    pad_idx = bank_idx * 16 + r * 4 + c
                    btn = tk.Button(grid_frame, text="–", width=5,
                                     command=lambda p=pad_idx: self._on_pad_button_clicked(p))
                    btn.grid(row=r, column=c, padx=1, pady=1)
                    self.custom_pad_buttons[pad_idx] = btn

        self._refresh_note_picker_buttons()
        self._refresh_octave_highlight()

    def _build_preview_section(self, parent):
        """
        A read-only 4-bank x 4x4 grid (Scale/Chord/MIDI Note Map modes only
        -- Custom mode has its own editable grid already) showing what's on
        each pad and, where there's a sample to preview, playing it on
        click without needing a full Build first.
        """
        for col in range(4):
            parent.columnconfigure(col, weight=1)

        ttk.Label(parent, text="Pad preview — click a pad to hear it",
                  font=("", 11, "bold")).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Button(parent, text="Stop", command=self.preview_player.stop).grid(
            row=0, column=3, sticky="e")

        for bank_idx in range(4):
            bank_frame = ttk.Frame(parent)
            bank_frame.grid(row=1, column=bank_idx, padx=4, pady=(4, 0), sticky="n")
            ttk.Label(bank_frame, text=f"Bank {chr(65 + bank_idx)}", font=("", 9)).pack()

            grid_frame = ttk.Frame(bank_frame)
            grid_frame.pack()
            for r in range(4):
                for c in range(4):
                    pad_idx = bank_idx * 16 + r * 4 + c
                    btn = ttk.Button(grid_frame, text="–", width=5,
                                      command=lambda p=pad_idx: self._preview_pad(p))
                    btn.grid(row=r, column=c, padx=1, pady=1)
                    self.preview_pad_buttons[pad_idx] = btn

    def _refresh_preview_grid(self):
        """Recomputes what belongs on each pad for the current key/mode/export
        mode and updates the read-only preview grid's labels + enabled state."""
        export_mode = self.export_mode.get()
        has_sample = bool(self.sample_path.get().strip())
        root_pc = theory.note_name_to_pc(self.key_root.get())
        mode = self.key_mode.get()
        try:
            ref_midi = self._resolve_root_midi()
        except (ValueError, IndexError):
            ref_midi = None
        if ref_midi is None:
            ref_midi = theory.nearest_root_midi(root_pc)

        labels = {}
        if export_mode in ("scale", "midi_map"):
            notes = theory.scale_window(root_pc, mode, ref_midi, count=pgm.PAD_COUNT)
            for pad_idx, note in enumerate(notes):
                labels[pad_idx] = theory.midi_to_name(note)
        elif export_mode in ("chord4", "chord8"):
            degrees = theory.ROW4_DEGREES if export_mode == "chord4" else theory.ROW8_DEGREES
            for pad_idx, degree in enumerate(degrees):
                root_n = theory.chord_notes(ref_midi, root_pc, mode, degree)[0]
                labels[pad_idx] = theory.midi_to_name(root_n)
        elif export_mode in MIDI_CHORD_MAP_SIZES:
            # Unlike chord4/8 (one pad, 4 layered samples), each pad here
            # really does carry just its own single note -- label each of
            # a chord's 4 pads individually rather than repeating the root.
            chords = theory.midi_chord_map_notes(ref_midi, root_pc, mode,
                                                 MIDI_CHORD_MAP_SIZES[export_mode])
            for chord_idx, chord_notes in enumerate(chords):
                for slot_idx, note in enumerate(chord_notes):
                    if 0 <= note <= 127:
                        labels[chord_idx * 4 + slot_idx] = theory.midi_to_name(note)

        can_play = has_sample and export_mode != "midi_map" and export_mode not in MIDI_CHORD_MAP_SIZES
        for pad_idx, btn in self.preview_pad_buttons.items():
            btn.config(text=labels.get(pad_idx, "–"),
                       state="normal" if (pad_idx in labels and can_play) else "disabled")

    def _preview_pad(self, pad_idx):
        """Computes (without building) and plays what this pad would
        actually sound like -- a single pitched hit for Scale mode, or all
        4 chord layers mixed together for Chord mode."""
        sample = self.sample_path.get().strip()
        if not sample or not Path(sample).exists():
            return
        try:
            base_audio, sr = audio.format_for_mpc(sample, force_mono=self.force_mono.get())
        except Exception as exc:
            messagebox.showerror("Couldn't preview", str(exc))
            return

        root_pc = theory.note_name_to_pc(self.key_root.get())
        mode = self.key_mode.get()
        try:
            ref_midi = self._resolve_root_midi() or theory.nearest_root_midi(root_pc)
        except Exception:
            ref_midi = theory.nearest_root_midi(root_pc)

        export_mode = self.export_mode.get()
        if export_mode == "scale":
            notes = theory.scale_window(root_pc, mode, ref_midi, count=pgm.PAD_COUNT)
            if pad_idx >= len(notes):
                return
            preview = audio.render_pitched(base_audio, notes[pad_idx] - ref_midi)
        elif export_mode in ("chord4", "chord8"):
            degrees = theory.ROW4_DEGREES if export_mode == "chord4" else theory.ROW8_DEGREES
            if pad_idx >= len(degrees):
                return
            chord_notes = theory.chord_notes(ref_midi, root_pc, mode, degrees[pad_idx])
            layers = [audio.render_pitched(base_audio, n - ref_midi) for n in chord_notes]
            preview = audio.mix_layers(layers)
        else:
            return  # MIDI Note Map has no sample to preview

        self.preview_player.play(preview * (self.level.get() / 100), sr)

    def _update_mode_visibility(self):
        export_mode = self.export_mode.get()
        is_custom = export_mode == "custom"
        is_midi_map = export_mode == "midi_map" or export_mode in MIDI_CHORD_MAP_SIZES
        needs_sample = not (is_custom or is_midi_map)

        if is_custom:
            self.custom_section.grid()
            self.preview_section.grid_remove()
        else:
            self.custom_section.grid_remove()
            self.preview_section.grid()

        if needs_sample:
            self.single_sample_section.grid()
        else:
            self.single_sample_section.grid_remove()

        # Meaningful for scale/chord (pitch reference) and midi_map (which
        # note the 64-pad window centers on) -- not custom mode, where each
        # bank makes its own fixed root-pitch assumption instead.
        if is_custom:
            self.root_note_section.grid_remove()
        else:
            self.root_note_section.grid()

        # Mono/play-mode/output/level only matter when real local audio is involved.
        if is_midi_map:
            self.mono_section.grid_remove()
            self.play_mode_section.grid_remove()
            self.output_picker_section.grid_remove()
            self.level_section.grid_remove()
        else:
            self.mono_section.grid()
            self.play_mode_section.grid()
            self.output_picker_section.grid()
            self.level_section.grid()

    # -- Event handlers --------------------------------------------------

    def _toggle_manual_root(self):
        self.manual_root_entry.config(state="disabled" if self.auto_root.get() else "normal")
        self._refresh_preview_grid()

    def _select_mode(self, mode_key):
        self.key_mode.set(mode_key)
        self._on_key_changed()

    def _sample_tag(self, max_len=8):
        export_mode = self.export_mode.get()
        if export_mode == "midi_map" or export_mode in MIDI_CHORD_MAP_SIZES:
            return ""  # no sample at all in these modes
        if export_mode == "custom":
            path = next((p.get() for p in self.bank_sample_paths if p.get()), "")
        else:
            path = self.sample_path.get()
        stem = Path(path).stem if path else ""
        cleaned = "".join(c for c in stem.upper() if c.isalnum())
        return cleaned[:max_len]

    def _on_key_changed(self, *_args):
        self._update_mode_visibility()
        self._refresh_note_picker_buttons()
        self._refresh_preview_grid()
        if self._auto_name_dirty:
            return
        sample_tag = self._sample_tag()
        key_tag = self.key_root.get().replace("#", "S")
        mode_tag = theory.MODE_ABBREV[self.key_mode.get()]
        # Condensed to fit the MPC1000's own short on-screen name display,
        # e.g. "RHODESS_FSMI_C8" rather than something that only shows its
        # tail ("...CH4") once the hardware truncates a longer name.
        export_tag = {"scale": "SC", "chord4": "C4", "chord8": "C8", "custom": "CU",
                      "midi_map": "MM", "midi_chord4": "M4", "midi_chord8": "M8",
                      "midi_chord16": "M16",
                      }[self.export_mode.get()]
        prefix = f"{sample_tag}_" if sample_tag else ""
        self.program_name.set(f"{prefix}{key_tag}{mode_tag}_{export_tag}")

    def _on_new_sample(self, path):
        self.sample_path.set(path)
        # A new sample invalidates whatever name (auto or hand-typed) was
        # tied to the old one -- always refresh to match the new sample.
        self._auto_name_dirty = False
        self._on_key_changed()

    def _on_drop(self, event):
        path = event.data.strip("{}")
        self._on_new_sample(path)

    def _browse_sample(self):
        path = filedialog.askopenfilename(
            title="Choose a sample",
            filetypes=[("Audio files", "*.wav *.aif *.aiff *.flac"), ("All files", "*.*")],
        )
        if path:
            self._on_new_sample(path)

    def _set_bank_sample(self, bank_idx, path):
        self.bank_sample_paths[bank_idx].set(path)
        self.bank_sample_display[bank_idx].set(Path(path).name)
        self._auto_name_dirty = False
        self._on_key_changed()

    def _on_bank_drop(self, bank_idx, event):
        path = event.data.strip("{}")
        self._set_bank_sample(bank_idx, path)

    def _browse_bank_sample(self, bank_idx):
        path = filedialog.askopenfilename(
            title=f"Choose a sample for Bank {chr(65 + bank_idx)}",
            filetypes=[("Audio files", "*.wav *.aif *.aiff *.flac"), ("All files", "*.*")],
        )
        if path:
            self._set_bank_sample(bank_idx, path)

    def _refresh_note_picker_buttons(self):
        """
        Rebuilds the note row for the current key/scale -- e.g. changing
        the mode changes which pitch classes are in-scale. Called on
        construction and whenever the key or mode changes. The octave row
        never needs rebuilding (it's just every possible octave), only
        re-highlighting.
        """
        for widget in self.note_row.winfo_children():
            widget.destroy()
        self.note_buttons = {}

        root_pc = theory.note_name_to_pc(self.key_root.get())
        mode = self.key_mode.get()
        note_pcs = [(root_pc + interval) % 12 for interval in theory.SCALE_INTERVALS[mode]]

        if self.picker_note_pc not in note_pcs:
            self.picker_note_pc = note_pcs[0]

        for pc in note_pcs:
            btn = tk.Button(self.note_row, text=theory.NOTE_NAMES[pc], width=3,
                             command=lambda p=pc: self._on_note_picked(p))
            btn.pack(side="left", padx=1)
            self.note_buttons[pc] = btn

        self._refresh_note_highlight()

    def _refresh_octave_highlight(self):
        for octave, btn in self.octave_buttons.items():
            selected = octave == self.picker_octave
            btn.config(relief="sunken" if selected else "raised",
                       bg="#3fa7ff" if selected else self._button_default_bg)

    def _refresh_note_highlight(self):
        for pc, btn in self.note_buttons.items():
            selected = pc == self.picker_note_pc
            btn.config(relief="sunken" if selected else "raised",
                       bg="#3fa7ff" if selected else self._button_default_bg)

    def _refresh_pad_highlight(self):
        for pad_idx, btn in self.custom_pad_buttons.items():
            selected = pad_idx == self.active_custom_pad
            btn.config(relief="sunken" if selected else "raised",
                       bg="#ffd27f" if selected else self._button_default_bg)

    def _on_pad_button_clicked(self, pad_idx):
        """
        Clicking a pad selects it for editing (click it again to
        deselect): the picker rows jump to show its current note (if any)
        and it previews immediately, exactly as before. With a pad
        selected, every subsequent octave/note click (re)assigns and
        previews it -- "click the pad, then the note" as the whole flow.
        """
        if self.active_custom_pad == pad_idx:
            self.active_custom_pad = None
            self._refresh_pad_highlight()
            self.picker_status.set("Click a pad below, then an octave + note to assign it.")
            return

        self.active_custom_pad = pad_idx
        note = self.pad_notes.get(pad_idx)
        if note is not None:
            self.picker_octave = note // 12 - 2
            self.picker_note_pc = note % 12
            self._refresh_octave_highlight()
            self._refresh_note_highlight()
        self._refresh_pad_highlight()

        bank_idx = pad_idx // 16
        bank_sample = self.bank_sample_paths[bank_idx].get()
        self.picker_status.set(
            f"Editing pad {pad_idx % 16 + 1} in Bank {chr(65 + bank_idx)} -- "
            "pick an octave and note, or Clear Pad.")
        if note is not None:
            self._preview_custom_pad(bank_sample, note)
        elif not bank_sample:
            # Warned once per pad selection, not per octave/note click --
            # every click (re)assigns, so warning on each one would pop a
            # dialog for every note auditioned while exploring this pad.
            messagebox.showwarning("No sample for this bank",
                                    f"Drop a sample into Bank {chr(65 + bank_idx)} too, "
                                    "or this pad will be skipped at build time.")

    def _on_octave_picked(self, octave):
        self.picker_octave = octave
        self._refresh_octave_highlight()
        self._assign_active_pad()

    def _on_note_picked(self, note_pc):
        self.picker_note_pc = note_pc
        self._refresh_note_highlight()
        self._assign_active_pad()

    def _assign_active_pad(self):
        pad_idx = self.active_custom_pad
        if pad_idx is None or self.picker_note_pc is None:
            return
        note = max(0, min(127, (self.picker_octave + 2) * 12 + self.picker_note_pc))
        bank_idx = pad_idx // 16
        bank_sample = self.bank_sample_paths[bank_idx].get()
        self.pad_notes[pad_idx] = note
        self.custom_pad_buttons[pad_idx].config(text=theory.midi_to_name(note))
        self._preview_custom_pad(bank_sample, note)

    def _on_clear_active_pad(self):
        pad_idx = self.active_custom_pad
        if pad_idx is None:
            return
        self.pad_notes.pop(pad_idx, None)
        self.custom_pad_buttons[pad_idx].config(text="–")

    def _preview_custom_pad(self, bank_sample, note):
        """Plays what a pad's assignment would sound like -- used both
        right after picking a new note and when re-clicking an already-
        assigned pad to hear it again without changing it."""
        if not bank_sample or not Path(bank_sample).exists():
            return
        try:
            base_audio, sr = audio.format_for_mpc(bank_sample, force_mono=self.force_mono.get())
        except Exception:
            return
        root_pc = theory.note_name_to_pc(self.key_root.get())
        ref_midi = theory.nearest_root_midi(root_pc)
        preview = audio.render_pitched(base_audio, note - ref_midi)
        self.preview_player.play(preview * (self.level.get() / 100), sr)

    def _on_copy_bank_notes(self):
        from_idx = ord(self.copy_from_bank.get()) - ord("A")
        to_idx = ord(self.copy_to_bank.get()) - ord("A")
        if from_idx == to_idx:
            return

        for offset in range(16):
            src_pad = from_idx * 16 + offset
            dst_pad = to_idx * 16 + offset
            note = self.pad_notes.get(src_pad)
            if note is not None:
                self.pad_notes[dst_pad] = note
                self.custom_pad_buttons[dst_pad].config(text=theory.midi_to_name(note))
            else:
                self.pad_notes.pop(dst_pad, None)
                self.custom_pad_buttons[dst_pad].config(text="–")

        self.status_text.set(
            f"Copied Bank {self.copy_from_bank.get()}'s note layout to Bank {self.copy_to_bank.get()}.")

    def _on_autofill_slider_changed(self, value_str):
        self.autofill_octave_label.config(text=str(round(float(value_str))))

    def _on_level_slider_changed(self, value_str):
        self.level.set(round(float(value_str)))
        self.level_value_label.config(text=str(self.level.get()))

    def _on_autofill_bank(self):
        bank_idx = ord(self.autofill_bank.get()) - ord("A")
        start_octave = round(self.autofill_start_octave.get())
        root_pc = theory.note_name_to_pc(self.key_root.get())
        mode = self.key_mode.get()
        start_midi = (start_octave + 2) * 12 + root_pc
        notes = theory.scale_notes_from(root_pc, mode, start_midi, count=16)

        for offset in range(16):
            pad_idx = bank_idx * 16 + offset
            if offset < len(notes):
                note = notes[offset]
                self.pad_notes[pad_idx] = note
                self.custom_pad_buttons[pad_idx].config(text=theory.midi_to_name(note))
            else:
                self.pad_notes.pop(pad_idx, None)
                self.custom_pad_buttons[pad_idx].config(text="–")

        if notes:
            self.status_text.set(
                f"Filled Bank {self.autofill_bank.get()} with {theory.midi_to_name(notes[0])} "
                f"to {theory.midi_to_name(notes[-1])}. You can still Copy it to other banks below.")
        else:
            self.status_text.set("That starting octave is past the top of the usable range.")

    def _browse_output(self):
        path = filedialog.askdirectory(title="Choose output folder")
        if path:
            self.output_dir.set(path)

    def _open_output_folder(self):
        target = getattr(self, "_last_output_path", None)
        if target and target.exists():
            if sys.platform == "darwin":
                subprocess.run(["open", str(target)])
            else:
                subprocess.run(["xdg-open", str(target)])

    def _resolve_root_midi(self):
        if self.auto_root.get():
            return None
        return theory.name_to_midi(self.manual_root_note.get().strip())

    def _on_build(self):
        if self.export_mode.get() == "custom":
            self._on_build_custom()
            return
        if self.export_mode.get() == "midi_map":
            self._on_build_midi_map()
            return
        if self.export_mode.get() in MIDI_CHORD_MAP_SIZES:
            self._on_build_midi_chord_map()
            return

        sample = self.sample_path.get().strip()
        if not sample:
            messagebox.showwarning("No sample", "Drag in or browse to a sample first.")
            return
        if not Path(sample).exists():
            messagebox.showerror("Not found", f"Sample file not found:\n{sample}")
            return

        try:
            sample_root_midi = self._resolve_root_midi()
        except Exception:
            messagebox.showerror("Bad root note", "Couldn't parse the sample's root note (e.g. 'C3').")
            return

        program_name = self.program_name.get().strip() or "MPC_PROGRAM"
        output_dir = Path(self.output_dir.get().strip()) / program_name
        root_pc = theory.note_name_to_pc(self.key_root.get())
        mode = self.key_mode.get()
        export_mode = self.export_mode.get()
        force_mono = self.force_mono.get()
        play_mode = (build.PLAY_MODE_ONE_SHOT if self.play_mode.get() == "one_shot"
                     else build.PLAY_MODE_NOTE_ON)
        output = OUTPUT_VALUE_BY_KEY[self.output_routing.get()]
        level = self.level.get()

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Building…")

        thread = threading.Thread(
            target=self._run_build,
            args=(export_mode, sample, root_pc, mode, output_dir, program_name, sample_root_midi,
                  force_mono, play_mode, output, level),
            daemon=True,
        )
        thread.start()

    def _run_build(self, export_mode, sample, root_pc, mode, output_dir, program_name,
                    sample_root_midi, force_mono, play_mode, output, level):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            if export_mode == "scale":
                pgm_path = build.build_scale_program(
                    sample, root_pc, mode, output_dir, program_name, sample_root_midi, progress,
                    force_mono, play_mode, output, level)
            else:
                row_size = 4 if export_mode == "chord4" else 8
                pgm_path = build.build_chord_program(
                    sample, root_pc, mode, row_size, output_dir, program_name, sample_root_midi,
                    progress, force_mono, play_mode, output, level)
        except Exception as exc:
            self.after(0, lambda: self._on_build_error(exc))
            return

        self.after(0, lambda: self._on_build_done(pgm_path))

    def _on_build_custom(self):
        bank_paths = [p.get().strip() or None for p in self.bank_sample_paths]
        if not any(bank_paths):
            messagebox.showwarning("No samples", "Drop a sample into at least one bank first.")
            return
        if not self.pad_notes:
            messagebox.showwarning("No pads assigned", "Click at least one pad to assign it a note first.")
            return

        unresolvable = [p for p in self.pad_notes if bank_paths[p // 16] is None]
        if unresolvable:
            proceed = messagebox.askyesno(
                "Some pads have no sample",
                f"{len(unresolvable)} assigned pad(s) are in a bank with no sample dropped in, "
                "and will be skipped. Continue anyway?")
            if not proceed:
                return

        program_name = self.program_name.get().strip() or "MPC_PROGRAM"
        output_dir = Path(self.output_dir.get().strip()) / program_name
        root_pc = theory.note_name_to_pc(self.key_root.get())
        force_mono = self.force_mono.get()
        play_mode = (build.PLAY_MODE_ONE_SHOT if self.play_mode.get() == "one_shot"
                     else build.PLAY_MODE_NOTE_ON)
        output = OUTPUT_VALUE_BY_KEY[self.output_routing.get()]
        level = self.level.get()
        pad_notes = dict(self.pad_notes)

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Building…")

        thread = threading.Thread(
            target=self._run_build_custom,
            args=(bank_paths, pad_notes, root_pc, output_dir, program_name, force_mono, play_mode,
                  output, level),
            daemon=True,
        )
        thread.start()

    def _run_build_custom(self, bank_paths, pad_notes, root_pc, output_dir, program_name,
                           force_mono, play_mode, output, level):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            pgm_path = build.build_custom_program(
                bank_paths, pad_notes, root_pc, output_dir, program_name, progress,
                force_mono, play_mode, output, level)
        except Exception as exc:
            self.after(0, lambda: self._on_build_error(exc))
            return

        self.after(0, lambda: self._on_build_done(pgm_path))

    def _on_build_midi_map(self):
        try:
            sample_root_midi = self._resolve_root_midi()
        except Exception:
            messagebox.showerror("Bad root note", "Couldn't parse the root note (e.g. 'C3').")
            return

        program_name = self.program_name.get().strip() or "MPC_PROGRAM"
        output_dir = Path(self.output_dir.get().strip()) / program_name
        root_pc = theory.note_name_to_pc(self.key_root.get())
        mode = self.key_mode.get()

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Building…")

        thread = threading.Thread(
            target=self._run_build_midi_map,
            args=(root_pc, mode, output_dir, program_name, sample_root_midi),
            daemon=True,
        )
        thread.start()

    def _run_build_midi_map(self, root_pc, mode, output_dir, program_name, sample_root_midi):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            pgm_path = build.build_midi_map_program(
                root_pc, mode, output_dir, program_name, sample_root_midi, progress)
        except Exception as exc:
            self.after(0, lambda: self._on_build_error(exc))
            return

        self.after(0, lambda: self._on_build_done(pgm_path))

    def _on_build_midi_chord_map(self):
        try:
            sample_root_midi = self._resolve_root_midi()
        except Exception:
            messagebox.showerror("Bad root note", "Couldn't parse the root note (e.g. 'C3').")
            return

        program_name = self.program_name.get().strip() or "MPC_PROGRAM"
        output_dir = Path(self.output_dir.get().strip()) / program_name
        root_pc = theory.note_name_to_pc(self.key_root.get())
        mode = self.key_mode.get()
        row_size = MIDI_CHORD_MAP_SIZES[self.export_mode.get()]

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Building…")

        thread = threading.Thread(
            target=self._run_build_midi_chord_map,
            args=(root_pc, mode, row_size, output_dir, program_name, sample_root_midi),
            daemon=True,
        )
        thread.start()

    def _run_build_midi_chord_map(self, root_pc, mode, row_size, output_dir, program_name,
                                   sample_root_midi):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            pgm_path = build.build_midi_chord_map_program(
                root_pc, mode, row_size, output_dir, program_name, sample_root_midi, progress)
        except Exception as exc:
            self.after(0, lambda: self._on_build_error(exc))
            return

        self.after(0, lambda: self._on_build_done(pgm_path))

    def _on_build_done(self, pgm_path):
        self._last_output_path = pgm_path.parent
        self.build_button.config(state="normal")
        self.open_folder_button.config(state="normal")
        self.progress.config(value=100)
        has_samples = any(pgm_path.parent.glob("*.WAV"))
        suffix = "and samples " if has_samples else ""
        self.status_text.set(f"Done. Wrote {pgm_path.name} {suffix}to:\n{pgm_path.parent}")

    def _on_build_error(self, exc):
        self.build_button.config(state="normal")
        self.status_text.set("Build failed — see error dialog.")
        messagebox.showerror("Build failed", str(exc))
