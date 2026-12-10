"""Shared tkinterdnd2 import, used by both tabs and the top-level window."""

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAVE_DND = True
except ImportError:
    DND_FILES = None
    TkinterDnD = None
    HAVE_DND = False
