"""Keep Docking Bay UI windows and dialogs in front of the window that opened them.

Tk does not copy -topmost from a parent onto a child. EDMC's Always on top
setting, and always-on-top windows from other plugins, sit in the topmost
band. A child that is not topmost opens behind those windows. Native
message boxes, file dialogs and color choosers follow their owner, so the
owner has to be in that band while the dialog is open.
"""

from __future__ import annotations

import tkinter as tk
from contextlib import contextmanager


def toplevel_of(widget):
    """The window that owns this widget, or the widget itself."""
    if widget is None:
        return None
    try:
        return widget.winfo_toplevel()
    except (tk.TclError, AttributeError):
        return widget


def window_is_topmost(window) -> bool:
    """True when this window is currently in the always-on-top band."""
    if window is None:
        return False
    try:
        return bool(int(window.attributes("-topmost")))
    except (tk.TclError, TypeError, ValueError):
        return False


def raise_owned_window(window, launcher):
    """Put a Toplevel in front of its launcher and keep it there while it is open.

    The window is made transient to the launcher so Windows treats it as owned.
    It is then lifted after it is mapped, and kept topmost while it is open so
    a topmost launcher or another plugin's overlay cannot cover it.
    """
    owner = toplevel_of(launcher)
    if window is None or owner is None:
        return window
    try:
        if owner.winfo_viewable():
            window.transient(owner)
    except tk.TclError:
        pass

    def _raise(_event=None):
        try:
            if not window.winfo_exists():
                return
            window.attributes("-topmost", True)
            window.lift()
            window.focus_force()
        except tk.TclError:
            pass

    try:
        window.bind("<Map>", _raise, add="+")
        window.after_idle(_raise)
        window.after(50, _raise)
    except tk.TclError:
        pass
    _raise()
    return window


@contextmanager
def front_dialog_parent(launcher):
    """Yield a parent window that native dialogs can open in front of.

    The launcher is lifted and placed in the topmost band for the life of the
    dialog, then restored. That is what lets a file dialog or color chooser
    appear above Always on top and above another plugin's overlay.
    """
    owner = toplevel_of(launcher)
    if owner is not None:
        try:
            owner.update_idletasks()
        except tk.TclError:
            pass
    previous = window_is_topmost(owner)
    try:
        if owner is not None:
            try:
                owner.lift()
                owner.attributes("-topmost", True)
                owner.update_idletasks()
            except tk.TclError:
                pass
        yield owner if owner is not None else launcher
    finally:
        if owner is not None:
            try:
                owner.attributes("-topmost", previous)
                owner.update_idletasks()
            except tk.TclError:
                pass
