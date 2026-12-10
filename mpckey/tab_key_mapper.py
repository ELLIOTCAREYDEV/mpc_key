"""Key Mapper tab: set a key, drag in a stab, export an MPC1000-ready program."""

import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from . import build, pgm, theory
from .dnd import DND_FILES, HAVE_DND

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
        self.key_root = tk.StringVar(value="C")
        self.key_mode = tk.StringVar(value="major")
        self.export_mode = tk.StringVar(value="scale")
        self.auto_root = tk.BooleanVar(value=True)
        self.force_mono = tk.BooleanVar(value=False)
        self.play_mode = tk.StringVar(value="one_shot")
        self.output_routing = tk.StringVar(value="stereo")
        self.manual_root_note = tk.StringVar(value="C3")
        self.program_name = tk.StringVar(value="CMAJ_SC")
        self.output_dir = tk.StringVar(value=str(DEFAULT_OUTPUT_DIR))
        self.status_text = tk.StringVar(value="Pick a key, drop in a sample, then Build.")

        self._auto_name_dirty = False
        self._build_ui()

    # -- UI construction -----------------------------------------------

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}
        frame = ttk.Frame(self)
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

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Sample's root note", font=("", 11, "bold")).grid(row=row, column=0, sticky="w")
        row += 1
        root_frame = ttk.Frame(frame)
        root_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(root_frame, text="Auto (matches the key, near middle C)",
                         variable=self.auto_root, command=self._toggle_manual_root).pack(side="left")
        self.manual_root_entry = ttk.Entry(root_frame, textvariable=self.manual_root_note, width=6,
                                            state="disabled")
        self.manual_root_entry.pack(side="left", padx=(10, 0))
        ttk.Label(root_frame, text="e.g. C3, D#4").pack(side="left", padx=(4, 0))
        row += 1

        ttk.Checkbutton(frame, text="Convert to mono (downmix stereo samples)",
                         variable=self.force_mono).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        play_mode_frame = ttk.Frame(frame)
        play_mode_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(play_mode_frame, text="Play mode:").pack(side="left")
        ttk.Radiobutton(play_mode_frame, text="One Shot", variable=self.play_mode,
                         value="one_shot").pack(side="left", padx=(8, 0))
        ttk.Radiobutton(play_mode_frame, text="Note On", variable=self.play_mode,
                         value="note_on").pack(side="left", padx=(8, 0))
        row += 1

        build_output_picker(frame, self.output_routing).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Sample", font=("", 11, "bold")).grid(row=row, column=0, sticky="w")
        row += 1
        self.drop_zone = tk.Label(frame, text="Drag an audio file here, or click to browse",
                                   relief="groove", width=50, height=3, bg="#f0f0f0", fg="#444")
        self.drop_zone.grid(row=row, column=0, columnspan=2, sticky="ew")
        self.drop_zone.bind("<Button-1>", lambda e: self._browse_sample())
        if HAVE_DND:
            self.drop_zone.drop_target_register(DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self._on_drop)
        row += 1
        ttk.Label(frame, textvariable=self.sample_path, foreground="#006600").grid(
            row=row, column=0, columnspan=2, sticky="w")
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

    # -- Event handlers --------------------------------------------------

    def _toggle_manual_root(self):
        self.manual_root_entry.config(state="disabled" if self.auto_root.get() else "normal")

    def _select_mode(self, mode_key):
        self.key_mode.set(mode_key)
        self._on_key_changed()

    def _sample_tag(self, max_len=8):
        stem = Path(self.sample_path.get()).stem if self.sample_path.get() else ""
        cleaned = "".join(c for c in stem.upper() if c.isalnum())
        return cleaned[:max_len]

    def _on_key_changed(self, *_args):
        if self._auto_name_dirty:
            return
        sample_tag = self._sample_tag()
        key_tag = self.key_root.get().replace("#", "S")
        mode_tag = theory.MODE_ABBREV[self.key_mode.get()]
        # Condensed to fit the MPC1000's own short on-screen name display,
        # e.g. "RHODESS_FSMI_C8" rather than something that only shows its
        # tail ("...CH4") once the hardware truncates a longer name.
        export_tag = {"scale": "SC", "chord4": "C4", "chord8": "C8"}[self.export_mode.get()]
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

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Building…")

        thread = threading.Thread(
            target=self._run_build,
            args=(export_mode, sample, root_pc, mode, output_dir, program_name, sample_root_midi,
                  force_mono, play_mode, output),
            daemon=True,
        )
        thread.start()

    def _run_build(self, export_mode, sample, root_pc, mode, output_dir, program_name,
                    sample_root_midi, force_mono, play_mode, output):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            if export_mode == "scale":
                pgm_path = build.build_scale_program(
                    sample, root_pc, mode, output_dir, program_name, sample_root_midi, progress,
                    force_mono, play_mode, output)
            else:
                row_size = 4 if export_mode == "chord4" else 8
                pgm_path = build.build_chord_program(
                    sample, root_pc, mode, row_size, output_dir, program_name, sample_root_midi,
                    progress, force_mono, play_mode, output)
        except Exception as exc:
            self.after(0, lambda: self._on_build_error(exc))
            return

        self.after(0, lambda: self._on_build_done(pgm_path))

    def _on_build_done(self, pgm_path):
        self._last_output_path = pgm_path.parent
        self.build_button.config(state="normal")
        self.open_folder_button.config(state="normal")
        self.progress.config(value=100)
        self.status_text.set(f"Done. Wrote {pgm_path.name} and samples to:\n{pgm_path.parent}")

    def _on_build_error(self, exc):
        self.build_button.config(state="normal")
        self.status_text.set("Build failed — see error dialog.")
        messagebox.showerror("Build failed", str(exc))
