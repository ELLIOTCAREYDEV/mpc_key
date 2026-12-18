"""Acapella Chopper tab: drop in a longer sample, chop it on a waveform view,
and assign the chops to pads starting at pad 1."""

import subprocess
import sys
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from . import audio, build, pgm, waveform
from .dnd import DND_FILES, HAVE_DND
from .playback import Player
from .scrollable import ScrollableFrame
from .tab_key_mapper import DEFAULT_OUTPUT_DIR, OUTPUT_VALUE_BY_KEY, build_output_picker

CANVAS_WIDTH = 760  # visible width; the scrollable (zoomed) width can exceed this
CANVAS_HEIGHT = 160
PLAYHEAD_POLL_MS = 50
ZOOM_FACTOR = 1.5
MAX_ZOOM = 50.0


class ChopTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)

        self.sample_path = tk.StringVar()
        self.force_mono = tk.BooleanVar(value=False)
        self.play_mode = tk.StringVar(value="one_shot")
        self.output_routing = tk.StringVar(value="stereo")
        self.level = tk.IntVar(value=build.DEFAULT_LEVEL)
        self.source_bpm = tk.StringVar(value="")
        self.target_bpm = tk.StringVar(value="")
        self.transient_sensitivity = tk.DoubleVar(value=0.5)
        self.random_chop_count = tk.IntVar(value=8)
        self.shuffle_pad_order = tk.BooleanVar(value=False)
        self.program_name = tk.StringVar(value="CHOP")
        self.output_dir = tk.StringVar(value=str(DEFAULT_OUTPUT_DIR))
        self.chop_count_text = tk.StringVar(value="0 chops")
        self.status_text = tk.StringVar(value="Drop in an acapella, click the waveform to add chop points.")

        self._base_audio = None  # formatted via audio.format_for_mpc, before any time-stretch
        self.audio_data = None  # _base_audio, optionally time-stretched -- what gets chopped/played
        self.markers = []  # sorted list of fractions (0..1), valid across any length change
        self.zoom_level = 1.0  # 1.0 = whole file fits in CANVAS_WIDTH
        self.player = Player()
        self._playhead_job = None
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

        ttk.Label(frame, text="Acapella", font=("", 11, "bold")).grid(row=row, column=0, sticky="w")
        row += 1
        self.drop_zone = tk.Label(frame, text="Drag an audio file here, or click to browse",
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

        ttk.Label(frame, text="Waveform — click to add/remove a chop point",
                  font=("", 11, "bold")).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        self.canvas = tk.Canvas(frame, width=CANVAS_WIDTH, height=CANVAS_HEIGHT, bg="#111111",
                                 highlightthickness=0)
        self.canvas.grid(row=row, column=0, sticky="w")
        self.canvas.bind("<Button-1>", self._on_canvas_click)

        pads_frame = ttk.Frame(frame)
        pads_frame.grid(row=row, column=1, padx=(8, 0), sticky="n")
        ttk.Label(pads_frame, text="Chop pads — click to hear").pack(anchor="w")
        banks = ttk.Notebook(pads_frame)
        banks.pack()
        for bank_idx in range(4):
            grid_frame = ttk.Frame(banks)
            banks.add(grid_frame, text=chr(65 + bank_idx))
            for r in range(4):
                for c in range(4):
                    pad_idx = bank_idx * 16 + r * 4 + c
                    button = ttk.Button(grid_frame, text="–", width=4, state="disabled",
                                        command=lambda p=pad_idx: self._preview_pad(p))
                    button.grid(row=r, column=c, padx=1, pady=1)
                    self.pad_buttons[pad_idx] = button
        row += 1

        self.h_scroll = ttk.Scrollbar(frame, orient="horizontal", command=self.canvas.xview)
        self.canvas.config(xscrollcommand=self.h_scroll.set)
        self.h_scroll.grid(row=row, column=0, columnspan=2, sticky="ew")
        row += 1

        controls_frame = ttk.Frame(frame)
        controls_frame.grid(row=row, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Button(controls_frame, text="Play", command=self._on_play).pack(side="left")
        ttk.Button(controls_frame, text="Stop", command=self._on_stop).pack(side="left", padx=(6, 0))
        ttk.Button(controls_frame, text="Clear Markers", command=self._on_clear_markers).pack(
            side="left", padx=(6, 0))
        ttk.Button(controls_frame, text="Zoom In", command=self._on_zoom_in).pack(side="left", padx=(16, 0))
        ttk.Button(controls_frame, text="Zoom Out", command=self._on_zoom_out).pack(side="left", padx=(6, 0))
        ttk.Button(controls_frame, text="Reset Zoom", command=self._on_zoom_reset).pack(
            side="left", padx=(6, 0))
        ttk.Label(controls_frame, textvariable=self.chop_count_text).pack(side="left", padx=(16, 0))
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Auto-chop", font=("", 11, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1
        auto_chop_frame = ttk.Frame(frame)
        auto_chop_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Button(auto_chop_frame, text="Detect Transients",
                   command=self._on_detect_transients).pack(side="left")
        ttk.Label(auto_chop_frame, text="Sensitivity:").pack(side="left", padx=(10, 0))
        ttk.Scale(auto_chop_frame, from_=0.0, to=1.0, orient="horizontal", length=100,
                  variable=self.transient_sensitivity).pack(side="left", padx=(4, 0))
        row += 1
        ttk.Label(frame,
                  text="(replaces current markers with detected onsets -- lower sensitivity "
                       "catches more, including false positives; always double-check by ear.)",
                  wraplength=CANVAS_WIDTH).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Label(frame, text="Fun random options", font=("", 11, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        row += 1
        random_frame = ttk.Frame(frame)
        random_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Button(random_frame, text="Random Chops",
                   command=self._on_random_chops).pack(side="left")
        ttk.Label(random_frame, text="into").pack(side="left", padx=(8, 0))
        ttk.Spinbox(random_frame, from_=2, to=pgm.PAD_COUNT, width=4,
                    textvariable=self.random_chop_count).pack(side="left", padx=(4, 0))
        ttk.Label(random_frame, text="piece(s)").pack(side="left", padx=(4, 10))
        ttk.Checkbutton(random_frame, text="Shuffle pad order at build time",
                         variable=self.shuffle_pad_order).pack(side="left")
        row += 1
        ttk.Label(frame,
                  text="(Random Chops ignores the waveform and scatters that many markers for "
                       "an instant glitch chop -- click again for a different cut. Shuffle pad "
                       "order keeps the same chops but randomizes which pad plays which one.)",
                  wraplength=CANVAS_WIDTH).grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1

        ttk.Separator(frame).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
        row += 1

        ttk.Label(frame, text="Time-stretch to BPM", font=("", 11, "bold")).grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1
        bpm_frame = ttk.Frame(frame)
        bpm_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(bpm_frame, text="Source BPM:").pack(side="left")
        ttk.Entry(bpm_frame, textvariable=self.source_bpm, width=6).pack(side="left", padx=(4, 4))
        self.detect_bpm_button = ttk.Button(bpm_frame, text="Detect", command=self._on_detect_bpm)
        self.detect_bpm_button.pack(side="left", padx=(0, 10))
        ttk.Label(bpm_frame, text="Target BPM:").pack(side="left")
        ttk.Entry(bpm_frame, textvariable=self.target_bpm, width=6).pack(side="left", padx=(4, 10))
        self.stretch_button = ttk.Button(bpm_frame, text="Apply Stretch", command=self._on_apply_stretch)
        self.stretch_button.pack(side="left")
        row += 1
        ttk.Label(frame, text="(pitch-preserving; leave both blank for no stretch. Detect is a rough "
                               "estimate -- a cappellas with no steady pulse can easily fool it, "
                               "including by exactly half/double -- always check it.)",
                  wraplength=CANVAS_WIDTH).grid(
            row=row, column=0, columnspan=2, sticky="w")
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

        level_frame = ttk.Frame(frame)
        level_frame.grid(row=row, column=0, columnspan=2, sticky="w")
        ttk.Label(level_frame, text="Level:").pack(side="left")
        ttk.Scale(level_frame, from_=0, to=127, orient="horizontal", length=160,
                  variable=self.level, command=self._on_level_slider_changed).pack(
            side="left", padx=(8, 4))
        self.level_value_label = ttk.Label(level_frame, text=str(self.level.get()), width=3)
        self.level_value_label.pack(side="left")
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

        self.build_button = ttk.Button(frame, text="Chop && Assign", command=self._on_build)
        self.build_button.grid(row=row, column=0, sticky="w")
        self.open_folder_button = ttk.Button(frame, text="Open Folder…",
                                              command=self._open_output_folder, state="disabled")
        self.open_folder_button.grid(row=row, column=1, sticky="w")
        row += 1

        self.progress = ttk.Progressbar(frame, length=CANVAS_WIDTH, mode="determinate")
        self.progress.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        row += 1

        ttk.Label(frame, textvariable=self.status_text, wraplength=CANVAS_WIDTH).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(4, 0))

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
        self.program_name.set(f"{prefix}CHOP")

    def _load_audio(self, path):
        try:
            self._base_audio, _sr = audio.format_for_mpc(path, force_mono=self.force_mono.get())
        except Exception as exc:
            messagebox.showerror("Couldn't load sample", str(exc))
            self._base_audio = None
            self.audio_data = None
            self._redraw()
            self._update_chop_count()
            return
        self._recompute_audio_data()

    def _on_new_sample(self, path):
        self._on_stop()
        self.sample_path.set(path)
        self.markers = []
        self.zoom_level = 1.0
        self.source_bpm.set("")
        self.target_bpm.set("")
        self._auto_name_dirty = False
        self._update_program_name()
        self._load_audio(path)

    def _on_drop(self, event):
        path = event.data.strip("{}")
        self._on_new_sample(path)

    def _browse_sample(self):
        path = filedialog.askopenfilename(
            title="Choose an acapella",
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

    # -- BPM time-stretch ---------------------------------------------------

    def _parse_bpm_factor(self):
        """
        Returns (factor, error_message). factor is None (no error) if either
        field is blank -- that means "no stretch", not a mistake.
        """
        source_text = self.source_bpm.get().strip()
        target_text = self.target_bpm.get().strip()
        if not source_text and not target_text:
            return None, None
        try:
            source = float(source_text)
            target = float(target_text)
            if source <= 0 or target <= 0:
                raise ValueError
        except ValueError:
            return None, "Enter positive numbers for both BPM fields (or leave both blank)."
        return audio.bpm_stretch_factor(source, target), None

    def _on_apply_stretch(self):
        if self._base_audio is None:
            messagebox.showwarning("No sample", "Drag in or browse to an acapella first.")
            return
        _factor, error = self._parse_bpm_factor()
        if error:
            messagebox.showerror("Bad BPM", error)
            return
        self._recompute_audio_data()

    def _on_detect_bpm(self):
        if self._base_audio is None:
            messagebox.showwarning("No sample", "Drag in or browse to an acapella first.")
            return
        self.detect_bpm_button.config(state="disabled")
        self.status_text.set("Detecting BPM…")
        base_audio = self._base_audio
        thread = threading.Thread(target=self._run_detect_bpm, args=(base_audio,), daemon=True)
        thread.start()

    def _run_detect_bpm(self, base_audio):
        bpm = audio.detect_bpm(base_audio)
        self.after(0, lambda: self._on_detect_bpm_done(bpm))

    def _on_detect_bpm_done(self, bpm):
        self.detect_bpm_button.config(state="normal")
        if bpm is None:
            self.status_text.set("Couldn't detect a BPM for this sample — try entering it manually.")
            return
        self.source_bpm.set(f"{bpm:.1f}")
        self.status_text.set(f"Detected ~{bpm:.1f} BPM — a rough estimate, double-check it.")

    def _recompute_audio_data(self):
        """
        Rebuilds self.audio_data from self._base_audio, applying the current
        BPM fields if both are set and valid. Used after loading a sample,
        toggling mono, and clicking Apply Stretch, so all three stay in sync
        with whatever stretch is currently configured.
        """
        factor, error = self._parse_bpm_factor()
        if error or factor is None:
            self.audio_data = self._base_audio
            self._redraw()
            self._update_chop_count()
            if not error:
                self.status_text.set("Ready.")
            return

        self.stretch_button.config(state="disabled")
        self.status_text.set("Stretching… (this can take a few seconds for longer files)")
        base_audio = self._base_audio
        thread = threading.Thread(target=self._run_stretch, args=(base_audio, factor), daemon=True)
        thread.start()

    def _run_stretch(self, base_audio, factor):
        stretched = audio.time_stretch(base_audio, factor)
        self.after(0, lambda: self._on_stretch_done(stretched))

    def _on_stretch_done(self, stretched):
        self.audio_data = stretched
        self._redraw()
        self._update_chop_count()
        self.stretch_button.config(state="normal")
        self.status_text.set("Stretch applied.")

    # -- Waveform / markers / zoom -----------------------------------------

    def _total_width(self):
        return max(CANVAS_WIDTH, int(CANVAS_WIDTH * self.zoom_level))

    def _redraw(self):
        self.canvas.delete("all")
        total_width = self._total_width()
        self.canvas.config(scrollregion=(0, 0, total_width, CANVAS_HEIGHT))
        if self.audio_data is not None:
            waveform.draw_waveform(self.canvas, self.audio_data, total_width, CANVAS_HEIGHT)
        waveform.draw_markers(self.canvas, self.markers, total_width, CANVAS_HEIGHT)
        if self.audio_data is not None:
            ranges = waveform.chop_boundaries(self.markers, self.audio_data.shape[0])
            waveform.draw_chop_labels(self.canvas, ranges[:pgm.PAD_COUNT],
                                      self.audio_data.shape[0], total_width)

    def _update_chop_count(self):
        ranges = (waveform.chop_boundaries(self.markers, self.audio_data.shape[0])
                  if self.audio_data is not None else [])
        suffix = " (only first 64 will be assigned)" if len(ranges) > pgm.PAD_COUNT else ""
        self.chop_count_text.set(f"{len(ranges)} chops{suffix}")
        for pad_idx, button in self.pad_buttons.items():
            assigned = pad_idx < len(ranges)
            button.config(text=str(pad_idx + 1) if assigned else "–",
                          state="normal" if assigned else "disabled")

    def _on_canvas_click(self, event):
        if self.audio_data is None:
            return
        total_width = self._total_width()
        logical_x = self.canvas.canvasx(event.x)
        fraction = max(0.0, min(1.0, logical_x / total_width))
        self.markers = waveform.toggle_marker(self.markers, fraction, total_width)
        self._redraw()
        self._update_chop_count()

    def _on_clear_markers(self):
        self.markers = []
        self._redraw()
        self._update_chop_count()

    def _on_detect_transients(self):
        if self.audio_data is None:
            messagebox.showwarning("No sample", "Drag in or browse to an acapella first.")
            return
        self.markers = audio.detect_transients(
            self.audio_data, sensitivity=self.transient_sensitivity.get())
        self._redraw()
        self._update_chop_count()
        if self.markers:
            self.status_text.set(
                f"Found {len(self.markers)} transient(s) -- adjust Sensitivity and run again, "
                "or fine-tune by clicking the waveform.")
        else:
            self.status_text.set("No clear transients found -- try lowering Sensitivity.")

    def _on_random_chops(self):
        if self.audio_data is None:
            messagebox.showwarning("No sample", "Drag in or browse to an acapella first.")
            return
        count = max(2, self.random_chop_count.get())
        self.markers = waveform.random_markers(count - 1)
        self._redraw()
        self._update_chop_count()
        self.status_text.set(
            f"Randomly chopped into {len(self.markers) + 1} piece(s) -- "
            "click Random Chops again for a different cut.")

    def _set_zoom(self, new_zoom):
        new_zoom = max(1.0, min(MAX_ZOOM, new_zoom))
        if new_zoom == self.zoom_level:
            return
        old_total = self._total_width()
        center_frac = (self.canvas.canvasx(0) + CANVAS_WIDTH / 2) / old_total
        self.zoom_level = new_zoom
        self._redraw()
        new_total = self._total_width()
        new_left_frac = max(0.0, min(1.0, center_frac - (CANVAS_WIDTH / 2) / new_total))
        self.canvas.xview_moveto(new_left_frac)

    def _on_zoom_in(self):
        self._set_zoom(self.zoom_level * ZOOM_FACTOR)

    def _on_zoom_out(self):
        self._set_zoom(self.zoom_level / ZOOM_FACTOR)

    def _on_zoom_reset(self):
        self._set_zoom(1.0)
        self.canvas.xview_moveto(0.0)

    def _on_level_slider_changed(self, value_str):
        self.level.set(round(float(value_str)))
        self.level_value_label.config(text=str(self.level.get()))

    # -- Playback ---------------------------------------------------------

    def _on_play(self):
        if self.audio_data is None:
            return
        self._on_stop()
        self.player.play(self.audio_data)
        self._poll_playhead()

    def _on_stop(self):
        if self._playhead_job is not None:
            self.after_cancel(self._playhead_job)
            self._playhead_job = None
        self.player.stop()
        self.canvas.delete("playhead")

    def _preview_pad(self, pad_idx):
        if self.audio_data is None or not 0 <= pad_idx < pgm.PAD_COUNT:
            return
        ranges = waveform.chop_boundaries(self.markers, self.audio_data.shape[0])
        if pad_idx >= len(ranges):
            return
        start, end = ranges[pad_idx]
        self._on_stop()
        segment = audio.trim_silence(self.audio_data[start:end])
        self.player.play(segment * (self.level.get() / 100))

    def _poll_playhead(self):
        self._playhead_job = None
        if not self.player.is_playing():
            self.canvas.delete("playhead")
            return
        fraction = self.player.elapsed_seconds() / self.player.duration_seconds()
        waveform.draw_playhead(self.canvas, fraction, self._total_width(), CANVAS_HEIGHT)
        self._playhead_job = self.after(PLAYHEAD_POLL_MS, self._poll_playhead)

    # -- Build --------------------------------------------------------------

    def _on_build(self):
        if self.audio_data is None:
            messagebox.showwarning("No sample", "Drag in or browse to an acapella first.")
            return

        program_name = self.program_name.get().strip() or "MPC_CHOP"
        output_dir = Path(self.output_dir.get().strip()) / program_name
        play_mode = (build.PLAY_MODE_ONE_SHOT if self.play_mode.get() == "one_shot"
                     else build.PLAY_MODE_NOTE_ON)
        output = OUTPUT_VALUE_BY_KEY[self.output_routing.get()]
        audio_data = self.audio_data
        markers = list(self.markers)
        sample_name = self._sample_tag() or "CHOP"
        shuffle_pads = self.shuffle_pad_order.get()
        level = self.level.get()

        self.build_button.config(state="disabled")
        self.open_folder_button.config(state="disabled")
        self.progress.config(value=0)
        self.status_text.set("Chopping…")

        thread = threading.Thread(
            target=self._run_build,
            args=(audio_data, markers, output_dir, program_name, play_mode, sample_name, output,
                  shuffle_pads, level),
            daemon=True,
        )
        thread.start()

    def _run_build(self, audio_data, markers, output_dir, program_name, play_mode, sample_name,
                    output, shuffle_pads, level):
        def progress(done, total):
            self.after(0, lambda: self.progress.config(value=100 * done / total))

        try:
            pgm_path, dropped = build.build_chop_program(
                audio_data, markers, output_dir, program_name, progress, play_mode, sample_name,
                output, shuffle_pads=shuffle_pads, level=level)
        except Exception as exc:
            self.after(0, lambda: self._on_build_error(exc))
            return

        self.after(0, lambda: self._on_build_done(pgm_path, dropped))

    def _on_build_done(self, pgm_path, dropped):
        self._last_output_path = pgm_path.parent
        self.build_button.config(state="normal")
        self.open_folder_button.config(state="normal")
        self.progress.config(value=100)
        self.status_text.set(f"Done. Wrote {pgm_path.name} and samples to:\n{pgm_path.parent}")
        if dropped:
            messagebox.showwarning(
                "Some chops dropped",
                f"{dropped} chop(s) past the 64th pad were dropped — only the first 64 were assigned.")

    def _on_build_error(self, exc):
        self.build_button.config(state="normal")
        self.status_text.set("Chop & Assign failed — see error dialog.")
        messagebox.showerror("Chop & Assign failed", str(exc))
