"""Tkinter GUI entry point: a two-tab window (Key Mapper, Acapella Chopper)."""

import tkinter as tk
from tkinter import ttk

from .dnd import HAVE_DND, TkinterDnD
from .tab_chop import ChopTab
from .tab_key_mapper import KeyMapperTab


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("MPC1000 Key Mapper")

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True)

        notebook.add(KeyMapperTab(notebook), text="Key Mapper")
        notebook.add(ChopTab(notebook), text="Acapella Chopper")

        # Size the window to fit whichever tab needs more room (the Chopper
        # tab's waveform + pad grid is wider than the Key Mapper tab) rather
        # than leaving it to Tk's own guess -- a plain resizable(False, False)
        # with no explicit geometry previously left the window too narrow to
        # show the Chopper tab's pad grid, with no way for the user to fix it
        # themselves. Read the size off the root window itself, not the tab
        # frames directly -- the Notebook's own tab-selector strip and
        # borders add on top of whatever the widest tab frame reports, and
        # measuring only the frames previously left that difference cut off
        # at the bottom. minsize (rather than a fixed size) still lets the
        # window grow if the user wants more room, but never shrink below
        # what's needed to see everything.
        root.update_idletasks()
        width = root.winfo_reqwidth()
        height = root.winfo_reqheight()
        root.geometry(f"{width}x{height}")
        root.minsize(width, height)


def main():
    root = TkinterDnD.Tk() if HAVE_DND else tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
