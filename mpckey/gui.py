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

        key_mapper_tab = KeyMapperTab(notebook)
        chop_tab = ChopTab(notebook)
        notebook.add(key_mapper_tab, text="Key Mapper")
        notebook.add(chop_tab, text="Acapella Chopper")

        # Size the window to fit whichever tab needs more room (the Chopper
        # tab's waveform + pad grid is wider than the Key Mapper tab) rather
        # than leaving it to Tk's own guess -- a plain resizable(False, False)
        # with no explicit geometry previously left the window too narrow to
        # show the Chopper tab's pad grid, with no way for the user to fix it
        # themselves. minsize (rather than a fixed size) still lets the
        # window grow if the user wants more room, but never shrink below
        # what's needed to see everything.
        root.update_idletasks()
        width = max(key_mapper_tab.winfo_reqwidth(), chop_tab.winfo_reqwidth())
        height = max(key_mapper_tab.winfo_reqheight(), chop_tab.winfo_reqheight())
        root.geometry(f"{width}x{height}")
        root.minsize(width, height)


def main():
    root = TkinterDnD.Tk() if HAVE_DND else tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
