"""Settings tab for layout, visibility, colors, and opacity.

The tab is rebuilt every time EDMC opens File > Settings. Widget variables
are stored on the frame so they stay alive until EDMC destroys that frame.
"""

from __future__ import annotations

import sys
import tkinter as tk
from tkinter import colorchooser, filedialog, ttk
from tkinter import font as tkfont

try:
    from .dbui_math import (
        DEFAULT_DARK_HIGHLIGHT,
        DEFAULT_DARK_TEXT,
        clean_color,
    )
    from .dbui_windows import front_dialog_parent
except ImportError:
    from dbui_math import (
        DEFAULT_DARK_HIGHLIGHT,
        DEFAULT_DARK_TEXT,
        clean_color,
    )
    from dbui_windows import front_dialog_parent


def build_settings(parent, engine):
    """Build the preferences frame EDMC expects from plugin_prefs."""
    import myNotebook as nb

    frame = nb.Frame(parent)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)

    # EDMC sizes the Settings dialog to its tallest tab. Cap this tab and
    # scroll its content so the dialog's OK button stays on screen.
    canvas = tk.Canvas(frame, highlightthickness=0, bd=0, relief="flat", width=520, height=300)
    scrollbar = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")
    content = nb.Frame(canvas)
    content.columnconfigure(0, weight=1)
    window_id = canvas.create_window((0, 0), window=content, anchor="nw")
    background = _settings_background()
    if background:
        canvas.configure(bg=background)
    cap = _settings_cap(frame)
    row = 1

    variables = []
    row = _panel_settings(nb, content, engine, row, variables)

    row = _heading(nb, content, row, "Show in the main window")
    grid = _row_frame(content, row)
    row += 1
    hidden = set(engine.state.get("hidden") or [])
    checks = []
    blocks = list(engine.blocks)
    if not blocks:
        nb.Label(grid, text="Nothing found yet. Press Rescan add-ons below.").grid(sticky="w")
    half = (len(blocks) + 1) // 2
    for number, block in enumerate(blocks):
        variable = tk.BooleanVar(value=block.key not in hidden)
        variables.append(variable)
        checks.append((block.key, variable))
        nb.Checkbutton(
            grid,
            text=block.title,
            variable=variable,
            command=lambda key=block.key, var=variable: engine.set_visible(key, bool(var.get())),
        ).grid(row=number % half, column=number // half, sticky="w", padx=(0, 32), pady=1)

    row = _heading(nb, content, row, "Colors")
    # Building the radios and the color fields must not push Appearance's
    # colors onto the main window. A shared theme variable can notify the
    # other tab while these widgets are created.
    frame._ui_customizer_suppress = True
    dialog = _appearance_dialog(frame)
    theme_var = _theme_variable(dialog)
    variables.append(theme_var)
    theme_default, theme_dark, theme_transparent = _theme_ids()
    themes = _row_frame(content, row)
    row += 1
    theme_choices = [("Default", theme_default), ("Dark", theme_dark)]
    if sys.platform == "win32":
        theme_choices.append(("Transparent", theme_transparent))
    for number, (label, value) in enumerate(theme_choices):
        nb.Radiobutton(
            themes,
            text=label,
            variable=theme_var,
            value=value,
            command=lambda: _theme_picked(frame),
        ).grid(row=0, column=number, sticky="w", padx=(0, 16), pady=1)

    normal_var = tk.StringVar(value=engine.appearance_color(0))
    highlight_var = tk.StringVar(value=engine.appearance_color(1))
    variables.extend((normal_var, highlight_var))
    color_vars = (normal_var, highlight_var)
    # The samples show the color on EDMC's dark background. A click opens the color chooser.
    colors = _row_frame(content, row)
    row += 1
    previews = []
    for index, (label, sample) in enumerate((("Normal text", "Station"), ("Highlighted text", "Hutton Orbital"))):
        nb.Label(colors, text=label, anchor="w").grid(row=index, column=0, sticky="w", padx=(0, 12), pady=2)
        nb.EntryMenu(colors, textvariable=color_vars[index], width=12).grid(
            row=index, column=1, sticky="w", padx=(0, 8), pady=2
        )
        preview = tk.Button(
            colors,
            text=sample,
            width=16,
            background="grey4",
            activebackground="grey4",
            command=lambda which=index: _pick_appearance(engine, frame, which, color_vars),
        )
        preview.grid(row=index, column=2, sticky="w", pady=2)
        previews.append(preview)
    previews = tuple(previews)

    actions = _row_frame(content, row)
    row += 1
    nb.Button(
        actions, text="Apply colors", command=lambda: _apply_appearance(engine, frame, color_vars)
    ).pack(side="left", padx=(0, 6), pady=(4, 0))
    nb.Button(
        actions, text="Default colors", command=lambda: _restore_appearance_defaults(engine, frame, color_vars)
    ).pack(side="left", pady=(4, 0))

    for variable in color_vars:
        variable.trace_add("write", lambda *_args: _colors_edited(frame))

    row = _heading(nb, content, row, "Window opacity")
    fade = _row_frame(content, row)
    row += 1

    opacity = tk.IntVar(value=int(engine.state.get("opacity") or 100))
    variables.append(opacity)
    # Building the scale, and Reset, both write the variable. Those writes
    # must not mark the opacity as a commander choice.
    frame._ui_customizer_suppress = True
    scale = ttk.Scale(
        fade,
        from_=15,
        to=100,
        orient="horizontal",
        length=220,
        variable=opacity,
        command=lambda value: _opacity_moved(engine, frame, value),
    )
    scale.grid(row=0, column=0, sticky="w")
    scale.bind("<ButtonRelease-1>", lambda _event: _opacity_released(engine, frame))
    opacity_value = nb.Label(fade, text="%d%%" % opacity.get(), anchor="w")
    opacity_value.grid(row=0, column=1, sticky="w", padx=(8, 0))
    frame._ui_customizer_suppress = False

    row = _heading(nb, content, row, "Layout")
    layout = _row_frame(content, row)
    nb.Button(layout, text="Reset layout", command=lambda: _reset(engine, frame)).pack(side="left", padx=(0, 6))
    nb.Button(layout, text="Rescan add-ons", command=engine.rescan).pack(side="left")
    row += 1
    nb.Label(
        content, text="To move add-ons, click Edit layout in the main window.", anchor="w"
    ).grid(row=row, column=0, columnspan=3, sticky="w", padx=24, pady=(4, 8))

    # Keep the Tcl variables alive for as long as EDMC keeps this frame.
    frame._ui_customizer_vars = variables
    frame._ui_customizer_form = {
        "checks": checks,
        "colors": color_vars,
        "opacity": opacity,
        "panel": content.panel_var,
        "opacity_label": opacity_value,
        "theme": theme_var,
        "previews": previews,
    }
    _sync_preview(frame)
    _arm_color_buttons(engine, frame, dialog, color_vars)
    engine._visibility_listener = lambda: _sync_checks(engine, frame)

    def _forget_listener(event, owner=frame, callback=engine._visibility_listener):
        if event.widget is owner and engine._visibility_listener is callback:
            engine._visibility_listener = None

    frame.bind("<Destroy>", _forget_listener, add="+")
    _finish_scroll(frame, canvas, content, scrollbar, window_id, cap)
    return frame


def choose_picture(engine, parent):
    """Let the commander pick the picture for the panel's portrait."""
    with front_dialog_parent(parent) as owner:
        path = filedialog.askopenfilename(
            parent=owner,
            title="Portrait picture",
            filetypes=[("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("All files", "*.*")],
        )
    if path:
        engine.set_panel_option("panel_picture", path)


def _heading(nb, content, row, text, above=14):
    """A bold section title. Returns the next free row."""
    font = tkfont.nametofont("TkDefaultFont").copy()
    font.configure(weight="bold")
    label = nb.Label(content, text=text, anchor="w", font=font)
    label.bold_font = font  # Tk drops a font nobody holds on to
    label.grid(row=row, column=0, columnspan=3, sticky="w", padx=8, pady=(above, 2))
    return row + 1


def _row_frame(content, row):
    """An indented strip for widgets that sit side by side."""
    # A plain tk.Frame would paint the gray system button face on the white
    # settings page. Use the notebook frame style EDMC already configured.
    if sys.platform == "win32":
        frame = ttk.Frame(content, style="nb.TFrame")
    else:
        frame = ttk.Frame(content)
    frame.grid(row=row, column=0, columnspan=3, sticky="w", padx=(24, 8), pady=1)
    return frame


def _panel_settings(nb, content, engine, row, variables):
    """The enhanced commander panel and its options. Returns the next free row."""
    row = _heading(nb, content, row, "Commander panel", 6)
    panel = tk.BooleanVar(value=bool(engine.state.get("panel")))
    motion = tk.BooleanVar(value=bool(engine.state.get("panel_motion", True)))
    white = tk.BooleanVar(value=bool(engine.state.get("panel_white")))
    variables.extend((panel, motion, white))
    content.panel_var = panel
    nb.Checkbutton(
        content,
        text="Enhanced commander panel: your bounty, crime levels, carriers and target",
        variable=panel,
        command=lambda: engine.set_panel(panel.get()),
    ).grid(row=row, column=0, columnspan=3, sticky="w", padx=(24, 8), pady=1)
    options = _row_frame(content, row + 1)
    options.grid_configure(padx=(44, 8))
    nb.Checkbutton(
        options, text="Animations", variable=motion,
        command=lambda: engine.set_panel_option("panel_motion", motion.get()),
    ).pack(side="left", padx=(0, 16))
    nb.Checkbutton(
        options, text="White helmet, like 1984", variable=white,
        command=lambda: engine.set_panel_option("panel_white", white.get()),
    ).pack(side="left")
    pictures = _row_frame(content, row + 2)
    pictures.grid_configure(padx=(44, 8), pady=(2, 0))
    nb.Button(
        pictures, text="Use my own picture", command=lambda: choose_picture(engine, content.winfo_toplevel())
    ).pack(side="left", padx=(0, 6))
    nb.Button(
        pictures, text="Back to the helmet", command=lambda: engine.set_panel_option("panel_picture", "")
    ).pack(side="left")
    return row + 3


def _settings_background():
    """The notebook page color, so the canvas does not paint over the theme."""
    try:
        style = ttk.Style()
        return style.lookup("nb.TFrame", "background") or style.lookup("TFrame", "background") or None
    except tk.TclError:
        return None


def _settings_cap(frame) -> int:
    """A tab height that leaves room for the dialog's own buttons."""
    try:
        screen_height = int(frame.winfo_toplevel().winfo_screenheight())
    except (tk.TclError, ValueError):
        screen_height = 1080
    return max(300, min(600, screen_height - 480))


def _finish_scroll(frame, canvas, content, scrollbar, window_id, cap) -> None:
    """Size the canvas to the content, up to the cap, and wire the scrollbar."""
    def _resize(event=None):
        if event is None:
            content.update_idletasks()
        width = canvas.winfo_width()
        if width <= 1:
            width = max(1, content.winfo_reqwidth())
        needed = content.winfo_reqheight()
        height = min(max(needed, 1), cap)
        if int(canvas.cget("height")) != height:
            canvas.configure(height=height)
        canvas.itemconfigure(window_id, width=width)
        canvas.configure(scrollregion=(0, 0, width, needed))
        if needed > max(height, canvas.winfo_height()):
            scrollbar.grid()
        else:
            scrollbar.grid_remove()
            canvas.yview_moveto(0)

    content.update_idletasks()
    _resize()
    content.bind("<Configure>", _resize, add="+")
    canvas.bind("<Configure>", _resize, add="+")
    _bind_wheel(frame, canvas)
    frame._ui_customizer_canvas = canvas


def _bind_wheel(widget, canvas) -> None:
    """Scroll this tab when the wheel is used over any of its widgets."""
    widget.bind("<MouseWheel>", lambda event: _wheel(canvas, event), add="+")
    widget.bind("<Button-4>", lambda _event: canvas.yview_scroll(-1, "units"), add="+")
    widget.bind("<Button-5>", lambda _event: canvas.yview_scroll(1, "units"), add="+")
    for child in widget.winfo_children():
        _bind_wheel(child, canvas)


def _wheel(canvas, event) -> None:
    delta = int(getattr(event, "delta", 0) or 0)
    if delta:
        canvas.yview_scroll(-1 if delta > 0 else 1, "units")


def _sync_checks(engine, frame) -> None:
    """Match the checklist to the saved on/off state without clicking the boxes."""
    form = getattr(frame, "_ui_customizer_form", None)
    if not form:
        return
    try:
        if not frame.winfo_exists():
            return
    except tk.TclError:
        return
    hidden = set(engine.state.get("hidden") or [])
    frame._ui_customizer_suppress = True
    try:
        for key, variable in form["checks"]:
            variable.set(key not in hidden)
    finally:
        frame._ui_customizer_suppress = False


def _appearance_dialog(widget):
    """The open Settings window, which owns Appearance's color list."""
    current = widget
    for _step in range(8):
        if current is None:
            return None
        colors = getattr(current, "theme_colors", None)
        changed = getattr(current, "themevarchanged", None)
        if isinstance(colors, list) and len(colors) >= 2 and callable(changed):
            return current
        current = getattr(current, "master", None)
    return _toplevel_appearance_dialog(widget)


def _toplevel_appearance_dialog(widget):
    """The open Settings window, even when this frame is not inside it."""
    if widget is None:
        return None
    try:
        current = widget.winfo_toplevel()
        real = current
        while getattr(real, "master", None) is not None:
            real = real.master
        names = real.tk.splitlist(real.tk.call("winfo", "children", real))
    except tk.TclError:
        return None
    for name in names:
        try:
            child = real.nametowidget(name)
        except tk.TclError:
            continue
        colors = getattr(child, "theme_colors", None)
        changed = getattr(child, "themevarchanged", None)
        if isinstance(colors, list) and len(colors) >= 2 and callable(changed):
            return child
    return None


def _chooser_parent(frame, dialog):
    """The color popup when this form set one. Otherwise the Settings window."""
    parent = getattr(frame, "_ui_customizer_chooser_parent", None)
    if parent is not None:
        try:
            if parent.winfo_exists():
                return parent
        except tk.TclError:
            pass
    if dialog is not None:
        return dialog
    return frame


def _theme_ids():
    """Appearance's theme numbers. 0 is Default, 1 is Dark, 2 is Transparent."""
    try:
        import theme as theme_mod
        return theme_mod.THEME_DEFAULT, theme_mod.THEME_DARK, theme_mod.THEME_TRANSPARENT
    except Exception:
        return 0, 1, 2


def _theme_variable(dialog):
    """The Appearance tab's theme variable, so both tabs stay on the same choice."""
    theme_var = getattr(dialog, "theme", None) if dialog is not None else None
    if theme_var is not None and hasattr(theme_var, "get") and hasattr(theme_var, "set"):
        return theme_var
    return tk.IntVar(value=_configured_theme())


def _configured_theme() -> int:
    try:
        from config import config
        return int(config.get_int("theme") or 0)
    except Exception:
        return 0


def _refresh_color_vars(engine, frame, color_vars) -> None:
    frame._ui_customizer_suppress = True
    try:
        color_vars[0].set(engine.appearance_color(0))
        color_vars[1].set(engine.appearance_color(1))
    finally:
        frame._ui_customizer_suppress = False


def _apply_appearance(engine, frame, color_vars) -> None:
    """Write the two entries into Appearance's list and repaint."""
    dialog = _appearance_dialog(frame)
    colors = (clean_color(color_vars[0].get()), clean_color(color_vars[1].get()))
    engine.commit_appearance(dialog, colors)
    _refresh_color_vars(engine, frame, color_vars)
    _sync_preview(frame)


def _pick_appearance(engine, frame, index: int, color_vars) -> None:
    """Open the color chooser on the Settings window and store the choice.

    The chooser is parented to Settings, which already holds the grab.
    """
    dialog = _appearance_dialog(frame)
    current = clean_color(color_vars[index].get()) or None
    if dialog is not None:
        try:
            stored = dialog.theme_colors[index]
        except (tk.TclError, IndexError, TypeError):
            stored = ""
        current = clean_color(stored) or current
    title = ("Normal text", "Highlighted text")[index]
    parent = _chooser_parent(frame, dialog)
    try:
        with front_dialog_parent(parent) as owner:
            _rgb, chosen = colorchooser.askcolor(color=current or None, parent=owner, title=title)
    except tk.TclError:
        return
    if not chosen:
        return
    colors = [clean_color(color_vars[0].get()), clean_color(color_vars[1].get())]
    colors[index] = clean_color(chosen)
    engine.commit_appearance(dialog, colors)
    _refresh_color_vars(engine, frame, color_vars)
    _sync_preview(frame)


def _arm_color_buttons(engine, frame, dialog, color_vars) -> None:
    """Keep Appearance's color samples clickable and pointed at this chooser."""
    if dialog is None:
        return
    for index, name in ((0, "theme_button_0"), (1, "theme_button_1")):
        button = getattr(dialog, name, None)
        if button is None:
            continue
        _configure_quiet(
            button,
            state="normal",
            command=lambda which=index: _pick_appearance(engine, frame, which, color_vars),
        )
    if getattr(dialog, "_uicust_color_armed", False):
        return
    dialog._uicust_color_armed = True

    def _restore(*_args, owner=dialog):
        try:
            if owner.winfo_exists():
                owner.after(1, lambda: _enable_theme_buttons(owner))
        except tk.TclError:
            return

    try:
        dialog.theme.trace_add("write", _restore)
    except (tk.TclError, AttributeError):
        pass
    # Settings calls themevarchanged after every plugin tab is built, and
    # that call disables these samples. Put them back once this call returns.
    try:
        dialog.after(1, lambda owner=dialog: _enable_theme_buttons(owner))
    except tk.TclError:
        return


def _enable_theme_buttons(dialog) -> None:
    """Appearance disables its color samples on the Default theme. Leave them on."""
    if dialog is None:
        return
    for name in ("theme_button_0", "theme_button_1"):
        _configure_quiet(getattr(dialog, name, None), state="normal")


def _restore_appearance_defaults(engine, frame, color_vars) -> None:
    """Put Normal text and Highlighted text back to Appearance's built-in colors."""
    frame._ui_customizer_suppress = True
    try:
        color_vars[0].set(DEFAULT_DARK_TEXT)
        color_vars[1].set(DEFAULT_DARK_HIGHLIGHT)
    finally:
        frame._ui_customizer_suppress = False
    dialog = _appearance_dialog(frame)
    engine.commit_appearance(dialog, (DEFAULT_DARK_TEXT, DEFAULT_DARK_HIGHLIGHT))
    _refresh_color_vars(engine, frame, color_vars)
    _sync_preview(frame)


def _theme_picked(frame) -> None:
    """Keep Appearance's sample and radios in step. The window theme changes on OK."""
    if getattr(frame, "_ui_customizer_suppress", False):
        return
    dialog = _appearance_dialog(frame)
    if dialog is not None:
        changed = getattr(dialog, "themevarchanged", None)
        if callable(changed):
            try:
                changed()
            except tk.TclError:
                pass
    _sync_preview(frame)


def _colors_edited(frame) -> None:
    """Typing a color updates Appearance's list and both samples."""
    if getattr(frame, "_ui_customizer_suppress", False):
        return
    form = getattr(frame, "_ui_customizer_form", None)
    if not form:
        return
    _push_dialog_colors(_appearance_dialog(frame), form["colors"])
    _sync_preview(frame)


def _push_dialog_colors(dialog, color_vars) -> None:
    """Write both colors into the open Appearance tab when each one is valid."""
    if dialog is None:
        return
    colors = [clean_color(color_vars[0].get()), clean_color(color_vars[1].get())]
    if not colors[0] or not colors[1]:
        return
    try:
        dialog.theme_colors[0] = colors[0]
        dialog.theme_colors[1] = colors[1]
        dialog.themevarchanged()
    except tk.TclError:
        return


def _sync_preview(frame) -> None:
    """Paint the Station and Hutton Orbital sample, and follow the theme choice."""
    form = getattr(frame, "_ui_customizer_form", None)
    if not form:
        return
    colors = form["colors"]
    foregrounds = (
        clean_color(colors[0].get()) or DEFAULT_DARK_TEXT,
        clean_color(colors[1].get()) or DEFAULT_DARK_HIGHLIGHT,
    )
    for button, foreground in zip(form["previews"], foregrounds):
        _configure_quiet(
            button,
            foreground=foreground,
            background="grey4",
            activebackground="grey4",
            state="normal",
        )
    _enable_theme_buttons(_appearance_dialog(frame))


def _configure_quiet(widget, **options) -> None:
    if widget is None:
        return
    try:
        if widget.winfo_exists():
            widget.configure(**options)
    except tk.TclError:
        return


def _opacity_moved(engine, frame, value) -> None:
    """Preview opacity while the slider moves. Ignore writes made by the form."""
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return
    form = getattr(frame, "_ui_customizer_form", None)
    if form and form.get("opacity_label") is not None:
        _configure_quiet(form["opacity_label"], text="%d%%" % number)
    if getattr(frame, "_ui_customizer_suppress", False):
        return
    engine.set_opacity(number, True, save=False)


def _opacity_released(engine, frame) -> None:
    if getattr(frame, "_ui_customizer_suppress", False):
        return
    engine.save()


def _reset(engine, frame) -> None:
    """Restore the stock layout and update the open form without toggling checks."""
    engine.reset()
    form = getattr(frame, "_ui_customizer_form", None)
    if not form:
        return
    frame._ui_customizer_suppress = True
    try:
        for _key, variable in form["checks"]:
            variable.set(True)
        form["colors"][0].set(engine.appearance_color(0))
        form["colors"][1].set(engine.appearance_color(1))
        form["opacity"].set(int(engine.state.get("opacity") or 100))
        form["panel"].set(bool(engine.state.get("panel")))
        _configure_quiet(form.get("opacity_label"), text="%d%%" % int(engine.state.get("opacity") or 100))
    finally:
        frame._ui_customizer_suppress = False
    _sync_preview(frame)
