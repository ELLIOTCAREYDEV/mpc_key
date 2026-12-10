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
        self.root.resizable(False, False)

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True)

        notebook.add(KeyMapperTab(notebook), text="Key Mapper")
        notebook.add(ChopTab(notebook), text="Acapella Chopper")


def main():
    root = TkinterDnD.Tk() if HAVE_DND else tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
