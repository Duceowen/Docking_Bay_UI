"""Edit mode for Docking Bay UI.

A small window that opens beside the EDMC main window. It switches the enhanced
commander panel and side by side, brings back hidden add-ons, and resets the
layout. Closing the window any way - Done or the close button - saves the layout.
"""

from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font as tkfont

try:
    from .dbui_settings import choose_picture
    from .dbui_screen import popup_at_pointer, popup_beside, tk_position, work_areas
    from .dbui_windows import raise_owned_window
except ImportError:
    from dbui_settings import choose_picture
    from dbui_screen import popup_at_pointer, popup_beside, tk_position, work_areas
    from dbui_windows import raise_owned_window

TITLE = "Docking Bay UI - Edit layout"
GAP = 12


def _make_taskbar_visible(window):
    """Make an overrideredirect window appear in the taskbar on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        wid = window.winfo_id()
        hwnd = int(wid, 16) if str(wid).startswith("0x") else int(wid)
        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style = (style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    except Exception:
        pass


def _themed_button(parent, text, background, foreground, **kwargs):
    """A button that follows the EDMC theme instead of the system gray."""
    button = tk.Button(parent, text=text, **kwargs)
    if background:
        button.configure(background=background, activebackground=background)
    if foreground:
        button.configure(foreground=foreground, activeforeground=foreground)
    return button


class LayoutEditor:
    """Edit window for Docking Bay UI."""

    def __init__(self, engine):
        self.engine = engine
        self.window = None
        self._hidden_frame = None
        self._switches = {}
        self._panel_options = None
        self._helmet_button = None
        self._listener = None
        self._title_bar = None
        self._drag_x = 0
        self._drag_y = 0
        engine.editor = self
        self.open()

    def open(self):
        engine = self.engine
        root = getattr(engine, "root", None)
        if root is None:
            return

        background = self._color("background")
        foreground = self._color("foreground")

        window = tk.Toplevel(root)
        self.window = window
        window.overrideredirect(True)
        window.protocol("WM_DELETE_WINDOW", self.finish)
        if background:
            window.configure(bg=background)

        # Make window appear in taskbar despite overrideredirect.
        # Changing the Windows style can drop the window behind EDMC, so raise it again after.
        window.after(10, lambda: self._show_in_taskbar())

        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")
        self._bold = bold  # Tk drops a font nobody holds on to

        # Custom themed title bar
        self._title_bar = tk.Frame(window, bg=background or None, relief="flat", bd=0)
        self._title_bar.pack(fill="x", side="top")

        title_label = tk.Label(
            self._title_bar,
            text=TITLE,
            font=bold,
            bg=background or None,
            fg=foreground or None,
            anchor="w",
            padx=8,
            pady=4,
        )
        title_label.pack(side="left", fill="x", expand=True)

        close_btn = tk.Label(
            self._title_bar,
            text="\u2715",
            font=bold,
            bg=background or None,
            fg=foreground or None,
            anchor="center",
            padx=6,
            pady=4,
            cursor="hand2",
        )
        close_btn.pack(side="right")
        close_btn.bind("<Button-1>", lambda _e: self.finish())

        for drag_widget in (title_label, self._title_bar):
            drag_widget.bind("<ButtonPress-1>", self._titlebar_press)
            drag_widget.bind("<B1-Motion>", self._titlebar_motion)

        body = tk.Frame(window, bg=background or None)
        body.pack(fill="both", expand=True, padx=14, pady=(4, 12))

        look = {"bg": background or None, "fg": foreground or None}

        def heading(text, above=12):
            tk.Label(body, text=text, font=bold, anchor="w", **look).pack(fill="x", pady=(above, 2))

        heading("Commander panel", 0)
        self._switch(body, "panel", "Enhanced commander panel", look, self._toggle_panel)
        options = tk.Frame(body, bg=background or None)
        self._panel_options = options
        self._switch(options, "motion", "Animations", look, lambda: self._option("panel_motion", "motion"))
        self._switch(options, "white", "White helmet, like 1984", look, lambda: self._option("panel_white", "white"))
        pictures = tk.Frame(options, bg=background or None)
        pictures.pack(fill="x", pady=(2, 0))
        _themed_button(
            pictures, "Use my own picture", background, foreground, command=self._pick_picture
        ).pack(side="left")
        self._helmet_button = _themed_button(
            pictures, "Back to the helmet", background, foreground, command=self._use_helmet
        )

        heading("Window")
        self._switch(body, "sides", "Side by side", look, self._toggle_sides)

        heading("Add-ons")
        tk.Label(
            body,
            text="Drag a bar to move an add-on.\nClick the eye on its bar to hide it.",
            justify="left",
            anchor="w",
            **look,
        ).pack(fill="x")
        self._hidden_frame = tk.Frame(body, bg=background or None)
        self._hidden_frame.pack(fill="x", pady=(6, 0))

        buttons = tk.Frame(body, bg=background or None)
        buttons.pack(fill="x", pady=(16, 0))
        _themed_button(
            buttons, "Reset layout", background, foreground, width=14, command=self._reset
        ).pack(side="left")
        _themed_button(
            buttons, "Done", background, foreground, width=14, command=self.finish
        ).pack(side="right", padx=(24, 0))

        self.refresh_hidden()
        if engine is not None:
            engine._visibility_listener = self.refresh_hidden
            self._listener = self.refresh_hidden
            engine.set_editing(True)

        self._place_beside()
        self.raise_window()

    def raise_window(self):
        """Keep the edit window in front of EDMC and any always-on-top overlay."""
        window = self.window
        root = getattr(self.engine, "root", None)
        if window is None or root is None:
            return
        raise_owned_window(window, root)

    def _show_in_taskbar(self):
        window = self.window
        if window is None:
            return
        _make_taskbar_visible(window)
        self.raise_window()

    def refresh_hidden(self):
        """Match the switches and the hidden add-on boxes to the engine state."""
        self._refresh_switches()
        frame = self._hidden_frame
        if frame is None:
            return
        try:
            if not frame.winfo_exists():
                return
        except tk.TclError:
            return
        for child in list(frame.winfo_children()):
            try:
                child.destroy()
            except tk.TclError:
                pass

        background = self._color("background")
        foreground = self._color("foreground")
        hidden = set(self.engine.hidden_keys()) if self.engine is not None else set()
        blocks = [b for b in getattr(self.engine, "blocks", []) if b.key in hidden]

        if not blocks:
            tk.Frame(frame, bg=background or None, height=1).pack()  # lets the frame shrink again
            return

        tk.Label(
            frame,
            text="Hidden. Click one to bring it back:",
            bg=background or None,
            fg=foreground or None,
            anchor="w",
        ).pack(fill="x")
        boxes = tk.Frame(frame, bg=background or None)
        boxes.pack(fill="x")
        column = 0
        for block in blocks:
            _themed_button(
                boxes,
                block.title,
                background,
                foreground,
                width=14,
                command=lambda key=block.key: self._show(key),
            ).grid(row=column // 2, column=column % 2, sticky="ew", padx=2, pady=2)
            column += 1
        boxes.grid_columnconfigure(0, weight=1)
        boxes.grid_columnconfigure(1, weight=1)

    def _show(self, key):
        if self.engine is not None:
            self.engine.set_visible(key, True)
            self._place_beside()

    def _reset(self):
        if self.engine is not None:
            self.engine.reset()
            self._place_beside()

    def _switch(self, parent, name, text, look, command):
        """A check box in the EDMC theme's colours."""
        value = tk.BooleanVar(parent)
        tk.Checkbutton(
            parent,
            text=text,
            variable=value,
            command=command,
            anchor="w",
            bd=0,
            highlightthickness=0,
            activebackground=look["bg"],
            activeforeground=look["fg"],
            selectcolor=look["bg"],
            **look,
        ).pack(fill="x")
        self._switches[name] = value

    def _toggle_panel(self):
        self.engine.set_panel(self._switches["panel"].get())
        self._refresh_switches()
        self._place_beside()  # the main window just changed size

    def _option(self, option, name):
        self.engine.set_panel_option(option, self._switches[name].get())

    def _pick_picture(self):
        choose_picture(self.engine, self.window)
        self._refresh_switches()

    def _use_helmet(self):
        self.engine.set_panel_option("panel_picture", "")
        self._refresh_switches()

    def _toggle_sides(self):
        self.engine.set_side_by_side(self._switches["sides"].get())
        self._place_beside()

    def _refresh_switches(self):
        state = getattr(self.engine, "state", None)
        if state is None or not self._switches:
            return
        try:
            self._switches["panel"].set(bool(state.get("panel")))
            self._switches["motion"].set(bool(state.get("panel_motion", True)))
            self._switches["white"].set(bool(state.get("panel_white")))
            self._switches["sides"].set(self.engine.is_side_by_side())
            if state.get("panel"):
                self._panel_options.pack(fill="x", padx=(22, 0), after=self._panel_options.master.winfo_children()[1])
            else:
                self._panel_options.pack_forget()
            if state.get("panel_picture"):
                self._helmet_button.pack(side="left", padx=(6, 0))
            else:
                self._helmet_button.pack_forget()
        except tk.TclError:
            pass

    def finish(self):
        """Finished editing, or the title-bar X: save the layout and close."""
        if self.engine is not None:
            try:
                self.engine.save()
            except Exception:
                pass
        self.close()

    def close(self):
        """Close the window. Safe to call more than once."""
        window = self.window
        self.window = None
        self._title_bar = None
        engine = self.engine
        if engine is not None:
            if getattr(engine, "editor", None) is self:
                engine.editor = None
            if getattr(engine, "_visibility_listener", None) is self._listener:
                engine._visibility_listener = None
        self._listener = None
        self._hidden_frame = None
        self._switches = {}
        self._panel_options = None
        self._helmet_button = None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass
        if engine is not None:
            engine.set_editing(False)

    def _place_beside(self):
        """Put the window to the left or right of the main window, on screen."""
        window = self.window
        root = getattr(self.engine, "root", None)
        if window is None or root is None:
            return
        try:
            window.update_idletasks()
            width = max(int(window.winfo_reqwidth()), 240)
            height = max(int(window.winfo_reqheight()), 160)
            mx = int(root.winfo_rootx())
            my = int(root.winfo_rooty())
            mw = int(root.winfo_width())
            mh = int(root.winfo_height())
            monitors = work_areas()
            spot = popup_beside((mx, my, mw, mh), width, height, monitors, gap=GAP)
            if spot is None:
                spot = popup_at_pointer(mx + mw + GAP, my, width, height, monitors)
            if spot is None:
                return
            x, y, _width, _height = spot
            window.geometry(tk_position(x, y))
        except tk.TclError:
            return

    def _titlebar_press(self, event):
        self._drag_x = event.x_root
        self._drag_y = event.y_root

    def _titlebar_motion(self, event):
        window = self.window
        if window is None:
            return
        try:
            dx = event.x_root - self._drag_x
            dy = event.y_root - self._drag_y
            self._drag_x = event.x_root
            self._drag_y = event.y_root
            x = window.winfo_x() + dx
            y = window.winfo_y() + dy
            window.geometry("+%d+%d" % (x, y))
        except tk.TclError:
            pass

    def _color(self, name):
        """A theme color, or an empty string when it cannot be read."""
        try:
            import theme as theme_mod
            current = getattr(theme_mod.theme, "current", None) or {}
            return current.get(name, "")
        except Exception:
            return ""
