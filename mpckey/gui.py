"""Tkinter GUI entry point: a tabbed window (Key Mapper, Acapella Chopper,
Drum Variator)."""

import tkinter as tk
from tkinter import ttk

from .dnd import HAVE_DND, TkinterDnD
from .tab_chop import ChopTab
from .tab_drum_variator import DrumVariatorTab
from .tab_key_mapper import KeyMapperTab


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("MPC1000 Key Mapper")

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True)

        key_mapper_tab = KeyMapperTab(notebook)
        chop_tab = ChopTab(notebook)
        drum_variator_tab = DrumVariatorTab(notebook)
        notebook.add(key_mapper_tab, text="Key Mapper")
        notebook.add(chop_tab, text="Acapella Chopper")
        notebook.add(drum_variator_tab, text="Drum Variator")

        # Size the window to fit whichever tab needs more room (the Chopper
        # tab's waveform + pad grid is wider than the Key Mapper tab) rather
        # than leaving it to Tk's own guess -- a plain resizable(False, False)
        # with no explicit geometry previously left the window too narrow to
        # show the Chopper tab's pad grid, with no way for the user to fix it
        # themselves.
        #
        # Measured off each tab's own *content* frame (inside its
        # ScrollableFrame, see scrollable.py), not the root window or the
        # tab itself -- a tk.Canvas's requested size does NOT reflect a
        # child embedded via create_window, so with the content now wrapped
        # in one for scrolling, root.winfo_reqwidth/height() would just
        # report the Canvas's own tiny default size instead of the real
        # content size. A rough, hand-picked chrome allowance is added on
        # top for the Notebook's own tab-selector strip/borders -- it
        # doesn't need to be exact, since clamping to the screen below and
        # each tab's own scrollbar both absorb any difference either way.
        root.update_idletasks()
        chrome_w, chrome_h = 40, 60
        content_width = max(key_mapper_tab.scroll.content.winfo_reqwidth(),
                             chop_tab.scroll.content.winfo_reqwidth(),
                             drum_variator_tab.scroll.content.winfo_reqwidth())
        content_height = max(key_mapper_tab.scroll.content.winfo_reqheight(),
                              chop_tab.scroll.content.winfo_reqheight(),
                              drum_variator_tab.scroll.content.winfo_reqheight())

        screen_margin_w = 40
        screen_margin_h = 80  # room for the OS menu bar / dock / taskbar
        width = min(content_width + chrome_w, root.winfo_screenwidth() - screen_margin_w)
        height = min(content_height + chrome_h, root.winfo_screenheight() - screen_margin_h)
        root.geometry(f"{width}x{height}")
        root.minsize(min(width, 700), min(height, 400))


def main():
    root = TkinterDnD.Tk() if HAVE_DND else tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
