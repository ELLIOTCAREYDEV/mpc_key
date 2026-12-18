"""
Drum Variator tab: drop in one drum hit, pick which of Pitch/Volume/
Envelope/Filter to randomize (and how much), and spread 2/4/6/8 slightly
varied takes across a bank's pads for round-robin use -- hitting a
different one each repeat instead of the exact same sample every time,
the classic trick for a drum machine/sampler (like the MPC1000) with no
built-in round-robin engine of its own.
"""

import random
import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from . import audio, build, pgm
from .dnd import DND_FILES, HAVE_DND
from .playback import Player
from .scrollable import ScrollableFrame
from .tab_key_mapper import DEFAULT_OUTPUT_DIR, OUTPUT_VALUE_BY_KEY, build_output_picker

VARIATION_COUNTS = (2, 4, 6, 8)


class DrumVariatorTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)

        self.sample_path = tk.StringVar()
        self.force_mono = tk.BooleanVar(value=False)
        self.play_mode = tk.StringVar(value="one_shot")
        self.output_routing = tk.StringVar(value="stereo")
        self.variation_count = tk.IntVar(value=4)
        self.bank_choice = tk.StringVar(value="A")

        self.base_level = tk.IntVar(value=build.DEFAULT_LEVEL)

        self.vary_pitch = tk.BooleanVar(value=True)
        self.pitch_intensity = tk.DoubleVar(value=40)
        self.vary_volume = tk.BooleanVar(value=True)
        self.volume_intensity = tk.DoubleVar(value=40)
        self.vary_envelope = tk.BooleanVar(value=False)
        self.envelope_intensity = tk.DoubleVar(value=40)
        self.vary_filter = tk.BooleanVar(value=False)
        self.filter_intensity = tk.DoubleVar(value=40)

        self.program_name = tk.StringVar(value="DRMVAR")
        self.output_dir = tk.StringVar(value=str(DEFAULT_OUTPUT_DIR))
        self.variation_details = tk.StringVar(value="Generate Variations to see each pad's values.")
        self.status_text = tk.StringVar(
            value="Drop in a drum hit, choose what to vary, then Generate Variations.")

        self._base_audio = None  # formatted via audio.format_for_mpc
        self.variations = None  # list of dicts from build.generate_drum_variations, or None
        self.preview_player = Player()
        self.pad_buttons = {}

        self._auto_name_dirty = False
        self._build_ui()

    # -- UI construction -----------------------------------------------

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        frame = ttk.Frame(self.scroll.content)
        frame.pack(fill="both", expand=True, **pad)

        row = 0

        ttk.Label(frame, text="Drum hit", font=("", 11, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1
        self.drop_zone = tk.Label(frame, text="Drag a drum hit here, or click to browse",
                                   relief="groove", width=90, height=3, bg="#f0f0f0", fg="#444")
        self.drop_zone.grid(row=row, column=0, columnspan=2, sticky="ew")
        self.drop_zone.bind("<Button-1>", lambda e: self._browse_sample())
        if HAVE_DND:
            self.drop_zone.drop_target_register(DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self._on_drop)
        row += 1
        ttk.Label(frame, textvariable=self.sample_path).grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        level_frame = ttk.Frame(frame)
        level_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(level_frame, text="Base Level:").pack(side="left")
        ttk.Scale(level_frame, from_=0, to=127, orient="horizontal", length=160,
                  variable=self.base_level, command=self._on_base_level_slider_changed).pack(
            side="left", padx=(8, 4))
        self.base_level_value_label = ttk.Label(level_frame, text=str(self.base_level.get()), width=3)
        self.base_level_value_label.pack(side="left")
        row += 1
        ttk.Label(frame,
                  text="(every pad starts from this level; Volume below jitters around it "
                       "instead of a fixed value, so the whole kit's loudness still follows "
                       "this slider even with Volume variation on.)",
                  wraplength=600, font=("", 8), foreground="#666").grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Vary", font=("", 11, "bold")).grid(row=row, column=0, sticky="w")
        row += 1
        self._build_vary_row(frame, row, "Pitch", self.vary_pitch, self.pitch_intensity)
        row += 1
        self._build_vary_row(frame, row, "Volume", self.vary_volume, self.volume_intensity)
        row += 1
        self._build_vary_row(frame, row, "Envelope (Attack/Decay)", self.vary_envelope,
                              self.envelope_intensity)
        row += 1
        self._build_vary_row(frame, row, "Filter", self.vary_filter, self.filter_intensity)
        row += 1
        ttk.Label(frame,
                  text="(Pitch and Volume preview audibly below. Envelope and Filter are the "
                       "MPC1000's own hardware pad parameters, not baked into the audio -- "
                       "there's nothing to preview in software for those; check them on the "
                       "hardware itself, and note the exact 0-127 scaling hasn't been hardware-"
                       "verified by this app, unlike Output/velocity-range.)",
                  wraplength=600, font=("", 8), foreground="#666").grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        count_frame = ttk.Frame(frame)
        count_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(count_frame, text="Variations:").pack(side="left")
        for count in VARIATION_COUNTS:
            ttk.Radiobutton(count_frame, text=str(count), variable=self.variation_count,
                             value=count, command=self._on_count_changed).pack(side="left", padx=(6, 0))
        ttk.Label(count_frame, text="  Bank:").pack(side="left", padx=(16, 0))
        ttk.OptionMenu(count_frame, self.bank_choice, self.bank_choice.get(),
                       *[chr(65 + i) for i in range(4)]).pack(side="left", padx=(4, 0))
        ttk.Button(count_frame, text="Generate Variations",
                   command=self._on_generate).pack(side="left", padx=(16, 0))
        row += 1

        ttk.Label(frame, text="Pads — click to preview", font=("", 10, "bold")).grid(
            row=row, column=0, sticky="w", pady=(8, 0))
        row += 1
        self.pads_frame = ttk.Frame(frame)
        self.pads_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Label(frame, textvariable=self.variation_details, wraplength=700,
                  font=("TkFixedFont", 9), justify="left").grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(4, 0))
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Checkbutton(frame, text="Convert to mono (downmix stereo samples)",
                         variable=self.force_mono, command=self._on_mono_toggled).grid(
            row=row, column=0, columnspan=2, sticky="w")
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

        ttk.Label(frame, text="Program name").grid(row=row, column=0, sticky="w")
        row += 1
        self.program_entry = ttk.Entry(frame, textvariable=self.program_name, width=40)
        self.program_entry.grid(row=row, column=0, columnspan=2, sticky="w")
        self.program_entry.bind("<KeyRelease>", lambda e: setattr(self, "_auto_name_dirty", True))
        row += 1

        ttk.Label(frame, text="Output folder").grid(row=row, column=0, sticky="w")
        row += 1
        out_frame = ttk.Frame(frame)
        out_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Entry(out_frame, textvariable=self.output_dir, width=40).pack(side="left")
        ttk.Button(out_frame, text="Browse…", command=self._browse_output).pack(side="left", padx=(6, 0))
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

        ttk.Label(frame, textvariable=self.status_text, wraplength=700).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(4, 0))

        self._rebuild_pad_grid()

    def _build_vary_row(self, parent, row, label, enabled_var, intensity_var):
        row_frame = ttk.Frame(parent)
        row_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(row_frame, text=label, variable=enabled_var, width=22).pack(side="left")
        ttk.Label(row_frame, text="Intensity:").pack(side="left", padx=(8, 0))
        ttk.Scale(row_frame, from_=0, to=100, orient="horizontal", length=140,
                  variable=intensity_var).pack(side="left", padx=(4, 0))

    def _rebuild_pad_grid(self):
        """(Re)builds the preview-pad row for however many variations are
        currently selected -- called on construction and whenever the
        variation count changes."""
        for widget in self.pads_frame.winfo_children():
            widget.destroy()
        self.pad_buttons = {}

        count = self.variation_count.get()
        for i in range(count):
            btn = ttk.Button(self.pads_frame, text=f"V{i + 1}", width=6, state="disabled",
                              command=lambda p=i: self._preview_pad(p))
            btn.grid(row=0, column=i, padx=2)
            self.pad_buttons[i] = btn

    # -- Sample loading --------------------------------------------------

    def _sample_tag(self, max_len=10):
        stem = Path(self.sample_path.get()).stem if self.sample_path.get() else ""
        cleaned = "".join(c for c in stem.upper() if c.isalnum())
        return cleaned[:max_len]

    def _update_program_name(self):
        if self._auto_name_dirty:
            return
        sample_tag = self._sample_tag()
        prefix = f"{sample_tag}_" if sample_tag else ""
        self.program_name.set(f"{prefix}DRMVAR")

    def _on_new_sample(self, path):
        self.sample_path.set(path)
        self.variations = None
        self.variation_details.set("Generate Variations to see each pad's values.")
        self._auto_name_dirty = False
        self._update_program_name()
        self._load_audio(path)
        self._update_pad_states()

    def _load_audio(self, path):
        try:
            self._base_audio, _sr = audio.format_for_mpc(path, force_mono=self.force_mono.get())
        except Exception as exc:
            messagebox.showerror("Couldn't load sample", str(exc))
            self._base_audio = None

    def _on_drop(self, event):
        path = event.data.strip("{}")
        self._on_new_sample(path)

    def _browse_sample(self):
        path = filedialog.askopenfilename(
            title="Choose a drum hit",
            filetypes=[("Audio files", "*.wav *.aif *.aiff *.flac"), ("All files", "*.*")],
        )
        if path:
            self._on_new_sample(path)

    def _on_mono_toggled(self):
        if self.sample_path.get():
            self._load_audio(self.sample_path.get())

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

    # -- Variations -------------------------------------------------------

    def _on_count_changed(self):
        self.variations = None
        self._rebuild_pad_grid()
        self._update_pad_states()
        self.variation_details.set("Generate Variations to see each pad's values.")

    def _on_base_level_slider_changed(self, value_str):
        self.base_level.set(round(float(value_str)))
        self.base_level_value_label.config(text=str(self.base_level.get()))

    def _on_generate(self):
        if self._base_audio is None:
            messagebox.showwarning("No sample", "Drag in or browse to a drum hit first.")
            return
        self.variations = build.generate_drum_variations(
            self.variation_count.get(),
            vary_pitch=self.vary_pitch.get(), pitch_intensity=self.pitch_intensity.get(),
            vary_volume=self.vary_volume.get(), volume_intensity=self.volume_intensity.get(),
            vary_envelope=self.vary_envelope.get(), envelope_intensity=self.envelope_intensity.get(),
            vary_filter=self.vary_filter.get(), filter_intensity=self.filter_intensity.get(),
            base_level=self.base_level.get(), rng=random.Random())
        self._update_pad_states()
        self._update_variation_details()
        self.status_text.set(
            "Generated -- click a pad to preview it, or Generate Variations again for a different draw.")

    def _update_pad_states(self):
        has_variations = self.variations is not None and self._base_audio is not None
        for i, btn in self.pad_buttons.items():
            btn.config(state="normal" if has_variations and i < len(self.variations) else "disabled")

    def _update_variation_details(self):
        if not self.variations:
            return
        lines = []
        for i, var in enumerate(self.variations):
            cents = round(var["semitone_shift"] * 100)
            filter_label = "off" if var["filter_type"] == pgm.FILTER_OFF else (
                f"LP freq={var['filter_freq']} res={var['filter_res']}")
            lines.append(
                f"V{i + 1}: pitch {cents:+d}c  level {var['level']}  "
                f"attack {var['attack']} decay {var['decay']}  filter {filter_label}")
        self.variation_details.set("\n".join(lines))

    def _preview_pad(self, i):
        """
        Audibly previews pitch and level, since those are real audio
        properties -- Envelope and Filter are MPC1000 hardware pad
        parameters baked into the exported .PGM, not the audio file, so
        there's nothing for software playback to demonstrate for those.
        """
        if self._base_audio is None or not self.variations or i >= len(self.variations):
            return
        var = self.variations[i]
        pitched = audio.render_pitched(self._base_audio, var["semitone_shift"])
        gain = var["level"] / 100  # 100 is unity/full level, not var["level"]'s own baseline
        self.preview_player.play(pitched * gain, audio.MPC_SAMPLE_RATE)

    # -- Build --------------------------------------------------------------

    def _on_build(self):
        if self._base_audio is None:
            messagebox.showwarning("No sample", "Drag in or browse to a drum hit first.")
            return
        if self.variations is None:
            self._on_generate()
            if self.variations is None:
                return

        program_name = self.program_name.get().strip() or "MPC_DRUMVAR"
        output_dir = Path(self.output_dir.get().strip()) / program_name
        bank_idx = ord(self.bank_choice.get()) - ord("A")
        play_mode = (build.PLAY_MODE_ONE_SHOT if self.play_mode.get() == "one_shot"
                     else build.PLAY_MODE_NOTE_ON)
        output = OUTPUT_VALUE_BY_KEY[self.output_routing.get()]
        sample = self.sample_path.get()
        variations = self.variations
        force_mono = self.force_mono.get()

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Building…")

        thread = threading.Thread(
            target=self._run_build,
            args=(sample, variations, output_dir, program_name, bank_idx, force_mono, play_mode, output),
            daemon=True,
        )
        thread.start()

    def _run_build(self, sample, variations, output_dir, program_name, bank_idx, force_mono,
                    play_mode, output):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            pgm_path = build.build_drum_variation_program(
                sample, variations, output_dir, program_name, bank_idx=bank_idx, progress=progress,
                force_mono=force_mono, play_mode=play_mode, output=output)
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
