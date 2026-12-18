"""
Drum Kit Builder tab: drag in a whole kit's worth of samples at once, and
they're automatically grouped by instrument family (kicks with kicks,
hats with hats, ...) and packed into banks -- rather than you manually
dropping and assigning each one. Play mode / Output / mono can be set per
bank (the default for everything in it) or per individual pad (overriding
just that one).
"""

import re
import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from . import audio, build, drumkit, pgm
from .dnd import DND_FILES, HAVE_DND
from .playback import Player
from .scrollable import ScrollableFrame
from .tab_key_mapper import DEFAULT_OUTPUT_DIR, OUTPUT_VALUE_BY_KEY, build_output_picker

AUDIO_EXTENSIONS = {".wav", ".aif", ".aiff", ".flac"}


def _split_dropped_paths(tk_widget, data):
    """Robustly splits a (possibly multi-file) tkinterdnd2 drop payload --
    paths with spaces come brace-wrapped, so a plain str.split() would
    break them apart; Tcl's own list-splitting handles that correctly."""
    try:
        return [p for p in tk_widget.tk.splitlist(data)]
    except Exception:
        return [p.strip("{}") for p in re.findall(r"\{[^}]*\}|\S+", data)]


class DrumKitTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)

        self.sample_paths = []  # every sample dropped in so far, in drop order
        self.pad_assignments = {}  # pad_idx -> sample_path, from drumkit.assign_to_banks
        self.bank_labels = {}  # bank_idx -> detected family label, for display

        self.bank_play_mode = [tk.StringVar(value="one_shot") for _ in range(4)]
        self.bank_output = [tk.StringVar(value="stereo") for _ in range(4)]
        self.bank_mono = [tk.BooleanVar(value=False) for _ in range(4)]
        self.bank_level = [tk.IntVar(value=build.DEFAULT_LEVEL) for _ in range(4)]

        self.pad_overrides = {}  # pad_idx -> {"play_mode", "output", "force_mono", "level"}
        self.active_pad = None
        self.override_enabled = tk.BooleanVar(value=False)
        self.override_play_mode = tk.StringVar(value="one_shot")
        self.override_output = tk.StringVar(value="stereo")
        self.override_mono = tk.BooleanVar(value=False)
        self.override_level = tk.IntVar(value=build.DEFAULT_LEVEL)
        self.override_status = tk.StringVar(value="Click an assigned pad to override its settings.")

        self.program_name = tk.StringVar(value="DRUMKIT")
        self.output_dir = tk.StringVar(value=str(DEFAULT_OUTPUT_DIR))
        self.status_text = tk.StringVar(
            value="Drag in your kit's samples (any number at once), or click to browse.")

        self.pad_buttons = {}
        self.preview_player = Player()
        self._auto_name_dirty = False
        self._suspend_override_callbacks = False

        self._build_ui()

    # -- UI construction -----------------------------------------------

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        frame = ttk.Frame(self.scroll.content)
        frame.pack(fill="both", expand=True, **pad)
        for col in range(4):
            frame.columnconfigure(col, weight=1)

        row = 0
        ttk.Label(frame, text="Drum kit samples", font=("", 11, "bold")).grid(
            row=row, column=0, columnspan=4, sticky="w")
        row += 1
        self.drop_zone = tk.Label(
            frame, text="Drag your kit's samples here (any number at once), or click to browse",
            relief="groove", width=100, height=3, bg="#f0f0f0", fg="#444")
        self.drop_zone.grid(row=row, column=0, columnspan=4, sticky="ew")
        self.drop_zone.bind("<Button-1>", lambda e: self._browse_samples())
        if HAVE_DND:
            self.drop_zone.drop_target_register(DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self._on_drop)
        row += 1

        controls_frame = ttk.Frame(frame)
        controls_frame.grid(row=row, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Button(controls_frame, text="Clear Kit", command=self._on_clear_kit).pack(side="left")
        ttk.Label(controls_frame, text="  Grouped by instrument family (kicks with kicks, hats "
                                        "with hats, ...) across up to 4 banks.",
                  font=("", 8), foreground="#666").pack(side="left")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=4, sticky="ew", pady=8)
        row += 1

        self.banks_row = row
        self.bank_frames = []
        for bank_idx in range(4):
            bank_frame = ttk.Frame(frame)
            bank_frame.grid(row=row, column=bank_idx, padx=4, sticky="n")
            self.bank_frames.append(bank_frame)
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=4, sticky="ew", pady=8)
        row += 1

        self._build_override_section(frame, row)
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=4, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Program name").grid(row=row, column=0, sticky="w")
        row += 1
        self.program_entry = ttk.Entry(frame, textvariable=self.program_name, width=40)
        self.program_entry.grid(row=row, column=0, columnspan=4, sticky="w")
        self.program_entry.bind("<KeyRelease>", lambda e: setattr(self, "_auto_name_dirty", True))
        row += 1

        ttk.Label(frame, text="Output folder").grid(row=row, column=0, sticky="w")
        row += 1
        out_frame = ttk.Frame(frame)
        out_frame.grid(row=row, column=0, columnspan=4, sticky="w")
        ttk.Entry(out_frame, textvariable=self.output_dir, width=40).pack(side="left")
        ttk.Button(out_frame, text="Browse…", command=self._browse_output).pack(side="left", padx=(6, 0))
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=4, sticky="ew", pady=8)
        row += 1

        self.build_button = ttk.Button(frame, text="Build", command=self._on_build)
        self.build_button.grid(row=row, column=0, sticky="w")
        self.open_folder_button = ttk.Button(frame, text="Open Folder…",
                                              command=self._open_output_folder, state="disabled")
        self.open_folder_button.grid(row=row, column=1, sticky="w")
        row += 1

        self.progress = ttk.Progressbar(frame, length=600, mode="determinate")
        self.progress.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        row += 1

        ttk.Label(frame, textvariable=self.status_text, wraplength=700).grid(
            row=row, column=0, columnspan=4, sticky="w", pady=(4, 0))

        self._rebuild_bank_columns()

    def _build_override_section(self, parent, row):
        section = ttk.Frame(parent)
        section.grid(row=row, column=0, columnspan=4, sticky="w")
        ttk.Label(section, text="Pad override", font=("", 11, "bold")).pack(anchor="w")
        ttk.Label(section, textvariable=self.override_status).pack(anchor="w")

        self.override_check = ttk.Checkbutton(
            section, text="Override this pad's settings", variable=self.override_enabled,
            command=self._on_override_toggled, state="disabled")
        self.override_check.pack(anchor="w", pady=(4, 0))

        self.override_controls = ttk.Frame(section)
        self.override_controls.pack(anchor="w", pady=(2, 0))

        pm_frame = ttk.Frame(self.override_controls)
        pm_frame.pack(anchor="w")
        ttk.Label(pm_frame, text="Play mode:").pack(side="left")
        self.override_pm_one_shot = ttk.Radiobutton(
            pm_frame, text="One Shot", variable=self.override_play_mode, value="one_shot",
            command=self._on_override_settings_changed)
        self.override_pm_one_shot.pack(side="left", padx=(8, 0))
        self.override_pm_note_on = ttk.Radiobutton(
            pm_frame, text="Note On", variable=self.override_play_mode, value="note_on",
            command=self._on_override_settings_changed)
        self.override_pm_note_on.pack(side="left", padx=(8, 0))

        self.override_output_picker = build_output_picker(self.override_controls, self.override_output)
        self.override_output_picker.pack(anchor="w", pady=(4, 0))
        self.override_output.trace_add("write", lambda *_a: self._on_override_settings_changed())

        self.override_mono_check = ttk.Checkbutton(
            self.override_controls, text="Convert to mono", variable=self.override_mono,
            command=self._on_override_settings_changed)
        self.override_mono_check.pack(anchor="w", pady=(4, 0))

        level_frame = ttk.Frame(self.override_controls)
        level_frame.pack(anchor="w", pady=(4, 0))
        ttk.Label(level_frame, text="Level:").pack(side="left")
        self.override_level_scale = ttk.Scale(
            level_frame, from_=0, to=127, orient="horizontal", length=140,
            variable=self.override_level, command=self._on_override_level_slider_changed)
        self.override_level_scale.pack(side="left", padx=(8, 4))
        self.override_level_value_label = ttk.Label(
            level_frame, text=str(self.override_level.get()), width=3)
        self.override_level_value_label.pack(side="left")

        self._set_override_controls_state("disabled")

    def _set_override_controls_state(self, state):
        for widget in (self.override_pm_one_shot, self.override_pm_note_on, self.override_mono_check,
                       self.override_level_scale):
            widget.config(state=state)
        for child in self.override_output_picker.winfo_children():
            if isinstance(child, ttk.OptionMenu):
                child.config(state=state)

    def _rebuild_bank_columns(self):
        """(Re)builds all 4 bank columns -- header, per-bank settings, and
        the 4x4 pad grid -- from the current self.pad_assignments /
        self.bank_labels. Called after every drop/clear."""
        self.pad_buttons = {}
        for bank_idx, bank_frame in enumerate(self.bank_frames):
            for widget in bank_frame.winfo_children():
                widget.destroy()

            label_text = f"Bank {chr(65 + bank_idx)}"
            if bank_idx in self.bank_labels:
                label_text += f" — {self.bank_labels[bank_idx]}"
            ttk.Label(bank_frame, text=label_text, font=("", 10, "bold"),
                      wraplength=160).pack()

            ttk.Checkbutton(bank_frame, text="Mono", variable=self.bank_mono[bank_idx]).pack(anchor="w")
            pm_frame = ttk.Frame(bank_frame)
            pm_frame.pack(anchor="w")
            ttk.Radiobutton(pm_frame, text="One Shot", variable=self.bank_play_mode[bank_idx],
                             value="one_shot").pack(side="left")
            ttk.Radiobutton(pm_frame, text="Note On", variable=self.bank_play_mode[bank_idx],
                             value="note_on").pack(side="left", padx=(4, 0))
            build_output_picker(bank_frame, self.bank_output[bank_idx]).pack(anchor="w", pady=(2, 4))
            level_frame = ttk.Frame(bank_frame)
            level_frame.pack(anchor="w", pady=(0, 4))
            ttk.Label(level_frame, text="Level:").pack(side="left")
            level_label = ttk.Label(level_frame, text=str(self.bank_level[bank_idx].get()), width=3)
            ttk.Scale(level_frame, from_=0, to=127, orient="horizontal", length=100,
                      variable=self.bank_level[bank_idx],
                      command=lambda v, lbl=level_label, var=self.bank_level[bank_idx]:
                          lbl.config(text=str(round(float(v))))).pack(side="left", padx=(4, 4))
            level_label.pack(side="left")

            grid_frame = ttk.Frame(bank_frame)
            grid_frame.pack()
            for r in range(4):
                for c in range(4):
                    pad_idx = bank_idx * 16 + r * 4 + c
                    sample = self.pad_assignments.get(pad_idx)
                    text = self._pad_label(pad_idx, sample)
                    btn = tk.Button(grid_frame, text=text, width=10, wraplength=70,
                                     state="normal" if sample else "disabled",
                                     command=lambda p=pad_idx: self._on_pad_clicked(p))
                    btn.grid(row=r, column=c, padx=1, pady=1)
                    self.pad_buttons[pad_idx] = btn

        self._refresh_pad_highlight()

    def _pad_label(self, pad_idx, sample):
        if not sample:
            return "–"
        stem = Path(sample).stem
        text = stem if len(stem) <= 12 else stem[:11] + "…"
        if pad_idx in self.pad_overrides:
            text += "\n*"
        return text

    def _refresh_pad_buttons_text(self):
        for pad_idx, btn in self.pad_buttons.items():
            btn.config(text=self._pad_label(pad_idx, self.pad_assignments.get(pad_idx)))

    def _refresh_pad_highlight(self):
        for pad_idx, btn in self.pad_buttons.items():
            is_active = pad_idx == self.active_pad
            btn.config(relief="sunken" if is_active else "raised")

    # -- Sample loading --------------------------------------------------

    def _sample_tag(self, max_len=10):
        if not self.sample_paths:
            return ""
        stem = Path(self.sample_paths[0]).stem
        cleaned = "".join(c for c in stem.upper() if c.isalnum())
        return cleaned[:max_len]

    def _update_program_name(self):
        if self._auto_name_dirty:
            return
        self.program_name.set("DRUMKIT")

    def _add_samples(self, paths):
        audio_paths = [p for p in paths if Path(p).suffix.lower() in AUDIO_EXTENSIONS]
        skipped = len(paths) - len(audio_paths)
        if not audio_paths:
            if skipped:
                messagebox.showwarning(
                    "No audio files", "None of the dropped files looked like audio "
                    "(expected .wav/.aif/.aiff/.flac).")
            return

        self.sample_paths.extend(audio_paths)
        self.pad_overrides = {}
        self.active_pad = None
        self._recompute_layout()

        suffix = f" ({skipped} non-audio file(s) ignored)" if skipped else ""
        self.status_text.set(
            f"{len(self.sample_paths)} sample(s) loaded across {len(self.bank_labels)} bank(s).{suffix}")

    def _recompute_layout(self):
        self.pad_assignments, dropped, self.bank_labels = drumkit.assign_to_banks(self.sample_paths)
        self._rebuild_bank_columns()
        self._update_override_section()
        self._update_program_name()
        if dropped:
            messagebox.showwarning(
                "Some samples didn't fit",
                f"{len(dropped)} sample(s) didn't fit within 4 banks of 16 pads and were left "
                "out:\n\n" + "\n".join(Path(p).name for p in dropped[:20])
                + ("\n…" if len(dropped) > 20 else ""))

    def _on_clear_kit(self):
        self.sample_paths = []
        self.pad_assignments = {}
        self.bank_labels = {}
        self.pad_overrides = {}
        self.active_pad = None
        self._auto_name_dirty = False
        self._rebuild_bank_columns()
        self._update_override_section()
        self.status_text.set("Cleared. Drag in your kit's samples, or click to browse.")

    def _on_drop(self, event):
        paths = _split_dropped_paths(self.drop_zone, event.data)
        self._add_samples(paths)

    def _browse_samples(self):
        paths = filedialog.askopenfilenames(
            title="Choose drum kit samples (select multiple)",
            filetypes=[("Audio files", "*.wav *.aif *.aiff *.flac"), ("All files", "*.*")],
        )
        if paths:
            self._add_samples(list(paths))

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

    # -- Pad override -----------------------------------------------------

    def _effective_settings(self, pad_idx):
        bank_idx = pad_idx // 16
        override = self.pad_overrides.get(pad_idx)
        if override:
            return override
        return {
            "play_mode": self.bank_play_mode[bank_idx].get(),
            "output": self.bank_output[bank_idx].get(),
            "force_mono": self.bank_mono[bank_idx].get(),
            "level": self.bank_level[bank_idx].get(),
        }

    def _on_pad_clicked(self, pad_idx):
        sample = self.pad_assignments.get(pad_idx)
        if not sample:
            return

        if self.active_pad == pad_idx:
            self.active_pad = None
            self._refresh_pad_highlight()
            self._update_override_section()
            return

        self.active_pad = pad_idx
        self._refresh_pad_highlight()
        self._update_override_section()
        self._preview_pad(pad_idx)

    def _update_override_section(self):
        if self.active_pad is None:
            self.override_status.set("Click an assigned pad to override its settings.")
            self.override_check.config(state="disabled")
            self._suspend_override_callbacks = True
            self.override_enabled.set(False)
            self._suspend_override_callbacks = False
            self._set_override_controls_state("disabled")
            return

        pad_idx = self.active_pad
        bank_idx = pad_idx // 16
        sample = self.pad_assignments.get(pad_idx)
        self.override_status.set(
            f"Editing pad {pad_idx % 16 + 1} in Bank {chr(65 + bank_idx)} — {Path(sample).name}")
        self.override_check.config(state="normal")

        settings = self._effective_settings(pad_idx)
        self._suspend_override_callbacks = True
        self.override_enabled.set(pad_idx in self.pad_overrides)
        self.override_play_mode.set(settings["play_mode"])
        self.override_output.set(settings["output"])
        self.override_mono.set(settings["force_mono"])
        self.override_level.set(settings["level"])
        self.override_level_value_label.config(text=str(self.override_level.get()))
        self._suspend_override_callbacks = False
        self._set_override_controls_state("normal" if pad_idx in self.pad_overrides else "disabled")

    def _on_override_level_slider_changed(self, value_str):
        self.override_level_value_label.config(text=str(self.override_level.get()))
        self._on_override_settings_changed()

    def _on_override_toggled(self):
        if self._suspend_override_callbacks or self.active_pad is None:
            return
        pad_idx = self.active_pad
        if self.override_enabled.get():
            self.pad_overrides[pad_idx] = {
                "play_mode": self.override_play_mode.get(),
                "output": self.override_output.get(),
                "force_mono": self.override_mono.get(),
                "level": self.override_level.get(),
            }
            self._set_override_controls_state("normal")
        else:
            self.pad_overrides.pop(pad_idx, None)
            self._set_override_controls_state("disabled")
            self._update_override_section()
        self._refresh_pad_buttons_text()

    def _on_override_settings_changed(self):
        if self._suspend_override_callbacks or self.active_pad is None:
            return
        if not self.override_enabled.get():
            return
        self.pad_overrides[self.active_pad] = {
            "play_mode": self.override_play_mode.get(),
            "output": self.override_output.get(),
            "force_mono": self.override_mono.get(),
            "level": self.override_level.get(),
        }
        self._preview_pad(self.active_pad)

    def _preview_pad(self, pad_idx):
        sample = self.pad_assignments.get(pad_idx)
        if not sample or not Path(sample).exists():
            return
        settings = self._effective_settings(pad_idx)
        try:
            data, sr = audio.format_for_mpc(sample, force_mono=settings["force_mono"])
        except Exception:
            return
        self.preview_player.play(data * (settings["level"] / 100), sr)

    # -- Build --------------------------------------------------------------

    def _on_build(self):
        if not self.pad_assignments:
            messagebox.showwarning("No samples", "Drag in your kit's samples first.")
            return

        program_name = self.program_name.get().strip() or "MPC_DRUMKIT"
        output_dir = Path(self.output_dir.get().strip()) / program_name

        pad_settings = {}
        for pad_idx in self.pad_assignments:
            settings = self._effective_settings(pad_idx)
            pad_settings[pad_idx] = {
                "sample_path": self.pad_assignments[pad_idx],
                "force_mono": settings["force_mono"],
                "play_mode": (build.PLAY_MODE_ONE_SHOT if settings["play_mode"] == "one_shot"
                              else build.PLAY_MODE_NOTE_ON),
                "output": OUTPUT_VALUE_BY_KEY[settings["output"]],
                "level": settings["level"],
            }

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Building…")

        thread = threading.Thread(
            target=self._run_build, args=(pad_settings, output_dir, program_name), daemon=True)
        thread.start()

    def _run_build(self, pad_settings, output_dir, program_name):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            pgm_path = build.build_drum_kit_program(pad_settings, output_dir, program_name, progress)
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
