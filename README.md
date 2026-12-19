# MPC1000 Key Mapper

Four tools in one window for building Akai MPC1000 programs: drop in one
sample, pick a key, and get back a folder with pitched `.WAV` samples plus a
`.PGM` program (**Key Mapper** tab); drop in a longer acapella, chop it up on
a waveform view, and assign the chops to pads (**Acapella Chopper** tab);
drop in one drum hit and spread slightly randomized takes across a bank's
pads for round-robin realism (**Drum Variator** tab); or drag in a whole
kit's worth of samples at once and have them auto-grouped by instrument
onto banks (**Drum Kit Builder** tab). All four produce a folder ready to
load straight onto an MPC1000.

## Setup

```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

`tkinterdnd2` enables drag-and-drop onto the drop zone; if it's not
installed the app still works fully via the "click to browse" fallback.

## Running tests

```
pip install -r requirements-test.txt
pytest
```

Covers the pure-logic modules (`pgm`, `theory`, `waveform`, `audio`,
`build`) — the `.PGM` binary layout, music theory, chop-boundary math,
time-stretch/BPM detection, and the end-to-end build functions. The GUI
tabs themselves aren't covered (low value relative to the effort of driving
real widgets in a test). Runs automatically in CI on every push and PR —
see `.github/workflows/tests.yml`.

## Packaging as a standalone app

```
./scripts/build_macos_app.sh
open "dist/MPC1000 Key Mapper.app"
```

Builds a double-clickable `.app` via PyInstaller, with a custom icon
(`packaging/AppIcon.icns` — regenerate it with `python3 scripts/generate_icon.py`
after `pip install pillow`, if the design ever changes). GitHub Actions runs the
same script whenever a merge lands on `main` and attaches the built `.app`
(zipped) as a downloadable artifact on the workflow run — see
`.github/workflows/build-macos-app.yml`.

The app is unsigned, so on first launch macOS Gatekeeper will block a plain
double-click (especially for a copy downloaded from a CI artifact, which gets
a quarantine flag) — right-click the `.app` and choose Open once, or allow it
via System Settings > Privacy & Security.

## Modes

- **Full scale (64 pads)** — the dropped sample is pitched to every note of
  the chosen scale, spread across every octave the 64-pad grid (4 banks x 16
  pads) can hold, centered near the sample's assumed root pitch for the best
  audio quality. All 7 church modes are selectable: Major (Ionian), Dorian,
  Phrygian, Lydian, Mixolydian, Minor (Aeolian), and Locrian.
- **Chord row (4 pads)** — pads 1-4 of bank A become the I-IV-V-vi chords of
  the key, each built by layering the sample at 4 pitches (root, third,
  fifth, octave) with full-velocity overlap so they sound together on one
  hit.
- **Chord row (8 pads)** — pads 1-8 become all 7 diatonic triads plus the
  root chord again an octave up.
- **Custom** — a different sample per bank (A-D), with manual control over
  which pad gets which note. Drop a sample into each bank you want to use,
  then click a pad to select it (it highlights), and click an octave then
  a note in the picker above the pad grid to assign it — either one alone
  immediately (re)assigns and previews the pad, so you can click through
  several notes in a row to audition them before moving to the next pad.
  Click the selected pad again to deselect, or Clear Pad to unassign it.
  Clicking an already-assigned pad jumps the picker to its current octave
  and note, so re-editing it starts from where it already is. Only pads
  you've explicitly assigned end up in the program; picking a note on a pad
  in a bank with no sample dropped in yet warns right away rather than
  silently failing at build time. "Auto-fill Bank"
  skips the 16 clicks entirely: drag its octave slider and hit Fill to
  assign that bank's pads ascending scale notes starting there (e.g.
  starting at octave 2 naturally spans roughly octaves 2 through 4 across
  16 pads) — then "Copy notes from Bank X to Bank Y" clones that layout
  onto the other banks (including clearing pads the source bank left
  unassigned), so one auto-fill plus a couple of copies sets up all four.
  Each bank's sample is assumed to sit at the key's root pitch near
  middle C, the same assumption the other modes make — there's no
  per-bank root-note override yet.

  Each assigned pad's own MIDI note (used for external MIDI/sequencer
  triggering) is its pad index, not the musical note you picked — the
  hardware's MIDI-note-to-pad lookup can only hold one pad per note, so if
  the literal musical note were used there, assigning the same note to more
  than one bank (exactly what "Copy notes" is for) would leave only one of
  them reachable via MIDI. The musical note you picked still determines
  each pad's pitch; it just isn't also the pad's MIDI trigger note.
- **MIDI Note Map** — no sample needed at all: every ascending note of the
  chosen key/scale goes straight into all 64 pads' MIDI note field, nothing
  else. For using the pad grid purely as a scale-constrained MIDI
  controller to trigger an external synth over MIDI out — hit a pad, it
  sends the right note, with no wrong-note risk since only scale tones are
  ever mapped. The output folder has just the `.PGM`, no `.WAV` files.
  "Sample's root note" still applies here too, repurposed as which note
  the 64-pad window is centered on rather than a sample's pitch.
- **MIDI Chord Map** — the chord equivalent of MIDI Note Map: also no
  sample, but instead of one scale note per pad, each diatonic chord's
  4 notes (root/third/fifth/octave-root) are spread across one row of 4
  adjacent pads. A single pad can only ever send one MIDI note per hit —
  unlike the sample-based Chord row modes, which layer 4 pitched samples
  on one pad, there's no equivalent trick for pure MIDI-out — so press a
  whole row together, like playing a chord on a piano, to send the chord
  to an external synth.   The 4- and 8-chord options pick the same I-IV-V-vi or all-7-
  diatonic-plus-octave chord sets as the sample-based Chord row modes
  (16 or 32 pads used in total). The 16-chord option uses all 64 pads:
  banks A and B contain the 8 triads (root, third, fifth, octave root),
  and banks C and D contain the same degrees as seventh chords (root,
  third, fifth, diatonic seventh). In each pair of banks the chords run
  through degrees I–VII followed by I an octave up, one row per chord.
  Choose a lower root note if the 16-chord option would exceed MIDI note
  127. Repeated notes across chords share the MPC's single MIDI-input
  reverse lookup entry, although each pad still sends its own note.

By default the sample's own root pitch is assumed to match the key (at the
octave nearest middle C) — override it under "Sample's root note" if your
stab was recorded at a different pitch (Custom mode excepted, per above).

**Pad preview** (Scale/Chord/MIDI Note Map/MIDI Chord Map) shows a read-only
64-pad grid — click any active pad to hear exactly what it would sound like
without running a full Build first: a single pitched hit in Scale mode, or
all 4 chord layers mixed together in Chord mode. Grayed-out pads aren't
part of that mode's layout (e.g. only the first 4 or 8 in Chord mode); the
whole grid stays disabled until a sample is loaded, except in the two MIDI
modes, where there's never any audio to preview — MIDI Chord Map still
labels each of a chord's 4 pads with its own note, just grayed out. Custom
mode keeps its own editable grid instead — picking a note there plays it
immediately, and clicking an already-assigned pad again re-plays its
current note without changing it.

Both tabs let you set each pad's **Output** routing: the main Stereo bus,
a pair (1-2 or 3-4), or one individual mono output (Channel 1-4) — the
single-channel options are meant for a mono sample (naturally mono, or via
"Convert to mono"); routing a stereo sample to a single channel will just
play whatever that file's own channel is.

Both tabs also have a **Level** slider (0-127, defaulting to 70 — 100 is
unity/full, so 70 starts a bit below that rather than maxed out) setting
every written pad's volume; Pad preview reflects whatever it's currently
set to.

## Acapella Chopper

Drop in a longer acapella (or any longer one-shot source), then click
directly on the waveform to add a chop point — click again near an existing
one to remove it. Play/Stop plays the whole file with a moving playhead so
you can find phrase boundaries by ear; Zoom In/Out plus the scrollbar below
the waveform let you get precise on longer files. Chops are assigned to pads
starting at pad 1 (continuing into further banks, up to 64 — any beyond
that are dropped with a warning). The numbered waveform sections match the
live pad preview: switch banks using the tabs, click an enabled pad to hear
its chop, or Stop to stop playback. Narrow sections show their number when
zoomed in. Each chop is trimmed of leading/trailing silence to keep file
sizes down, using the same mono, One Shot/Note On, Output, and Level
choices as the Key Mapper tab. There's no pitch-shifting here — each chop
plays at its original pitch.

**Detect Transients** auto-places chop markers for you, replacing whatever's
there — an onset-detection pass (energy-flux novelty peak-picking, the same
approach behind BPM detection below) rather than a steady beat grid, so it
follows wherever the actual hits/consonants/phrase starts are. The
Sensitivity slider trades missed transients for false positives: lower
catches more (including false ones on busy/noisy material), higher keeps
only the most obvious hits. Always double-check by ear and nudge markers by
hand afterward if needed — this is a starting point, not a guarantee.

**Fun random options** — **Random Chops** ignores the waveform entirely and
scatters that many markers at random (evenly spaced apart so no sliver is
too thin) for an instant glitch chop; click it again for a different cut
each time. **Shuffle pad order at build time** keeps your actual chops
exactly as cut, just randomizes which pad plays which one — a quick way to
turn a straightforward chop into a happy-accident remix/performance layout
without touching the waveform at all.

**Time-stretch to BPM** changes the tempo of the whole acapella (before
chopping) without affecting pitch — a proper WSOLA time-stretch, not the
"speed up and it gets higher-pitched" trick used elsewhere in this app.
Enter the acapella's own BPM and the BPM you want it stretched to, then
click Apply Stretch; leave either field blank for no stretch. This can take
a few seconds on longer files since it runs a real analysis/resynthesis
pass rather than a simple resample.

**Detect** next to Source BPM fills it in automatically from the loaded
acapella — an onset-novelty + autocorrelation estimate (not a proper beat
tracker), tuned for vocals specifically: it pre-emphasizes higher
frequencies to catch consonant/breath onsets that sustained vowels would
otherwise drown out, and biases toward a faster tempo when the evidence
supports it, to avoid the classic "exactly half-speed" mistake plain
autocorrelation tends to make on anything without a drum track's sharp,
regular transients. Still just a starting point, not a guarantee — a
cappellas have no steady pulse to lock onto, so always sanity-check the
number before stretching.

## Drum Variator

Drop in one drum hit, set a **Base Level** (0-127, defaults to 70) every
pad starts from, check off which of **Pitch**, **Volume**, **Envelope**
(Attack/Decay), and **Filter** to randomize and how far (each has its own
0-100 Intensity slider), pick how many variations (2/4/6/8) and which bank,
then **Generate Variations**. Volume's jitter is centered on Base Level
rather than a fixed value, so the whole kit's loudness still follows that
slider even with Volume variation on. Click a pad to preview it, or Generate
Variations again for a different random draw — nothing is exported until
Build. This is the classic drum-machine "humanizing" trick: hitting a
slightly different take each repeat instead of the exact same sample every
time, for hardware like the MPC1000 that has no built-in round-robin engine
of its own — program a beat alternating between the bank's pads (by hand,
or via MIDI) rather than hitting the same pad every time.

Pitch and Volume are real audio/PGM properties the preview can actually
demonstrate: pitch is baked into the rendered WAV (same resampling approach
as every other mode here), and volume uses the pad's own `level` byte,
already a normal, hardware-confirmed part of this format. **Envelope and
Filter are different** — they write directly to the MPC1000's own per-pad
hardware envelope (Attack/Decay) and Filter 1 (Type/Freq/Resonance) bytes,
which is *not* baked into the audio, so there's nothing for the in-app
preview to play for those. The byte offsets come from the documented PGM
spec and line up with this app's own independently hardware-confirmed
Output byte, but the exact 0-127-to-perceived-effect scaling (e.g. whether
a higher Filter Freq is brighter or darker) has not itself been verified on
real hardware the way velocity-range and Output were earlier — treat any
audible effect as a starting point to dial in by ear, not a guaranteed-
correct mapping.

## Drum Kit Builder

Drag in your whole kit's worth of samples at once (or click to browse and
multi-select) — they're automatically grouped by instrument family from
their filename (kick, snare, hihat, tom, cymbal, percussion, or a catch-all
"other") and packed into banks, largest groups first, so a kit's kicks all
land in one bank, its snares in another, and so on, rather than scattering
by drop order. Open and closed hihats are deliberately treated as the same
family — 8 closed-hat + 8 open-hat samples become one 16-sample "hihat"
group in one bank, not two separate 8-sample groups. If there are more than
4 distinct families, the smaller ones merge together into whatever banks
have room left; a single family bigger than 16 samples gets capped, with
the excess reported as not fitting. Drag in more samples any time to add to
the kit (re-grouping everything from scratch), or Clear Kit to start over.

**Play mode**, **Output**, **Convert to mono**, and **Level** (0-127,
defaults to 70) can each be set per bank (the default for every pad in it)
or per individual pad — click an assigned pad to select it, then "Override
this pad's settings" to give just that one pad its own values regardless of
what the bank default is or later becomes; an overridden pad shows a small
`*` under its name. Every sample (whatever
its original sample rate, bit depth, or channel count) is run through the
same formatting this app uses everywhere else, so an arbitrarily-sourced
kit still comes out MPC1000-ready. No pitch-shifting and no musical key
here either — each sample plays at its own natural pitch, like a chop.

## Notes

- Input: WAV, AIFF, or FLAC. MP3 is not supported directly (no bundled
  decoder) — convert to WAV first if needed.
- Output is always 44.1kHz / 16-bit PCM WAV, mono or stereo, matching what
  the MPC1000 expects.
- Pitch-shifting resamples the audio (classic sampler behavior: pitch and
  length change together), so every pad's sample plays back at the
  program's stored tuning of 0 — no reliance on the MPC's own tuning
  parameter or its +/-36 semitone ceiling.
- To load: copy the output folder's contents onto a CF card / USB drive,
  then on the MPC1000 use LOAD > Program and select the `.PGM` file (the
  WAVs must sit alongside it in the same folder).
