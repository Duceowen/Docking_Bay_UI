"""Docking Bay UI - Layout engine.

Arranges the EDMC main window blocks that this plugin is allowed to move:
the Commander rows, the plugin frames, and the Update and Status rows.
EDMC keeps ownership of the window. Only grid cells change.
"""

from __future__ import annotations

import logging
import os
import sys
import tkinter as tk

try:
    from .dbui_math import (
        CORE_KEY,
        DEFAULT_DARK_HIGHLIGHT,
        DEFAULT_DARK_TEXT,
        FOOTER_KEYS,
        MAX_OPACITY,
        MAX_SLOT,
        MIN_OPACITY,
        PRESET_VERTICAL,
        append_to_side,
        clean_color,
        default_order,
        empty_corner,
        join_footer,
        merge_order,
        migrate_core,
        move_visible_key,
        without_status,
    )
    from .dbui_store import LayoutStore
except ImportError:
    from dbui_math import (
        CORE_KEY,
        DEFAULT_DARK_HIGHLIGHT,
        DEFAULT_DARK_TEXT,
        FOOTER_KEYS,
        MAX_OPACITY,
        MAX_SLOT,
        MIN_OPACITY,
        PRESET_VERTICAL,
        append_to_side,
        clean_color,
        default_order,
        empty_corner,
        join_footer,
        merge_order,
        migrate_core,
        move_visible_key,
        without_status,
    )
    from dbui_store import LayoutStore

logger = logging.getLogger("docking_bay_ui")

_MENU_CHILD_NAMES = {"alternate_menubar", "blank_menubar"}
_GROUP_TITLE = "Commander"
_PAIR_ROWS = (
    ("cmdr", "Cmdr", "cmdr_label", "cmdr"),
    ("ship", "Ship", "ship_label", "ship"),
    ("suit", "Suit", "suit_label", "suit"),
    ("system", "System", "system_label", "system"),
    ("station", "Station", "station_label", "station"),
)
_PADX = 5
# Plugin section open/close slide: about 8 steps at 18 ms, roughly 140 ms.
_FRAME_ANIM_STEPS = 8
_FRAME_ANIM_MS = 18

# A plugin frame no taller than this is one text line: it sorts to the
# bottom of the add-on list, alphabetically.
SHORT_BLOCK_HEIGHT = 40

# A press that travels this far becomes a drag, so a plain click still lands.
DRAG_ARM_PX = 14

EYE = "\U0001F441"

OUTFITTING_ICON = "outfitting.png"
OUTFITTING_ICON_PX = 20
# Empty pixels between the icon and the words "Edit layout".
OUTFITTING_ICON_GAP = 6

# Title of the bar that moves the Edit layout, Update and Status lines together.
_FOOTER_TITLE = "Edit layout + Update"


def _load_outfitting_icon(master, size: int = OUTFITTING_ICON_PX):
    """Load the small Edit layout icon, or None when it is missing or unreadable."""
    try:
        folder = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return None
    path = os.path.join(folder, OUTFITTING_ICON)
    if not os.path.isfile(path):
        return None
    try:
        image = tk.PhotoImage(master=master, file=path)
    except tk.TclError:
        return None
    try:
        width = int(image.width())
        factor = int(round(width / float(size)))
        if factor > 1:
            image = image.subsample(factor, factor)
        # A label has no setting for the space beside its image, so widen the image.
        wide = tk.PhotoImage(
            master=master, width=image.width() + OUTFITTING_ICON_GAP, height=image.height()
        )
        wide.tk.call(wide, "copy", image, "-to", 0, 0)
        image = wide
    except (tk.TclError, ValueError, ZeroDivisionError):
        pass
    return image


def plugin_logger():
    try:
        import EDMCLogging
        return EDMCLogging.get_plugin_logger("Docking Bay UI")
    except Exception:
        return logger


def _journal_folder():
    from config import config
    return config.get_str("journaldir") or config.default_journal_dir


class Block:
    """One movable piece of the main window."""

    def __init__(self, key, title, kind, widgets):
        self.key = key
        self.title = title
        self.kind = kind
        self.widgets = list(widgets)
        self.chrome = None

    def any_alive(self):
        for widget in self.widgets:
            try:
                if widget is not None and widget.winfo_exists():
                    return True
            except tk.TclError:
                continue
        return False

# How often a side checks whether it still needs its width (side by side only).
# Unneeded width goes away after two quiet checks, so within about 10 seconds.
_RELAX_MS = 3000

# Side by side: pixels kept under the shorter side, and the smallest corner to cut off.
_CUT_MARGIN = 6
_CUT_SMALLEST = 16


def _shape_api():
    """The Windows calls that give a window a shape, with 64-bit safe handles."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    gdi32 = ctypes.WinDLL("gdi32")
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
    gdi32.CreateRectRgn.argtypes = [ctypes.c_int] * 4
    gdi32.CreateRectRgn.restype = wintypes.HRGN
    gdi32.CombineRgn.argtypes = [wintypes.HRGN, wintypes.HRGN, wintypes.HRGN, ctypes.c_int]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    return user32, gdi32


class LayoutEngine:
    def __init__(self, plugin_dir):
        self.plugin_dir = os.path.abspath(str(plugin_dir))
        self.store = LayoutStore(plugin_dir)
        self.state = self.store.load()
        self.root = None
        self.host = None
        self.blocks = []
        self.editor = None
        self._app_row = None
        self._own_frame = None
        self._editing = False
        self._update_pick = None
        self._update_row = None
        self._bottom_row = 1
        self._place_job = None
        self._place_retries = 0
        self._reposition_bound = False
        self._height_job = None
        self._height_bound = set()
        self._update_bound = set()
        self._core_bound = set()
        self._started = False
        self._in_layout = False
        self._log = plugin_logger()
        self._visibility_listener = None
        self._suit_row = None
        self._core_rows = {}
        self._drag = None
        self._ghost = None
        self._drop_target = None
        # Side by side: a holder frame with one frame per side. Blocks keep their
        # parent and are only gridded inside a side, so each side stacks on its own.
        self._sides_frame = None
        self._sides = []
        self._side_hints = []
        self._side_widths = [0, 0]
        self._side_needs = [[0, 0], [0, 0]]
        self._relax_job = None
        self._cut = None  # what the window is cut to now: (window id, corner)
        self._grip = None  # EDMC's resize handle, once we have moved it
        self._shape = None
        self._target = None
        self._core_home = None
        self._update_home = None
        self._own_home = None
        self.panel = None  # the enhanced commander panel, once it has been switched on
        self.tracker = None  # reads the journal for that panel
        self._panel_failed = False
        self._on_edit = None

    def load(self):
        self.state = self.store.load()

    def save(self):
        try:
            self.state = self.store.save(self.state)
        except Exception:
            self._log.exception("Docking Bay UI could not save layout")

    def shutdown(self):
        try:
            self.save()
        except Exception:
            self._log.exception("Docking Bay UI could not save on shutdown")
        if self.tracker is not None:
            self.tracker.stop()
            self.tracker = None

    # -- enhanced commander panel ----------------------------------------

    def panel_on(self):
        """True while the panel stands in for the commander and bottom lines."""
        return (
            bool(self.state.get("panel"))
            and CORE_KEY not in (self.state.get("hidden") or [])
            and any(b.kind == "group" for b in self.blocks)
            and self._make_panel()
        )

    def _make_panel(self):
        if self.panel is not None and self._alive(self.panel.widget):
            return True
        if self._panel_failed or not self._alive(self.host):
            return False
        try:
            try:
                from .dbui_journal import Follower
                from .dbui_panel import CommanderPanel
            except ImportError:
                from dbui_journal import Follower
                from dbui_panel import CommanderPanel
            self.panel = CommanderPanel(self, self.host, self._toggle_edit)
            if self.tracker is None:
                self.tracker = Follower(self.plugin_dir, _journal_folder(), self._log)
            return True
        except Exception:
            # The normal lines stay in place, so the window keeps working.
            self._panel_failed = True
            self.panel = None
            self._log.exception("Docking Bay UI could not open the enhanced commander panel")
            return False

    def set_panel(self, flag):
        """Switch between the panel and EDMC's own lines."""
        self.state["panel"] = bool(flag)
        self._panel_failed = False
        self._side_widths = [0, 0]
        self._destroy_chrome()
        self.apply_layout(force=True)
        if not flag and self.tracker is not None:
            self.tracker.stop()
            self.tracker = None
            self._forget(self.panel.widget if self.panel is not None else None)
        elif flag and self.tracker is None and self.panel is not None:
            self.panel.widget.destroy()  # made again together with its journal reader
            self.panel = None
            self.apply_layout(force=True)
        self._snap_to_content()
        self._schedule_settle()
        self.save()

    def set_panel_option(self, name, value):
        self.state[name] = value
        self.save()
        if self.panel is not None and self._is_mapped(self.panel.widget):
            self.panel.refresh(force=True)

    def _toggle_edit(self):
        if self.editor is not None:
            self.editor.finish()
        elif self._on_edit is not None:
            self._on_edit()

    def on_journal(self):
        if self.tracker is not None:
            self.tracker.poke()

    def on_status(self, entry):
        if self.panel is not None:
            self.panel.on_status(entry)

    def edmc_widget(self, name):
        """One of EDMC's own widgets in the main window, shown or not."""
        for block in self.blocks:
            for widget in block.widgets:
                if self._widget_name(widget) == name and self._alive(widget):
                    return widget
        return None

    def _hide_replaced_lines(self):
        """EDMC puts its Suit and Update lines back by itself, on top of the panel."""
        for block in self.blocks:
            if block.kind in ("group", "update", "single"):
                for widget in block.widgets:
                    self._forget(widget)
        self._forget(self._own_frame)

    def build_app_row(self, parent, on_click=None):
        """Return the Edit layout button row for EDMC's main window."""
        try:
            self.host = parent.master
            self._on_edit = on_click
            self.root = parent.winfo_toplevel()
        except tk.TclError:
            self._log.exception("Docking Bay UI could not see the EDMC window")
            return None

        row = tk.Frame(parent, name="uicust_app_row")
        background = self._theme_color("background")
        foreground = self._theme_color("foreground")
        if background:
            row.configure(bg=background)

        icon = _load_outfitting_icon(row)
        button = tk.Label(
            row,
            text="Edit layout",
            anchor="w",
            padx=2,
            pady=1,
            cursor="hand2",
            compound="left",
        )
        if icon is not None:
            button.configure(image=icon)
            button.image = icon
        if background:
            button.configure(bg=background)
        if foreground:
            button.configure(fg=foreground)
        if on_click is not None:
            button.bind("<Button-1>", lambda _event: on_click())
        button.pack(side="left")

        self._app_row = row
        self._prealign_labels()
        self._schedule_start()
        return row

    def _prealign_labels(self):
        """Left-align the commander labels before EDMC shows the window.

        EDMC grids the labels left-aligned and fills in their text just before
        the first paint.  Aligning them here, while they are still empty, means
        the first paint is already correct and nothing jumps sideways once the
        layout engine starts.
        """
        host = self.host
        if not self._alive(host):
            return
        try:
            children = list(host.winfo_children())
        except tk.TclError:
            return
        names = {}
        for _key, _title, label_name, value_name in _PAIR_ROWS:
            names[label_name] = ("label", "w")
            names[value_name] = ("value", "w")
        for child in children:
            target = names.get(self._widget_name(child))
            if target is None:
                continue
            kind, sticky = target
            try:
                if kind == "label":
                    child.configure(anchor="w")
                child.grid_configure(sticky=sticky, padx=_PADX, pady=1)
            except tk.TclError:
                pass

    def _schedule_start(self):
        """Lay out before EDMC shows its window, so the stock layout never flashes.

        EDMC builds every row, hides the window, and then shows it by calling
        root.deiconify(). The layout runs right before that call. Until then the
        window stays hidden, because another plugin that flushes Tk while EDMC is
        still building would otherwise put the half-built window on screen.
        The timer finishes the job once EDMC has filled in its text, and is the
        fallback if EDMC never made that call.
        """
        if self._started:
            return
        root = self.root
        if not self._alive(root):
            return
        try:
            root.after(400, self._finish_start)
            root.deiconify = self._first_show
            root.withdraw()
        except tk.TclError:
            pass

    def _first_show(self):
        """Stands in for root.deiconify() once: lay out, then show the window."""
        root = self.root
        root.__dict__.pop("deiconify", None)
        try:
            root.update_idletasks()  # blocks are measured while hidden
            self.start()
            root.update_idletasks()
        except Exception:
            self._log.exception("Docking Bay UI could not lay out before the first show")
        return root.deiconify()

    def _finish_start(self):
        """Start if that has not happened yet, else catch up with late content."""
        if self._alive(self.root) and "deiconify" in self.root.__dict__:
            self._first_show()
        if not self._started:
            self.start()
            return
        if not self._alive(self.host):
            return
        self._measure_base_width()
        if self._content_signature() != getattr(self, "_content_sig", None):
            self.apply_layout()
        else:
            self._share_rows_with_edmc()
            self._ensure_min_size()

    # -- lifecycle -------------------------------------------------------

    def start(self):
        """Scan the window and apply the saved layout."""
        if self._started or not self._alive(self.host):
            return
        self._started = True
        self._measure_base_width()
        self.discover()
        self.apply_layout(force=True)
        self._bind_reposition()
        self.restore_opacity()
        self._schedule_settle()
        try:
            self._log.info(
                "Docking Bay UI laid out %s blocks: %s",
                len(self.blocks),
                ", ".join(b.title for b in self.blocks),
            )
        except Exception:
            pass

    def _measure_base_width(self):
        if self._shape is not None and self._shape[0]:
            return  # two sides are wider than the single column this is for
        try:
            self._base_width = max(
                int(self.root.winfo_width()), int(self.root.winfo_reqwidth())
            )
        except tk.TclError:
            self._base_width = 0

    def rescan(self):
        """Look again for plugin frames that appeared after startup."""
        self.discover()
        self.apply_layout(force=True)

    def reset(self):
        """Restore the stock layout, show every block, clear the grid."""
        try:
            self.state = {
                "version": 1,
                "preset": PRESET_VERTICAL,
                "order": default_order([b.key for b in self.blocks]),
                "hidden": [],
                "placements": {},
                "sizes": {},
                "grid_columns": 0,
                "opacity": self.state.get("opacity"),
                "manual_order": False,
                "side_by_side": False,
                "right": None,
                "panel": False,
                "panel_motion": self.state.get("panel_motion", True),
                "panel_white": self.state.get("panel_white"),
                "panel_picture": self.state.get("panel_picture"),
            }
            self.save()
            self.apply_layout(force=True)
            if self._visibility_listener is not None:
                self._visibility_listener()
        except Exception:
            self._log.exception("Docking Bay UI could not reset the layout")

    def set_editing(self, flag):
        """Show or hide the drag and hide chrome on every add-on."""
        flag = bool(flag)
        if flag == self._editing:
            return
        self._editing = flag
        self._side_widths = [0, 0]
        self._destroy_chrome()
        self.apply_layout(force=True)
        self._snap_to_content()
        self._schedule_settle()

    # -- appearance and opacity ------------------------------------------

    def appearance_color(self, index):
        """The saved Normal text (0) or Highlighted text (1) color."""
        key = ("dark_text", "dark_highlight")[int(index)]
        default = (DEFAULT_DARK_TEXT, DEFAULT_DARK_HIGHLIGHT)[int(index)]
        try:
            from config import config
            value = clean_color(config.get_str(key))
            if value:
                return value
        except Exception:
            pass
        return default

    def commit_appearance(self, dialog, colors):
        """Write the two Appearance colors and repaint the main window."""
        normal = clean_color(colors[0]) or DEFAULT_DARK_TEXT
        highlight = clean_color(colors[1]) or DEFAULT_DARK_HIGHLIGHT
        try:
            from config import config
            config.set("dark_text", normal)
            config.set("dark_highlight", highlight)
        except Exception:
            self._log.exception("Docking Bay UI could not save the appearance colors")
        if dialog is not None:
            try:
                dialog.theme_colors[0] = normal
                dialog.theme_colors[1] = highlight
                dialog.themevarchanged()
            except Exception:
                pass
        self.repaint()

    def repaint(self):
        """Ask EDMC to re-apply the theme, then recolor our own chrome."""
        try:
            import theme as theme_mod
            theme_mod.theme.apply(self.root)
        except Exception:
            self._log.exception("Docking Bay UI could not repaint the window")
        # Reset update widget tracking so we pick the new themed button
        self._update_pick = None
        self._place_retries = 0
        # Simulate a full reload: rediscover blocks and rebuild layout
        self._destroy_chrome()
        self.discover()
        self.apply_layout(force=True)
        self._restyle_chrome()
        self._schedule_settle()
        # Schedule additional re-places to catch late widget updates
        self._schedule_theme_reflow()

    def _schedule_theme_reflow(self):
        """Schedule delayed re-places after a theme switch."""
        root = self.root
        if not self._alive(root):
            return
        # Use fewer, quicker retries for theme changes
        for delay in (150, 350):
            try:
                root.after(delay, self._theme_reflow_place)
            except tk.TclError:
                return

    def _theme_reflow_place(self):
        """Re-place the button after a theme switch."""
        if self._in_layout or not self._alive(self.host):
            return
        self._update_pick = None
        self._place_retries = 0
        self._place_own_row()

    def set_opacity(self, value, preview=True, save=False):
        """Set the main window opacity (15-100) and mirror EDMC's own setting."""
        try:
            number = int(value)
        except (TypeError, ValueError):
            return
        number = max(MIN_OPACITY, min(MAX_OPACITY, number))
        self.state["opacity"] = number
        self._apply_opacity(number)
        if save:
            self.save()

    def restore_opacity(self):
        """Apply a saved opacity. Leaves EDMC's own setting alone when unset."""
        saved = self.state.get("opacity")
        if saved is None:
            return
        self._apply_opacity(saved)

    def _apply_opacity(self, value):
        try:
            wanted = float(value) / 100.0
            # Setting -alpha makes Windows redraw the window, so skip a no-op.
            if abs(float(self.root.attributes("-alpha")) - wanted) > 0.004:
                self.root.attributes("-alpha", wanted)
        except Exception:
            pass
        try:
            from config import config
            config.set("ui_transparency", int(value))
        except Exception:
            pass

    def _restyle_chrome(self):
        colors = self._bar_colors()
        for block in self.blocks:
            if not block.chrome:
                continue
            for name, widget in block.chrome.items():
                if widget is None:
                    continue
                try:
                    if name == "header":
                        widget.configure(bg=colors["bar"], highlightbackground=colors["border"])
                    elif name == "eye":
                        widget.configure(
                            bg=colors["eye"], fg=colors["text"],
                            activebackground=colors["border"], activeforeground=colors["text"],
                        )
                    else:
                        widget.configure(bg=colors["bar"], fg=colors["text"])
                except tk.TclError:
                    pass

    def _bar_colors(self):
        """Contrasting colors for the edit-mode move and hide bars."""
        background = self._theme_color("background") or "#d9d9d9"
        foreground = self._theme_color("foreground") or "#000000"
        try:
            raw = self.root.winfo_rgb(background)
            red, green, blue = (value // 256 for value in raw)
        except Exception:
            red = green = blue = 240
        luminance = (red * 299 + green * 587 + blue * 114) // 1000
        if luminance < 128:
            bar = (min(255, red + 42), min(255, green + 42), min(255, blue + 42))
            eye = (min(255, red + 68), min(255, green + 68), min(255, blue + 68))
            border = (min(255, red + 100), min(255, green + 100), min(255, blue + 100))
        else:
            bar = (max(0, red - 42), max(0, green - 42), max(0, blue - 42))
            eye = (max(0, red - 68), max(0, green - 68), max(0, blue - 68))
            border = (max(0, red - 100), max(0, green - 100), max(0, blue - 100))
        return {
            "bar": "#%02x%02x%02x" % bar,
            "eye": "#%02x%02x%02x" % eye,
            "border": "#%02x%02x%02x" % border,
            "text": foreground,
        }

    # -- visibility ------------------------------------------------------

    def set_visible(self, key, visible):
        hidden = list(self.state.get("hidden") or [])
        if visible:
            if key in hidden:
                hidden.remove(key)
        elif key not in hidden:
            hidden.append(key)
        self.state["hidden"] = hidden
        self._side_widths = [0, 0]
        self.apply_layout()
        self.save()
        if self._visibility_listener is not None:
            try:
                self._visibility_listener()
            except Exception:
                pass

    def hidden_keys(self):
        return list(self.state.get("hidden") or [])

    # -- side by side ----------------------------------------------------

    def is_side_by_side(self):
        return bool(self.state.get("side_by_side"))

    def set_side_by_side(self, flag):
        """Switch between one column and two independent sides."""
        flag = bool(flag)
        if flag == self.is_side_by_side():
            return
        if flag and self.state.get("right") is None:
            # First use: the tall plugins, and the ones that are empty until they
            # have something to show, go right. One-line plugins stay left.
            self.state["right"] = [
                b.key for b in self.blocks if b.kind == "plugin" and not self._is_short(b)
            ]
        self.state["side_by_side"] = flag
        self.apply_layout(force=True)
        self.save()

    def _is_right(self, block):
        key = "update" if block.key == "status" and self._has_update_block() else block.key
        return self.is_side_by_side() and key in (self.state.get("right") or [])

    def _has_update_block(self):
        return any(b.kind == "update" for b in self.blocks)

    def _build_sides(self):
        if self._alive(self._sides_frame):
            return
        holder = tk.Frame(self.host, name="uicust_sides", bd=0, highlightthickness=0)
        # Blocks are siblings of the holder, so it must be below them to not cover them.
        holder.lower()
        self._sides_frame = holder
        self._sides = [tk.Frame(holder, bd=0, highlightthickness=0) for _ in range(2)]
        self._side_hints = [
            tk.Label(side, text=text, pady=6, bd=1, relief="groove")
            for side, text in zip(self._sides, ("Drop here: left side", "Drop here: right side"))
        ]
        for side in self._sides:
            side.grid_columnconfigure(1, weight=1)
        self._bind_shape()

    def _place_sides(self, visible):
        """Grid the visible blocks into the two sides. Returns True when the right is open."""
        self._build_sides()
        background = self._theme_color("background")
        foreground = self._theme_color("foreground")
        for widget in [self._sides_frame, *self._sides, *self._side_hints]:
            if background:
                widget.configure(bg=background)
        for hint in self._side_hints:
            if foreground:
                hint.configure(fg=foreground)
        self._sides_frame.grid(in_=self.host, row=1, column=0, columnspan=2, sticky="new")

        split = ([], [])
        for block in visible:
            split[1 if self._is_right(block) else 0].append(block)
        opened = self._editing or any(self._shows_something(b) for b in split[1])
        for number, (side, hint) in enumerate(zip(self._sides, self._side_hints)):
            self._target = side
            row = self._place_blocks(split[number])
            if number == 0:
                self._bottom_row = row
            if self._editing:
                hint.grid(row=row + 1, column=0, columnspan=2, sticky="ew", padx=_PADX, pady=4)
            else:
                hint.grid_forget()
            self._sides_frame.grid_columnconfigure(number, weight=1 if opened or not number else 0)
            if number and not opened:
                side.grid_forget()
            else:
                if number:  # open at full width at once, not in steps
                    self._sides_frame.grid_columnconfigure(1, minsize=max(self._side_widths))
                side.grid(row=0, column=number, sticky="new")
        return opened

    def _shows_something(self, block):
        if block.kind != "plugin":
            return True
        _separator, frame = self._plugin_widgets(block)
        return bool(frame is not None and self._alive(frame) and self._frame_has_content(frame))

    def _hold_side_widths(self):
        """Keep each open side as wide as it has needed lately.

        Plugins change width as their text changes. Without this the window would
        grow and shrink with them. _relax_side_widths lets go of width that is no
        longer needed.
        """
        opened = self._shape is not None and self._shape[1]
        for number, side in enumerate(self._sides):
            if number and not opened:
                self._sides_frame.grid_columnconfigure(number, minsize=0)
                continue
            # The right is never narrower than the left. Some plugins (LandingPad)
            # draw themselves as wide as their frame and would shrink to nothing.
            need = int(side.winfo_reqwidth())
            self._side_needs[number][1] = max(self._side_needs[number][1], need)
            self._side_widths[number] = max(self._side_widths[number], need, self._side_widths[0])
            self._sides_frame.grid_columnconfigure(number, minsize=self._side_widths[number])
        self.root.update_idletasks()
        if self._relax_job is None:
            self._relax_job = self.root.after(_RELAX_MS, self._relax_side_widths)

    def _relax_side_widths(self):
        """Let a side get narrower once nothing has needed its width for a while.

        One long status message would otherwise leave the window stretched until
        the next restart. A side that got shorter text sends no event while its
        width is held, so this looks every few seconds.
        """
        self._relax_job = None
        if not self._alive(self.root) or not self._alive(self._sides_frame):
            return
        if self._shape is None or not self._shape[0]:
            return
        try:
            if not self._editing and not self._in_layout:
                left = 0
                narrower = False
                for number, side in enumerate(self._sides):
                    before, lately = self._side_needs[number]
                    lately = max(lately, int(side.winfo_reqwidth()))
                    self._side_needs[number] = [lately, 0]
                    width = max(before, lately, left)
                    if number == 0:
                        left = width
                    if width < self._side_widths[number]:
                        self._side_widths[number] = width
                        narrower = True
                if narrower:
                    self._ensure_min_size()
            if self._relax_job is None:
                self._relax_job = self.root.after(_RELAX_MS, self._relax_side_widths)
        except tk.TclError:
            pass

    # -- window shape ----------------------------------------------------

    def _bind_shape(self):
        """Keep the cut-off corner in step with the sides and with EDMC's window."""
        for widget in self._sides:
            widget.bind("<Configure>", lambda _event: self._cut_empty_corner(), add="+")
        self.root.bind("<Map>", self._on_root_map, add="+")

    def _on_root_map(self, event):
        # EDMC makes a new window when it is minimized, restored or re-themed.
        if event.widget is not self.root:
            return
        try:
            self.root.after_idle(self._cut_empty_corner, True)
            # The blocks may not be on screen yet at that point, so look once more.
            self.root.after(150, self._cut_empty_corner)
        except tk.TclError:
            pass

    def _cut_empty_corner(self, force=False):
        """Cut the empty corner off the window, so side by side can be an L shape.

        Only on Windows and only while EDMC draws its own title bar (the dark and
        transparent themes). The cut part is really gone: clicks there reach
        whatever is behind the window.
        """
        if sys.platform != "win32" or not self._alive(self.root) or not self._alive(self._sides_frame):
            return
        try:
            corner = self._find_empty_corner()
            user32, gdi32 = _shape_api()
            window = user32.GetParent(self.root.winfo_id())
            wanted = (window, corner)
            if wanted == self._cut and not force:
                self._move_grip(corner)  # EDMC makes a new one when settings are saved
                return
            if corner is None and self._cut is None:
                return
            region = None
            if corner is not None:
                number, top, split = corner
                far = 32000  # past any window edge, so growing never clips content
                region = gdi32.CreateRectRgn(0, 0, far, top)
                rest = gdi32.CreateRectRgn(*((split, top, far, far) if number == 0 else (0, top, split, far)))
                gdi32.CombineRgn(region, region, rest, 2)  # RGN_OR
                gdi32.DeleteObject(rest)
            if not user32.SetWindowRgn(window, region, True) and region:
                gdi32.DeleteObject(region)  # Windows only takes it over when it worked
                return
            self._cut = wanted if corner is not None else None
            self._move_grip(corner)
        except Exception:
            self._log.debug("Docking Bay UI could not shape the window", exc_info=True)

    def _find_empty_corner(self):
        """(shorter side, top of the corner, x between the sides) or None."""
        root = self.root
        if self._editing or self._shape != (True, True) or not root.overrideredirect():
            return None
        if not all(self._is_mapped(side) for side in self._sides):
            return None
        x, y = root.winfo_rootx(), root.winfo_rooty()
        bottoms = [side.winfo_rooty() - y + side.winfo_height() for side in self._sides]
        found = empty_corner(bottoms, root.winfo_height(), _CUT_MARGIN, _CUT_SMALLEST)
        return None if found is None else (*found, self._sides[1].winfo_rootx() - x)

    def _move_grip(self, corner):
        """Put EDMC's resize handle on the corner that is left at the bottom right."""
        app = getattr(sys.modules.get("__main__"), "app", None)
        grip = getattr(app, "resize_grip", None)
        if grip is None or not self._alive(grip) or grip.winfo_manager() != "place":
            return
        if self._grip is not grip and self._alive(self._grip):
            self._grip.place_forget()  # EDMC leaves its previous handle behind
        self._grip = grip
        if corner is not None and corner[0] == 1:
            above = grip.master.winfo_rooty() - self.root.winfo_rooty()
            grip.place_configure(relx=1.0, rely=0, y=corner[1] - above, anchor="se")
        else:
            grip.place_configure(relx=1.0, rely=1.0, y=0, anchor="se")

    # -- discovery -------------------------------------------------------

    def discover(self):
        """Walk the content frame and rebuild the block list."""
        host = self.host
        if not self._alive(host):
            return
        self._destroy_chrome()
        self._own_frame = None
        try:
            hosted = list(host.winfo_children())
        except tk.TclError:
            return

        children = {}
        for child in hosted:
            name = self._widget_name(child)
            if not name or name.startswith("uicust"):
                continue
            if name in _MENU_CHILD_NAMES:
                continue
            children[name] = child

        blocks = []
        group_widgets = []
        for _key, _title, label_name, value_name in _PAIR_ROWS:
            for name in (label_name, value_name):
                widget = children.get(name)
                if widget is not None:
                    group_widgets.append(widget)
        if group_widgets:
            blocks.append(Block(CORE_KEY, _GROUP_TITLE, "group", group_widgets))

        indexes = []
        import re
        for name in children:
            match = re.fullmatch(r"plugin_(\d+)", name)
            if match:
                indexes.append(int(match.group(1)))

        used_keys = {b.key for b in blocks}
        for index in sorted(indexes):
            frame = children.get("plugin_%s" % index)
            separator = children.get("plugin_hr_%s" % index)
            if self._is_self_plugin(index):
                self._own_frame = frame
                continue
            widgets = [w for w in (separator, frame) if w is not None]
            if not widgets:
                continue
            title, key = self._plugin_identity(index, used_keys)
            used_keys.add(key)
            blocks.append(Block(key, title, "plugin", widgets))

        update_widgets = [
            children[name]
            for name in ("update_button", "themed_update_button")
            if name in children
        ]
        if update_widgets:
            blocks.append(Block("update", "Update", "update", update_widgets))
        if "status" in children:
            blocks.append(Block("status", "Status", "single", [children["status"]]))

        self.blocks = blocks
        found = [b.key for b in blocks]
        order, hidden, placements, _ = migrate_core(
            self.state.get("order") or [],
            self.state.get("hidden") or [],
            self.state.get("placements") or {},
        )
        self.state["order"] = join_footer(merge_order(order, found))
        self.state["hidden"] = hidden
        self.state["placements"] = placements

    def _core_widgets(self):
        """The commander rows currently living in the content frame."""
        host = self.host
        if not self._alive(host):
            return []
        names = []
        for _key, _title, label_name, value_name in _PAIR_ROWS:
            names.extend((label_name, value_name))
        try:
            children = list(host.winfo_children())
        except tk.TclError:
            return []
        found = {}
        for child in children:
            name = self._widget_name(child)
            if name in names:
                found[name] = child
        return [found[name] for name in names if name in found]

    def _sync_core(self):
        """Pick up commander rows EDMC adds after startup, such as Suit."""
        widgets = self._core_widgets()
        core = next((b for b in self.blocks if b.kind == "group"), None)
        if core is None:
            if not widgets:
                return False
            self.blocks.append(Block(CORE_KEY, _GROUP_TITLE, "group", widgets))
            return True
        if widgets == core.widgets:
            return False
        core.widgets = widgets
        return True

    def _is_self_plugin(self, index):
        """True when this plugin_N frame belongs to Docking Bay UI itself."""
        try:
            import plug
            plugin = plug.PLUGINS[index - 1]
        except Exception:
            return False
        folder = getattr(plugin, "folder", None)
        if folder:
            try:
                if os.path.normcase(os.path.abspath(str(folder))) == os.path.normcase(self.plugin_dir):
                    return True
            except Exception:
                pass
        name = str(getattr(plugin, "name", "") or "")
        return name.strip().lower() in ("docking bay ui", "docking bay")

    def _plugin_identity(self, index, used_keys):
        title = "Plugin %s" % index
        try:
            import plug
            plugin = plug.PLUGINS[index - 1]
            name = getattr(plugin, "name", "") or ""
            if str(name).strip():
                title = str(name).strip()
        except Exception:
            pass
        key = "plugin:%s" % title
        if key in used_keys:
            key = "plugin:%s:%s" % (title, index)
        return title, key

    # -- layout ----------------------------------------------------------

    def apply_layout(self, force=False):
        """Grid every visible block, top to bottom."""
        if not self._alive(self.host):
            return
        self._in_layout = True
        try:
            self._apply_layout()
            self._restyle_chrome()
        except Exception:
            self._log.exception("Docking Bay UI could not apply the layout")
        finally:
            self._in_layout = False

    def _apply_layout(self):
        host = self.host
        self._sync_core()
        self._pick_update_widget()
        visible = self._ordered_visible()
        shown = {block.key for block in visible}
        # Only hidden blocks leave the grid. The others are moved in place:
        # removing and re-adding them blanks the window for a moment.
        for block in self.blocks:
            if block.key not in shown:
                self._forget_block(block)

        try:
            host.grid_columnconfigure(0, weight=0)
            host.grid_columnconfigure(1, weight=1)
            for number in range(0, MAX_SLOT + 2):
                host.grid_rowconfigure(number, weight=0)
        except tk.TclError:
            pass

        self._update_row = None
        panel_on = self.panel_on()
        if not panel_on and self.panel is not None:
            self._forget(self.panel.widget)
        if self.is_side_by_side():
            shape = (True, self._place_sides(visible))
            self._own_home = self._sides[0]
        else:
            shape = (False, False)
            self._target = self._own_home = host
            self._bottom_row = self._place_blocks(visible)
            if self._alive(self._sides_frame):
                self._sides_frame.grid_forget()
        if self._update_row is not None:
            self._own_home = self._update_home
        self._target = None
        reshaped = self._shape is not None and self._shape != shape
        self._shape = shape

        self._share_rows_with_edmc()
        self._place_own_row()
        self._bind_update_reposition()
        self._bind_core_alignment()
        self._bind_height_follow()

        self._hide_dividers()
        self._ensure_min_size()
        if reshaped:
            self._snap_to_content()
        # Force commander labels to align properly
        self._fix_commander_alignment()
        self._cut_empty_corner()
        self._schedule_content_watch()

    def _place_blocks(self, blocks):
        """Stack blocks in the current target frame. Returns the next free row."""
        row = 1
        for block in blocks:
            if block.kind == "group":
                self._core_home = self._target
            row = self._place_block(block, row)
        return row

    def _share_rows_with_edmc(self):
        """Give EDMC our row numbers for the two rows it grids again by itself.

        EDMC remembers the startup row of the Suit line and of the Update button
        and puts them back there when the suit or theme changes. With another
        block order those rows belong to something else.
        """
        try:
            app = getattr(sys.modules.get("__main__"), "app", None)
            if self._suit_row is not None and hasattr(app, "suit_grid_row"):
                app.suit_grid_row = self._suit_row
        except Exception:
            self._log.debug("Docking Bay UI could not share the Suit row", exc_info=True)
        if self._update_row is None:
            return
        block = next((b for b in self.blocks if b.kind == "update"), None)
        if block is None:
            return
        try:
            import theme as theme_mod
            for pair, options in theme_mod.theme.widgets_pair:
                if any(widget is own for widget in pair for own in block.widgets):
                    options.update(
                        row=self._update_row, column=1, columnspan=1,
                        sticky="w", padx=(8, 0), pady=1, in_=self._update_home,
                    )
        except Exception:
            self._log.debug("Docking Bay UI could not share the Update row", exc_info=True)

    def _fix_commander_alignment(self):
        """Keep the commander labels left-aligned with one value column.

        EDMC's toggle_suit_row regrids the Suit row whenever it appears, which
        can leave that row out of line until the next full layout.  Restore our
        options whenever a core widget is regridded.
        """
        core = next((b for b in self.blocks if b.kind == "group"), None)
        if core is None:
            return
        if self.panel_on():
            self._hide_replaced_lines()
            return
        home = self._core_home if self._alive(self._core_home) else self.host
        for label, value in self._iter_pairs(core):
            for widget, is_label in ((label, True), (value, False)):
                if widget is None or not self._alive(widget):
                    continue
                try:
                    info = widget.grid_info()
                except tk.TclError:
                    continue
                if not info:
                    continue
                try:
                    if is_label:
                        widget.configure(anchor="w")
                    row = self._core_rows.get(self._widget_name(widget), int(info["row"]))
                    if (
                        str(info.get("in")) == str(home)
                        and int(info["row"]) == row
                        and str(info.get("sticky")) == "w"
                        and int(info.get("padx") or 0) == _PADX
                        and int(info.get("pady") or 0) == 1
                    ):
                        continue
                    widget.grid_configure(in_=home, row=row, sticky="w", padx=_PADX, pady=1)
                except (tk.TclError, KeyError, TypeError, ValueError):
                    pass

    def _place_own_row(self):
        """Put the Edit button on the Update line, at the left.

        The button is an overlay, so it must be re-placed whenever the Update
        row moves.  Plugin frames can shrink after startup (Salty does this
        about six seconds in), which moves every row below them; the host frame
        keeps its size, so it never sees a <Configure> for that.  The Update
        widget itself does, which is why it is the one bound in
        _bind_update_reposition.
        """
        frame = self._own_frame
        if frame is None or not self._alive(frame):
            return
        if self.panel_on():  # it has its own Edit layout button
            self._forget(frame)
            return

        try:
            background = self._theme_color("background")
            if background:
                frame.configure(bg=background)
        except tk.TclError:
            pass

        host = self.host
        if not self._alive(host):
            return
        row = self._update_row
        if row is None:
            self._grid(
                frame, in_=self._own_home or host,
                row=max(1, self._bottom_row), column=0, columnspan=2, sticky="ew",
            )
            return

        self._grid(frame, in_=self._own_home or host, row=row, column=0, columnspan=1, sticky="w")

    def _bind_update_reposition(self):
        """Follow the Update line when another block changes height.

        The Update and Status rows sit below every plugin frame, so a late
        resize inside a plugin frame (Salty shrinks itself around six seconds
        in) moves them.  Tk sends <Configure> to the widget that moved, so the
        Update widget is the reliable trigger for re-placing the Edit button.
        """
        block = next((b for b in self.blocks if b.kind == "update"), None)
        if block is None:
            return
        for widget in block.widgets:
            if not self._alive(widget):
                continue
            key = str(widget)
            if key in self._update_bound:
                continue
            try:
                widget.bind("<Configure>", self._on_update_configure, add="+")
                widget.bind("<Map>", self._on_update_configure, add="+")
                self._update_bound.add(key)
            except tk.TclError:
                pass

    def _on_update_configure(self, event):
        if self._in_layout or self._place_job is not None:
            return
        root = self.root
        if not self._alive(root):
            return
        try:
            self._place_job = root.after_idle(self._on_update_settle)
        except tk.TclError:
            self._place_job = None

    def _on_update_settle(self):
        self._place_job = None
        if self._in_layout or not self._alive(self.host):
            return
        self._update_pick = None
        if self.panel_on():
            self._hide_replaced_lines()
            return
        block = next((b for b in self.blocks if b.kind == "update"), None)
        if block is not None and self._update_row is not None:
            hidden = block.key in (self.state.get("hidden") or [])
            for widget in block.widgets:
                if not self._alive(widget):
                    continue
                try:
                    if widget.winfo_manager() != "grid":
                        continue
                    if hidden:  # a theme change put it back
                        self.apply_layout()
                        return
                    info = widget.grid_info()
                    row = int(info.get("row", -1))
                except (tk.TclError, TypeError, ValueError):
                    continue
                if row != int(self._update_row) or str(info.get("in")) != str(self._update_home):
                    # EDMC regrids the Update pair at its original row on every
                    # theme change (theme.apply), which undoes our compacted
                    # order and can push the status line off the window.
                    self.apply_layout()
                    return
        self._fix_commander_alignment()
        self._pick_update_widget()
        self._place_own_row()

    def _bind_core_alignment(self):
        """Restore the commander row options when EDMC regrids one of them.

        EDMC reveals the Suit row later, when it learns the suit, and regrids
        that whole row with its own padding.
        """
        block = next((b for b in self.blocks if b.kind == "group"), None)
        if block is None:
            return
        for widget in block.widgets:
            if not self._widget_name(widget).endswith("_label"):
                continue
            if not self._alive(widget):
                continue
            key = str(widget)
            if key in self._core_bound:
                continue
            try:
                widget.bind("<Configure>", self._on_core_label_configure, add="+")
                widget.bind("<Map>", self._on_core_label_configure, add="+")
                self._core_bound.add(key)
            except tk.TclError:
                pass

    def _on_core_label_configure(self, event):
        if self._in_layout or self._place_job is not None:
            return
        root = self.root
        if not self._alive(root):
            return
        try:
            self._place_job = root.after_idle(self._on_core_label_settle)
        except tk.TclError:
            self._place_job = None

    def _on_core_label_settle(self):
        self._place_job = None
        if self._in_layout or not self._alive(self.host):
            return
        self._fix_commander_alignment()
        self._place_own_row()

    def _bind_reposition(self):
        """Follow the Update line when the window is resized."""
        if self._reposition_bound:
            return
        host = self.host
        if not self._alive(host):
            return
        try:
            host.bind("<Configure>", self._on_host_configure, add="+")
            self._reposition_bound = True
        except tk.TclError:
            pass

    def _on_host_configure(self, event):
        # Only reposition if the event is for the host itself, not a child widget
        if event.widget != self.host:
            return
        self._cut_empty_corner()
        # Allow repositioning even during layout if we're not actively placing
        if self._place_job is not None:
            return
        root = self.root
        if not self._alive(root):
            return
        try:
            self._place_job = root.after_idle(self._on_host_settle)
        except tk.TclError:
            self._place_job = None

    def _on_host_settle(self):
        self._place_job = None
        if self._in_layout or not self._alive(self.host):
            return
        if self._sync_core() or self._has_stray_block():
            self.apply_layout()
            return
        # Always try to re-place the button
        self._place_retries = 0
        self._fix_commander_alignment()
        self._place_own_row()

    def _has_stray_block(self):
        """True when EDMC has re-shown a widget that belongs to a hidden block."""
        hidden = set(self.state.get("hidden") or [])
        strays = []
        for block in self.blocks:
            if block.key not in hidden:
                continue
            for widget in block.widgets:
                if self._is_mapped(widget):
                    strays.append(self._widget_name(widget))
            header = block.chrome.get("header") if block.chrome else None
            if block.kind != "update" and self._is_mapped(header):
                strays.append("chrome")
        return bool(strays)

    def _reposition_own(self):
        self._place_job = None
        if self._in_layout or not self._alive(self.host):
            return
        # Re-pick the update widget in case theme changed
        self._update_pick = None
        self._pick_update_widget()
        self._fix_commander_alignment()
        self._place_own_row()

    def _configure_grid(self, host):
        """Content grows sideways only. Rows keep their natural height."""
        try:
            host.grid_columnconfigure(0, weight=0)
            host.grid_columnconfigure(1, weight=1)
            for number in range(0, MAX_SLOT + 2):
                host.grid_rowconfigure(number, weight=0)
        except tk.TclError:
            pass

    def _ordered_visible(self):
        hidden = set(self.state.get("hidden") or [])
        by_key = {b.key: b for b in self.blocks}
        visible = []
        panel_on = self.panel_on()
        for key in self.state.get("order") or []:
            block = by_key.get(key)
            if block is None or not block.any_alive():
                continue
            if panel_on and key in FOOTER_KEYS:  # the panel has these lines
                continue
            if key in hidden and block.kind != "update":
                # The Update line stays: the Edit layout button sits on it.
                continue
            visible.append(block)
        return self._short_to_bottom(visible)

    def _short_to_bottom(self, visible):
        """Short single-line add-ons sink to the bottom, alphabetical.

        Once the commander drags a block, their order wins and this stops.
        """
        if self.state.get("manual_order"):
            return visible
        plugins = [b for b in visible if b.kind == "plugin"]
        if len(plugins) < 2:
            return visible
        tall = []
        short = []
        for block in plugins:
            (short if self._is_short(block) else tall).append(block)
        if not short:
            return visible
        ordered = tall + sorted(short, key=lambda b: b.title.casefold())
        iterator = iter(ordered)
        result = []
        for block in visible:
            result.append(next(iterator) if block.kind == "plugin" else block)
        return result

    def _is_short(self, block):
        _separator, frame = self._plugin_widgets(block)
        if frame is None:
            return False
        try:
            height = int(frame.winfo_reqheight())
        except tk.TclError:
            return False
        return 1 < height <= SHORT_BLOCK_HEIGHT

    def _frame_has_content(self, frame):
        """True when a plugin's frame shows something. A plugin that hides its own
        content with grid_remove leaves an empty box behind, which we skip."""
        for child in frame.winfo_children():
            try:
                if child.winfo_manager() == "":
                    continue
                if child.winfo_reqheight() > 2 and child.winfo_reqwidth() > 2:
                    return True
            except tk.TclError:
                continue
            if self._frame_has_content(child):
                return True
        return False

    def _content_signature(self):
        signature = []
        for block in self.blocks:
            if block.kind != "plugin":
                continue
            _separator, frame = self._plugin_widgets(block)
            shown = bool(frame is not None and self._alive(frame) and self._frame_has_content(frame))
            signature.append((block.key, shown))
        return tuple(signature)

    def _schedule_content_watch(self, rebase=True):
        """Check plugin blocks once a second. Re-lay out only after a change holds
        for two checks, so a burst of hide steps becomes one layout."""
        root = self.root
        if getattr(self, "_content_job", None) or not self._alive(root):
            return
        if rebase or getattr(self, "_content_sig", None) is None:
            self._content_sig = self._content_signature()

        def tick():
            self._content_job = None
            if not self._alive(root):
                return
            if not self._is_mapped(root):
                # Window minimized or withdrawn: nothing is visible, so skip the
                # widget-tree walk and check again on the next tick.
                self._schedule_content_watch(rebase=False)
                return
            self._cut_empty_corner()
            current = self._content_signature()
            if current == self._content_sig:
                self._content_pending = None
                self._schedule_content_watch(rebase=False)
            elif current == getattr(self, "_content_pending", None):
                self._content_pending = None
                self.apply_layout()
                self._schedule_content_watch()  # keep watching even if that failed
            else:
                self._content_pending = current
                self._schedule_content_watch(rebase=False)

        try:
            self._content_job = root.after(1000, tick)
        except tk.TclError:
            self._content_job = None

    def _collapse_frame(self, frame):
        """Slide an empty plugin frame closed to a 1px sliver."""
        self._slide_frame(frame, "closed")

    def _expand_frame(self, frame):
        """Slide a plugin frame open to its natural height."""
        self._slide_frame(frame, "open")

    def _set_propagate(self, frame, flag):
        """Let a frame size itself from its children (True) or hold its height (False).

        Plugins may lay out with grid or pack, so both managers are switched.
        """
        frame.grid_propagate(flag)
        frame.pack_propagate(flag)

    def _natural_height(self, frame):
        """The height a collapsed frame needs for its content."""
        if frame.grid_slaves() and not frame.pack_slaves():
            # Tk lays out the rows at full size even while the frame clips them,
            # so this needs no redraw (which would show the frame open, then shut).
            height = int(frame.grid_bbox()[3])
            if height > 1:
                return height
        self._set_propagate(frame, True)
        frame.configure(height=0)
        self.root.update_idletasks()  # Tk recomputes the requested size when idle
        return max(1, int(frame.winfo_reqheight()))

    def _slide_frame(self, frame, target):
        """Animate a plugin frame between its natural height and a 1px sliver.

        Layouts run this on every pass, so it does nothing when the frame is
        already heading to the target. A reversal mid-slide restarts from the
        current height, so the frame never jumps.
        """
        if not self._alive(frame):
            return
        targets = self.__dict__.setdefault("_frame_targets", {})
        jobs = self.__dict__.setdefault("_frame_jobs", {})
        if targets.get(frame) == target:
            return
        first = frame not in targets
        targets[frame] = target
        if first:
            # First layout: take the final size at once. Sliding every plugin
            # open from nothing made the window jump on startup.
            if target == "closed":
                try:
                    self._set_propagate(frame, False)
                    frame.configure(height=1)
                except tk.TclError:
                    pass
            return
        old = jobs.pop(frame, None)
        if old is not None:
            try:
                self.root.after_cancel(old)
            except tk.TclError:
                pass
        try:
            start = max(1, int(frame.winfo_height())) if frame.winfo_ismapped() else 1
            if target == "open":
                end = self._natural_height(frame)
            else:
                end = 1
            self._set_propagate(frame, False)
            frame.configure(height=start)
        except tk.TclError:
            return

        def step(i):
            jobs.pop(frame, None)
            if not self._alive(frame):
                return
            try:
                if i >= _FRAME_ANIM_STEPS:
                    if target == "open":
                        self._set_propagate(frame, True)
                        frame.configure(height=0)
                    else:
                        frame.configure(height=1)
                    return
                t = i / _FRAME_ANIM_STEPS
                eased = 1 - (1 - t) ** 2  # ease-out: quick start, soft landing
                frame.configure(height=max(1, round(start + (end - start) * eased)))
                jobs[frame] = self.root.after(_FRAME_ANIM_MS, step, i + 1)
            except tk.TclError:
                return

        step(1)

    def _place_block(self, block, row):
        if block.kind == "group":
            header = self._block_chrome(block)
            if header is not None:
                self._grid(header, row=row, column=0, columnspan=2, sticky="ew")
                row += 1
            if self.panel_on():
                for widget in block.widgets:
                    self._forget(widget)
                self._grid(self.panel.widget, row=row, column=0, columnspan=2, sticky="ew")
                self.panel.start()
                return row + 1
            return self._lay_group_rows(block, row, 0, 1)
        if block.kind == "plugin":
            separator, frame = self._plugin_widgets(block)
            self._forget(separator)
            if frame is not None and not self._editing and not self._frame_has_content(frame):
                # Keep the frame gridded and collapse it instead of removing it.
                # A plugin that fills its own frame later calls grid() on it, and
                # a removed frame would reappear at the bottom of the host.
                if self._alive(frame):
                    self._collapse_frame(frame)
                    self._grid(frame, row=row, column=0, columnspan=2, sticky="ew", pady=0)
                    return row + 1
            if frame is not None:
                self._expand_frame(frame)
            header = self._block_chrome(block)
            if header is not None:
                self._grid(header, row=row, column=0, columnspan=2, sticky="ew")
                row += 1
            if frame is not None:
                self._grid(frame, row=row, column=0, columnspan=2, sticky="ew")
                row += 1
            return row
        if block.kind == "update":
            header = self._block_chrome(block)
            if header is not None:
                self._grid(header, row=row, column=0, columnspan=2, sticky="ew")
                row += 1
            self._update_row = row
            self._update_home = self._target
            if block.key in (self.state.get("hidden") or []):
                for widget in block.widgets:
                    self._forget(widget)
            else:
                self._grid_span_block(block, row=row, column=0, columnspan=2, rowspan=1)
            return row + 1
        placed = self._grid_span_block(block, row=row, column=0, columnspan=2, rowspan=1)
        return row + 1 if placed else row

    def _lay_group_rows(self, block, row, column, value_column, step=1):
        for label, value in self._iter_pairs(block):
            for widget in (label, value):
                if widget is not None:
                    self._core_rows[self._widget_name(widget)] = row
            if label is not None and self._widget_name(label) == "suit_label":
                self._suit_row = row
                if not self._has_text(value):
                    # Same rule as EDMC: no suit, no Suit line. The row stays reserved.
                    self._forget(label)
                    self._forget(value)
                    row += step
                    continue
            if label is not None:
                try:
                    label.configure(anchor="w")
                except tk.TclError:
                    pass
                self._grid(label, row=row, column=column, sticky="w")
            if value is not None:
                self._grid(value, row=row, column=value_column, sticky="w")
            row += step
        return row

    def _has_text(self, widget):
        try:
            return bool(widget is not None and str(widget.cget("text")))
        except tk.TclError:
            return False

    def _grid_span_block(self, block, row, column, columnspan, rowspan):
        if block.kind == "update":
            active = self._active_update_widget(block)
            placed = False
            for widget in block.widgets:
                if widget is active:
                    self._grid(
                        widget,
                        row=row,
                        column=column + 1,
                        columnspan=1,
                        rowspan=rowspan,
                        sticky="w",
                        padx=(8, 0),
                    )
                    placed = True
                else:
                    self._forget(widget)
            return placed
        placed = False
        for widget in block.widgets:
            if not self._alive(widget):
                continue
            self._grid(
                widget,
                row=row,
                column=column,
                columnspan=columnspan,
                rowspan=rowspan,
                sticky="ew",
            )
            placed = True
        return placed

    def _ensure_min_size(self):
        """Keep the window from shrinking below what its blocks need.

        The minimum follows the content so it drops again when the edit bars are
        removed, but it never falls below the width EDMC needed on startup, which
        would clip the info line.
        """
        root = self.root
        if not self._alive(root) or not self._alive(self.host):
            return
        try:
            root.update_idletasks()
            if self._shape is not None and self._shape[0]:
                self._hold_side_widths()
                root.minsize(int(root.winfo_reqwidth()), int(root.winfo_reqheight()))
                return
            need_width = max(int(root.winfo_reqwidth()), int(self.host.winfo_reqwidth()))
            need_height = int(root.winfo_reqheight())
            if not self._editing:
                self._width_floor = max(getattr(self, "_width_floor", 0), need_width)
            floor = max(
                getattr(self, "_width_floor", 0), getattr(self, "_base_width", 0)
            )
            root.minsize(max(need_width, floor), need_height)
        except tk.TclError:
            pass

    def _bind_height_follow(self):
        """Watch the plugin frames, which change height when a plugin shows or hides rows."""
        for block in self.blocks:
            if block.kind != "plugin":
                continue
            _separator, frame = self._plugin_widgets(block)
            if frame is None or not self._alive(frame) or str(frame) in self._height_bound:
                continue
            try:
                frame.bind("<Configure>", self._on_plugin_configure, add="+")
                self._height_bound.add(str(frame))
            except tk.TclError:
                pass

    def _on_plugin_configure(self, _event):
        if self._in_layout or self._height_job is not None or not self._alive(self.root):
            return
        try:
            self._height_job = self.root.after_idle(self._follow_height)
        except tk.TclError:
            self._height_job = None

    def _follow_height(self):
        """Move the minimum height along with the content.

        The minimum set by the last layout would otherwise hold the window open,
        with empty space at the bottom, after a plugin hides some of its rows.
        """
        self._height_job = None
        root = self.root
        if not self._alive(root):
            return
        try:
            root.update_idletasks()
            if self._shape is not None and self._shape[0]:
                self._ensure_min_size()
                return
            width, height = root.minsize()
            need_height = int(root.winfo_reqheight())
            if height != need_height:
                root.minsize(width, need_height)
        except tk.TclError:
            pass

    def _snap_to_content(self):
        """Let the window fall back to the size its content needs."""
        root = self.root
        if not self._alive(root):
            return
        try:
            root.update_idletasks()
            root.geometry("")
        except tk.TclError:
            pass

    def _schedule_settle(self):
        """Re-align the Edit layout button once the window has fully settled.

        The first draw can be measured before the window manager and the EDMC
        theme finish moving rows around, which leaves the overlay slightly off.
        """
        root = self.root
        if not self._alive(root):
            return
        # Single callback after everything should be settled
        try:
            root.after(600, self._on_host_settle)
        except tk.TclError:
            return

    def _hide_dividers(self):
        """Hide the green EDMC separator lines between plugin blocks."""
        host = self.host
        if not self._alive(host):
            return
        try:
            children = list(host.winfo_children())
        except tk.TclError:
            return
        for child in children:
            if self._widget_name(child).startswith("plugin_hr_"):
                self._forget(child)

    # -- widget helpers --------------------------------------------------

    def _iter_pairs(self, block):
        by_name = {}
        for widget in block.widgets:
            by_name[self._widget_name(widget)] = widget
        pairs = []
        for _key, _title, label_name, value_name in _PAIR_ROWS:
            label = by_name.get(label_name)
            value = by_name.get(value_name)
            if label is None and value is None:
                continue
            pairs.append((label, value))
        return pairs

    def _plugin_widgets(self, block):
        separator = None
        frame = None
        for widget in block.widgets:
            name = self._widget_name(widget)
            if name.startswith("plugin_hr_"):
                separator = widget
            else:
                frame = widget
        return separator, frame

    def _grid(self, widget, **kwargs):
        if not self._alive(widget):
            return
        kwargs.setdefault("padx", _PADX)
        kwargs.setdefault("pady", 1)
        # Always named: a widget that is already gridded would stay where it was.
        kwargs.setdefault("in_", self._target or self.host)
        try:
            widget.grid(**kwargs)
        except tk.TclError:
            pass

    def _forget_block(self, block):
        for widget in block.widgets:
            self._forget(widget)
        if block.chrome:
            self._forget(block.chrome["header"])

    def _destroy_chrome(self):
        for block in self.blocks:
            self._destroy_block_chrome(block)

    def _destroy_block_chrome(self, block):
        chrome = block.chrome
        block.chrome = None
        if not chrome:
            return
        header = chrome.get("header")
        if header is None:
            return
        try:
            header.destroy()
        except tk.TclError:
            pass

    def _max_title_width(self):
        """Character width of the longest add-on title, so headers line up."""
        width = 0
        for block in self.blocks:
            length = len(self._bar_title(block))
            if length > width:
                width = length
        return max(width, 10)

    def _bar_title(self, block):
        return _FOOTER_TITLE if block.kind == "update" else (block.title or "")

    def _block_chrome(self, block):
        """The title bar and eyeball hide bar for one block, created once.

        Chrome only exists while the edit window is open, so a stock-looking
        window stays stock until the commander chooses to edit.
        """
        if not self._editing:
            return None
        chrome = block.chrome
        header = chrome.get("header") if chrome else None
        if header is not None:
            try:
                if header.winfo_exists():
                    return header
            except tk.TclError:
                pass
        host = self.host
        if not self._alive(host):
            return None
        colors = self._bar_colors()
        safe = "".join(ch if ch.isalnum() else "_" for ch in block.key)
        header = tk.Frame(
            host,
            name="uicust_head_%s" % safe,
            bd=0,
            highlightthickness=1,
            highlightbackground=colors["border"],
        )
        header.configure(bg=colors["bar"])
        eye = None
        if block.kind != "update":  # the Edit layout button must stay reachable
            eye = tk.Label(
                header,
                text=EYE,
                anchor="center",
                padx=8,
                pady=1,
                cursor="hand2",
                bd=1,
                relief="raised",
                bg=colors["eye"],
                fg=colors["text"],
                activebackground=colors["border"],
                activeforeground=colors["text"],
            )
            eye.pack(side="right")
        title = tk.Label(
            header,
            text="\u2630  " + self._bar_title(block),
            anchor="w",
            padx=6,
            pady=1,
            cursor="fleur",
            bg=colors["bar"],
            fg=colors["text"],
            width=self._max_title_width(),
        )
        title.pack(side="left", fill="both", expand=True)
        for draggable in (title, header):
            draggable.bind("<ButtonPress-1>", lambda event, b=block: self._drag_begin(b, event))
            draggable.bind("<B1-Motion>", self._drag_motion)
            draggable.bind("<ButtonRelease-1>", self._drag_end)
        if eye is not None:
            eye.bind("<Button-1>", lambda _event, b=block: self.set_visible(b.key, False))
        block.chrome = {"header": header, "title": title, "eye": eye}
        return header

    def _theme_color(self, name, default=""):
        try:
            import theme as theme_mod
            current = getattr(theme_mod.theme, "current", None) or {}
            return current.get(name) or default
        except Exception:
            return default

    # -- drag to reorder -------------------------------------------------

    def move_block_to(self, source_key, target_key):
        """Drop one add-on onto another: it takes that spot, the rest shift down."""
        if not source_key or not target_key or source_key == target_key:
            return
        order, hidden = without_status(
            self.state.get("order") or [], self.state.get("hidden") or []
        )
        visible = [key for key in order if key not in set(hidden)]
        if source_key not in visible or target_key not in visible:
            return
        order = move_visible_key(order, hidden, source_key, visible.index(target_key))
        self._set_order(order)
        self.state["manual_order"] = True
        if self.is_side_by_side():
            self._side_widths = [0, 0]
            right = [key for key in self.state.get("right") or [] if key != source_key]
            if target_key in right:
                right.append(source_key)
            self.state["right"] = right
        self.apply_layout(force=True)
        self.save()

    def _set_order(self, order):
        """Store an order made without the Status row, which goes back under Update."""
        if "status" in (self.state.get("order") or []) and "status" not in order:
            order = list(order) + ["status"]
        self.state["order"] = join_footer(order)

    def move_block_to_side(self, source_key, to_right):
        """Drop an add-on on the empty part of a side: it goes to the bottom there."""
        if not self.is_side_by_side():
            return
        order, hidden = without_status(
            self.state.get("order") or [], self.state.get("hidden") or []
        )
        order, self.state["right"] = append_to_side(
            order, hidden, list(self.state.get("right") or []), source_key, to_right
        )
        self._set_order(order)
        self._side_widths = [0, 0]
        self.state["manual_order"] = True
        self.apply_layout(force=True)
        self.save()

    def _side_at(self, x, y):
        """0 for the left side, 1 for the right, None when the point is outside both."""
        holder = self._sides_frame
        if not self.is_side_by_side() or not self._is_mapped(holder):
            return None
        top = holder.winfo_rooty()
        if not top <= y <= top + holder.winfo_height():
            return None
        for number, side in enumerate(self._sides):
            left = side.winfo_rootx()
            if self._is_mapped(side) and left <= x <= left + side.winfo_width():
                return number
        return None

    def _drag_begin(self, block, event):
        self._drag = {
            "source": block.key,
            "armed": False,
            "x": int(event.x_root),
            "y": int(event.y_root),
        }

    def _drag_motion(self, event):
        drag = self._drag
        if drag is None:
            return
        if not drag["armed"]:
            if abs(event.x_root - drag["x"]) + abs(event.y_root - drag["y"]) < DRAG_ARM_PX:
                return
            drag["armed"] = True
            self._show_ghost(drag["source"])
        self._move_ghost(event.x_root, event.y_root)
        self._highlight(self._block_at(event.x_root, event.y_root))

    def _drag_end(self, event):
        drag = self._drag
        self._drag = None
        self._hide_ghost()
        self._highlight(None)
        if drag is None or not drag["armed"]:
            return
        target = self._block_at(event.x_root, event.y_root)
        if target is not None:
            self.move_block_to(drag["source"], target.key)
            return
        side = self._side_at(event.x_root, event.y_root)
        if side is not None:
            self.move_block_to_side(drag["source"], bool(side))

    def _block_at(self, x, y):
        """The visible block whose area is under the point, title bar included."""
        for block in self._ordered_visible():
            bounds = self._block_bounds(block)
            if bounds is None:
                continue
            left, top, right, bottom = bounds
            if left <= x <= right and top <= y <= bottom:
                return block
        return None

    def _block_bounds(self, block):
        """Union of the mapped widgets of a block, so the whole block is a target."""
        regions = []
        chrome = block.chrome or {}
        widgets = list(block.widgets) + [chrome.get("header")]
        if block.kind == "group" and self.panel is not None:
            widgets.append(self.panel.widget)
        if block.kind == "update":
            widgets.append(self._own_frame)
            for other in self.blocks:
                if other.key == "status":
                    widgets.extend(other.widgets)
        for widget in widgets:
            if widget is None or not self._alive(widget):
                continue
            try:
                if not widget.winfo_ismapped():
                    continue
                rx = int(widget.winfo_rootx())
                ry = int(widget.winfo_rooty())
                rw = int(widget.winfo_width())
                rh = int(widget.winfo_height())
            except tk.TclError:
                continue
            if rw <= 1 or rh <= 1:
                continue
            regions.append((rx, ry, rx + rw, ry + rh))
        if not regions:
            return None
        return (
            min(r[0] for r in regions),
            min(r[1] for r in regions),
            max(r[2] for r in regions),
            max(r[3] for r in regions),
        )

    def _highlight(self, block):
        if self._drop_target is block:
            return
        previous = self._drop_target
        self._drop_target = block
        for target in (previous, block):
            if target is None or not target.chrome:
                continue
            header = target.chrome.get("header")
            if header is None:
                continue
            try:
                if target is block:
                    header.configure(highlightthickness=2, highlightbackground="white")
                else:
                    header.configure(highlightthickness=0)
            except tk.TclError:
                pass

    def _show_ghost(self, source_key):
        self._hide_ghost()
        title = ""
        for block in self.blocks:
            if block.key == source_key:
                title = self._bar_title(block)
                break
        root = self.root
        if not self._alive(root):
            return
        try:
            ghost = tk.Toplevel(root)
            ghost.overrideredirect(True)
            ghost.attributes("-topmost", True)
            tk.Label(ghost, text=title, bd=1, relief="solid", padx=6, pady=2).pack()
            self._ghost = ghost
        except tk.TclError:
            self._ghost = None

    def _move_ghost(self, x, y):
        ghost = self._ghost
        if ghost is None:
            return
        try:
            ghost.geometry("+%s+%s" % (int(x) + 12, int(y) + 12))
        except tk.TclError:
            self._ghost = None

    def _hide_ghost(self):
        ghost = self._ghost
        self._ghost = None
        if ghost is None:
            return
        try:
            ghost.destroy()
        except tk.TclError:
            pass

    def _forget(self, widget):
        if not self._alive(widget):
            return
        try:
            mgr = widget.winfo_manager()
            if mgr == "grid":
                widget.grid_forget()
            elif mgr == "pack":
                widget.pack_forget()
            elif mgr == "place":
                widget.place_forget()
        except tk.TclError:
            pass

    def _pick_update_widget(self):
        """Remember which Update widget EDMC is showing, before we forget them.

        EDMC grids both the plain and themed Update widgets and lets the theme
        pick one. Reading the mapping before layout keeps the right one.
        """
        self._update_pick = None
        for block in self.blocks:
            if block.kind != "update":
                continue
            for widget in block.widgets:
                if self._alive(widget) and self._is_mapped(widget):
                    self._update_pick = widget
                    return

    def _active_update_widget(self, block):
        """The Update button EDMC is actually showing for the current theme."""
        pick = self._update_pick
        if pick is not None and self._alive(pick) and pick in block.widgets:
            return pick
        dark = self._theme_index() != 0
        wanted = "themed_update_button" if dark else "update_button"
        fallback = None
        for widget in block.widgets:
            if not self._alive(widget):
                continue
            if self._widget_name(widget) == wanted:
                return widget
            if fallback is None:
                fallback = widget
        return fallback

    def _theme_index(self):
        try:
            from config import config
            return int(config.get_int("theme") or 0)
        except Exception:
            return 0

    def _alive(self, widget):
        if widget is None:
            return False
        try:
            return bool(widget.winfo_exists())
        except tk.TclError:
            return False

    def _is_mapped(self, widget):
        if not self._alive(widget):
            return False
        try:
            return bool(widget.winfo_ismapped())
        except tk.TclError:
            return False

    def _widget_name(self, widget):
        try:
            return str(widget.winfo_name())
        except Exception:
            return ""
