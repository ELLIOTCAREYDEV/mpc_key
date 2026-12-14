"""
A vertically-scrollable container, for a tab whose content runs taller
than fits on a smaller screen -- without this, anything past the visible
window edge (e.g. the Build button or status line) would be unreachable,
since the window itself is already sized to the largest practical height
and can't grow past the screen.
"""

import sys
import tkinter as tk
from tkinter import ttk


class ScrollableFrame(ttk.Frame):
    """
    Build a tab's actual content into `.content` (an ordinary ttk.Frame)
    instead of packing straight into the tab itself, and the whole thing
    scrolls vertically if it doesn't fit the available height. Only
    vertical scrolling is provided -- width is already sized to fit at
    window-creation time (see gui.py), so only height varies with screen
    size.
    """

    def __init__(self, parent):
        super().__init__(parent)

        self.canvas = tk.Canvas(self, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.content = ttk.Frame(self.canvas)
        self._window = self.canvas.create_window((0, 0), window=self.content, anchor="nw")

        self.content.bind("<Configure>", self._on_content_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self._bind_mousewheel()

    def _on_content_configure(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        # Stretch the content frame to the canvas's own width so widgets
        # using fill="x" / sticky="ew" expand the way they would if packed
        # directly into the tab, rather than staying at their own minimum
        # width inside the canvas.
        self.canvas.itemconfig(self._window, width=event.width)

    def _bind_mousewheel(self):
        # Scoped to while the pointer is actually over the canvas, so one
        # tab's scrolling doesn't steal wheel events meant for a different
        # tab or window. Pausing while the pointer is exactly over an
        # interactive child widget (a button, an entry) is a known,
        # accepted limitation of this approach -- the scrollbar itself
        # always still works there regardless.
        def on_enter(_event):
            if sys.platform == "darwin":
                self.canvas.bind_all("<MouseWheel>", self._on_mousewheel_mac)
            elif sys.platform.startswith("win"):
                self.canvas.bind_all("<MouseWheel>", self._on_mousewheel_windows)
            else:
                self.canvas.bind_all("<Button-4>", self._on_mousewheel_linux)
                self.canvas.bind_all("<Button-5>", self._on_mousewheel_linux)

        def on_leave(_event):
            self.canvas.unbind_all("<MouseWheel>")
            self.canvas.unbind_all("<Button-4>")
            self.canvas.unbind_all("<Button-5>")

        self.canvas.bind("<Enter>", on_enter)
        self.canvas.bind("<Leave>", on_leave)

    def _on_mousewheel_mac(self, event):
        self.canvas.yview_scroll(-1 * event.delta, "units")

    def _on_mousewheel_windows(self, event):
        self.canvas.yview_scroll(-1 * int(event.delta / 120), "units")

    def _on_mousewheel_linux(self, event):
        self.canvas.yview_scroll(-1 if event.num == 4 else 1, "units")
