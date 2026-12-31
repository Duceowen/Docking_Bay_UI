"""Docking Bay UI - the enhanced commander panel.

One canvas that replaces the five commander lines and the Edit layout, Update
and status lines. Everything is laid out on a 440 unit wide drawing and scaled
to the width EDMC gives it. Pillow, which EDMC ships with, draws the parts that
need smooth edges: the turning helmet and the law icons.
"""

from __future__ import annotations

import math
import re
import sys
import time
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk

try:
    from .dbui_journal import LEVELS, OWN, SQUADRON, level
except ImportError:
    from dbui_journal import LEVELS, OWN, SQUADRON, level

WIDE, HIGH = 440, 248
FRAME_MS = 90        # while the portrait turns
STILL_MS = 400       # with animations off
SMOOTH = 3           # pictures are drawn this many times larger, then shrunk

RANKS = (
    "Harmless", "Mostly Harmless", "Novice", "Competent", "Expert", "Master", "Dangerous",
    "Deadly", "Elite", "Elite I", "Elite II", "Elite III", "Elite IV", "Elite V",
)
SUITS = {"tacticalsuit": "dominator", "utilitysuit": "maverick", "explorationsuit": "artemis"}
LAW_WORDS = {
    "": "", "None": "UNKNOWN", "Unknown": "UNKNOWN", "WantedEnemy": "WANTED ENEMY", "Enemy": "ENEMY POWER",
    "IllegalCargo": "ILLEGAL CARGO", "PassengerWanted": "WANTED PASSENGER",
}
ICONS = ("local", "power", "pf", "cargo", "passengers")

DOCKED, LANDED, SUPERCRUISE, IN_DANGER = 0x1, 0x2, 0x10, 0x400000


def law_word(status):
    """The game's own word for a legal state, in capitals: WantedEnemy, IllegalCargo..."""
    if status in LAW_WORDS:
        return LAW_WORDS[status]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", status).upper()


# -- shapes ------------------------------------------------------------------

def _egg(wide, high, deep, chin, drop=0.0, count=20):
    points = []
    for number in range(count):
        a = (number + 0.5) * 2 * math.pi / count
        y = -math.copysign(abs(math.cos(a)) ** 0.92, math.cos(a))
        x = math.copysign(abs(math.sin(a)) ** 0.8, math.sin(a))
        points.append((wide * x * (1 - chin * max(0, y) ** 1.6), high * y + drop, deep))
    return points


VISOR = _egg(0.7, 0.9, 0.8, 0.36)
RIM = _egg(0.8, 1.0, 0.7, 0.33)
MIDDLE = _egg(0.93, 1.13, 0.1, 0.3, -0.04)
BACK = _egg(0.7, 0.86, -0.62, 0.2, -0.06)
SHOULDERS = [(-1.55, 1.95, 0.2), (-1.35, 1.4, 0.2), (-0.62, 1.12, 0.25), (0.62, 1.12, 0.25), (1.35, 1.4, 0.2), (1.55, 1.95, 0.2)]
COLLAR = [(-0.6, 0.95, 0.4), (-0.72, 1.2, 0.35), (0, 1.36, 0.45), (0.72, 1.2, 0.35), (0.6, 0.95, 0.4)]
EAR = [(0.96, -0.2, 0.25), (1.08, -0.12, 0.18), (1.08, 0.3, 0.12), (0.92, 0.4, 0.25), (0.82, 0.3, 0.42), (0.84, -0.12, 0.42)]

GUN = [(-1.15, -.12), (-.75, -.16), (-.7, -.24), (.25, -.24), (.3, -.15), (1.2, -.15), (1.2, -.03), (.3, -.01), (.28, .1),
       (-.05, .1), (.02, .46), (-.2, .46), (-.28, .1), (-.42, .1), (-.5, .38), (-.68, .38), (-.62, .08), (-.75, .06), (-1.15, .24)]
CUTTER = [(-1, -.42), (.3, -.42), (.45, -.26), (.8, -.24), (.8, 0), (.45, .02), (.3, .16), (-.36, .16), (-.5, .85), (-.88, .85),
          (-.78, .14), (-1, .04)]
LEAVES = [[(0, .62), (-.3, .22), (-.95, .02), (-.72, .46), (-.3, .68)], [(0, .28), (.3, -.16), (.98, -.34), (.74, .12), (.3, .38)],
          [(0, -.05), (-.3, -.5), (0, -1.15), (.3, -.5)]]


def _hull(points):
    points = sorted(points)

    def half(source):
        out = []
        for p in source:
            while len(out) > 1 and (
                (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) <= (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])
            ):
                out.pop()
            out.append(p)
        return out[:-1]

    return half(points) + half(reversed(points))


class Pen:
    """Lines and filled shapes on a Pillow picture, in drawing units."""

    def __init__(self, image, scale, x=0.0, y=0.0):
        self.draw, self.scale, self.x, self.y = ImageDraw.Draw(image), scale, x, y

    def _at(self, points):
        return [((px + self.x) * self.scale, (py + self.y) * self.scale) for px, py in points]

    def line(self, points, color, width):
        self.draw.line(self._at(points), fill=color, width=max(1, round(width * self.scale)), joint="curve")

    def shape(self, points, fill, color=None, width=1.0):
        if fill:
            self.draw.polygon(self._at(points), fill=fill)
        if color:
            self.line(list(points) + [points[0], points[1]], color, width)

    def circle(self, x, y, radius, fill=None, color=None, width=1.0):
        (left, top), (right, bottom) = self._at([(x - radius, y - radius), (x + radius, y + radius)])
        self.draw.ellipse(
            (left, top, right, bottom), fill=fill, outline=color, width=max(1, round(width * self.scale))
        )

    def arc(self, radius, start, end, color, width):
        r = radius + width / 2
        (left, top), (right, bottom) = self._at([(-r, -r), (r, r)])
        self.draw.arc((left, top, right, bottom), start, end, fill=color, width=max(1, round(width * self.scale)))


def draw_helmet(pen, yaw, pitch, main, soft, back, glass, lit):
    """The flight suit helmet, a nod to the wireframe ships of 1984."""

    def at(point, a, b):
        x = point[0] * math.cos(a) + point[2] * math.sin(a)
        z = -point[0] * math.sin(a) + point[2] * math.cos(a)
        y, deep = point[1] * math.cos(b) - z * math.sin(b), point[1] * math.sin(b) + z * math.cos(b)
        k = 34 * 6 / (6 - deep)
        return 50 + x * k, 45 + y * k

    def turn(points):
        return [at(p, yaw, pitch) for p in points]

    def body(points):
        return [at(p, yaw * 0.2, 0) for p in points]

    pen.shape(body(SHOULDERS), back, main, 1.6)
    for side in (-1, 1):
        pen.line(body([(0.95 * side, 1.27, 0.25), (0.55 * side, 1.95, 0.3)]), soft, 1.2)
    pen.shape(body(COLLAR), back, main, 1.4)
    pen.shape(_hull(turn(VISOR + RIM + MIDDLE + BACK)), back, main, 2)
    for number in (1, 3, 6, 8, 11, 13, 16, 18):
        pen.line(turn([RIM[number], MIDDLE[number]]), soft, 1.1)
    for side in (-1, 1):
        pen.shape(turn([(x * side, y, z) for x, y, z in EAR]), back, main, 1.4)
    pen.shape(turn(RIM), back, main, 1.6)
    pen.shape(turn(VISOR), glass, main, 1.6)
    if not lit:
        pen.shape(turn([(0.12, -0.42, 0.8), (0.19, -0.5, 0.8), (0.25, -0.4, 0.8), (0.18, -0.31, 0.8)]), "#ffffff")
        pen.line(turn([(-0.5, -0.36, 0.8), (-0.56, -0.08, 0.8), (-0.5, 0.16, 0.8)]), soft, 1.6)


def draw_suit(pen, kind, yaw, clock, main, soft, back, hot):
    """What the suit is for: rifles, a cutter or a plant."""

    def at(x, y, z):
        wide = x * math.cos(yaw) + z * math.sin(yaw)
        k = 34 * 6 / (6 - (-x * math.sin(yaw) + z * math.cos(yaw)))
        return 50 + wide * k, 50 + y * k

    def solid(points, z=0.0, deep=0.13):
        far = [at(x, y, z - deep) for x, y in points]
        near = [at(x, y, z + deep) for x, y in points]
        pen.shape(far, back, soft, 1.1)
        for a, b in zip(far, near):
            pen.line([a, b], soft, 1)
        pen.shape(near, back, main, 1.8)

    def line(points, color, width, z=0.14):
        pen.line([at(x, y, z) for x, y in points], color, width)

    if kind == "dominator":
        for side in (-1, 1):
            c, s = math.cos(0.72), math.sin(0.72)
            solid([(side * (x * c + y * s), -x * s + y * c) for x, y in GUN], 0.2 * side)
    elif kind == "maverick":
        tip = 1.32 + 0.1 * math.sin(clock * 23)
        line([(0.82, -0.12), (tip, -0.12)], hot, 3)
        for x, y in ((0.12, -0.34), (0.16, -0.1), (0.1, 0.12)):
            line([(tip - 0.05, -0.12), (tip + x, y)], hot, 1.4)
        solid(CUTTER)
        line([(-0.8, -0.24), (0.1, -0.24)], soft, 1.5)
        line([(-0.8, -0.08), (0.1, -0.08)], soft, 1.5)
    else:
        w = 0.05 * math.sin(clock * 1.1)
        line([(0, 1.02), (0, 0.6), (w * 0.5, 0.1), (w, -0.1)], main, 2.4, 0)
        for leaf, z in zip(LEAVES, (-0.1, 0.1, 0)):
            solid([(x + w * (1 - y) * 0.5, y) for x, y in leaf], z, 0.05)
        line([(0, 0.6), (-0.62, 0.22)], soft, 1.3)
        line([(0, 0.26), (0.68, -0.12)], soft, 1.3)
        line([(w * 0.5, -0.1), (w, -0.85)], soft, 1.3)
        solid([(-0.62, 1.12), (-0.34, 0.92), (0.34, 0.92), (0.62, 1.12)], 0.1, 0.1)


def draw_law(pen, kind, amount, on, off):
    """One of the game's law icons around 0,0. Rings have five parts, one per level."""
    r = 12.5
    color, w = (on if amount else off), r * 0.13

    def scaled(points):
        return [(x * r, y * r) for x, y in points]

    def bang(drop):
        pen.shape(scaled([(-.13, -.32 + drop), (.13, -.32 + drop), (.06, .2 + drop), (-.06, .2 + drop)]), color)
        pen.circle(0, (0.42 + drop) * r, r * 0.11, fill=color)

    if kind in ("local", "power", "pf"):
        for part in range(5):
            lit = part < amount
            pen.arc(r * 0.93, -82 + 72 * part, -26 + 72 * part, on if lit else off, r * (0.17 if lit else 0.12))
    if kind == "local":
        pen.circle(0, 0, r * 0.38 + w / 2, color=color, width=w)
        for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            pen.line(scaled([(x * 0.26, y * 0.26), (x * 0.55, y * 0.55)]), color, w)
    elif kind == "power":
        star = []
        for number in range(16):
            a, size = number * math.pi / 8, 0.38 if number % 2 else 0.55
            star.append((size * math.sin(a), -size * math.cos(a)))
        pen.shape(scaled(star), on if amount else None, color, w)
    elif kind == "pf":
        for m in (-1, 1):
            wing = [(-.62 * m, -.5), (-.62 * m, -.02), (-.09 * m, .52), (-.09 * m, .02)]
            pen.shape(scaled(wing), on if amount else None, color, w * 0.6)
        pen.circle(0, -0.1 * r, r * 0.12, fill=color)
    elif kind == "cargo":
        can = [(-.62, -.68), (-.28, -.95), (.28, -.95), (.62, -.68), (.62, .68), (.28, .95), (-.28, .95), (-.62, .68)]
        pen.shape(scaled(can), None, color, w)
        pen.line(scaled([(-.62, -.68), (-.28, -.46), (.28, -.46), (.62, -.68)]), color, w)
        bang(0.12)
    elif kind == "passengers":
        pen.shape(scaled([(-1, -.52), (1, -.52), (1, .72), (-1, .72)]), None, color, w)
        pen.line(scaled([(-.32, -.52), (-.32, -.82), (.32, -.82), (.32, -.52)]), color, w)
        for x in (-.66, .66):
            pen.line(scaled([(x, -.52), (x, .72)]), color, w * 0.7)
        bang(0.02)


# -- the panel ---------------------------------------------------------------

class CommanderPanel:
    """Draws itself again when something it shows changes. The portrait moves on its own."""

    def __init__(self, engine, host, on_edit):
        self.engine, self.on_edit = engine, on_edit
        self.widget = c = tk.Canvas(host, name="uicust_panel", highlightthickness=0, bd=0, takefocus=0)
        self.zones = []  # (left, top, right, bottom, what, action, tip) in pixels
        self.hot = None
        self.note, self.note_until = "", 0.0
        self.shown = None  # what the canvas was last drawn from
        self.status = {}   # the game's latest Status.json
        self.view = {}
        self.view_at = 0.0
        self.job = None
        self.fonts = {}
        self.head = self.icons = None
        self.head_key = self.icons_key = None
        self.picture_key, self.picture = None, None
        self.born = time.time()
        self.unit = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        families = set(tkfont.families())
        self.caps = "Euro Caps" if "Euro Caps" in families else "Bahnschrift" if "Bahnschrift" in families else ""
        self.body = "Segoe UI" if "Segoe UI" in families else tkfont.nametofont("TkDefaultFont").actual("family")
        self.scale = self.unit / 22
        c.configure(width=self.unit * 20, height=round(HIGH * self.scale))
        c.bind("<Configure>", self._resized)
        c.bind("<Motion>", self._moved)
        c.bind("<Leave>", lambda _e: self._point_at(None))
        c.bind("<Button-1>", self._clicked)
        c.bind("<Button-3>", self._menu)
        c.bind("<Map>", lambda _e: self.start())

    # -- life ----------------------------------------------------------------

    def start(self):
        if self.job is None:
            self._tick()

    def _tick(self):
        self.job = None
        try:
            if not self.widget.winfo_exists() or self.widget.winfo_manager() == "":
                return  # taken off the window; <Map> starts it again
            if self.widget.winfo_viewable():
                self.refresh()
            wait = FRAME_MS if self.moving else STILL_MS
            self.job = self.widget.after(wait, self._tick)
        except tk.TclError:
            return
        except Exception:
            self.engine._log.exception("Docking Bay UI could not draw the commander panel")
            try:
                self.job = self.widget.after(5000, self._tick)
            except tk.TclError:
                return

    @property
    def moving(self):
        return bool(self.engine.state.get("panel_motion", True))

    def on_status(self, entry):
        self.status = dict(entry or {})
        self.view_at = 0.0

    def poke(self):
        self.view_at = 0.0

    def refresh(self, force=False):
        now = time.time()
        if force or now - self.view_at >= (1 if self.view.get("law") else 0.2):
            self.view_at = now
            self.view = self._look_up()
        drawn = (self.view, self.widget.winfo_width(), self._colors(), self._message(now)[0], self.hot, self.engine._editing)
        if force or drawn != self.shown:
            self.shown = drawn
            self._draw()
        else:
            self._blink(now)
        self._draw_head(now)

    # -- what to show ----------------------------------------------------------

    def _label(self, name):
        """The text EDMC itself shows on one of its own lines."""
        widget = self.engine.edmc_widget(name)
        try:
            return str(widget.cget("text")) if widget is not None else ""
        except tk.TclError:
            return ""

    def _look_up(self):
        """Everything on the panel, from EDMC, the journal and the game's status file."""
        try:
            import monitor as monitor_mod
            mon = monitor_mod.monitor
            state = getattr(mon, "state", None) or {}
        except Exception:
            mon, state = None, {}
        flags = int(self.status.get("Flags") or 0)
        tracker = self.engine.tracker
        law = tracker.view(danger=bool(flags & IN_DANGER)) if tracker is not None and tracker.ready else None

        name = getattr(mon, "cmdr", None) or self._label("cmdr") or (law or {}).get("name") or ""
        same = law is not None and (not name or name == law["name"] or not getattr(mon, "cmdr", None))
        if not same:
            law = None
        rank = (state.get("Rank") or {}).get("Combat")
        rank = rank[0] if isinstance(rank, (list, tuple)) and rank else rank
        rank = RANKS[rank] if isinstance(rank, int) and 0 <= rank < len(RANKS) else ""

        kind = str(state.get("ShipType") or "")
        ship_type = ""
        if kind:
            ship_type = _ship_names().get(kind) or (law or {}).get("ships", {}).get(kind) or kind.replace("_", " ").title()
        ship = str(state.get("ShipName") or "").strip() or ship_type or self._label("ship")
        on_foot = bool(state.get("OnFoot"))
        suit = str((state.get("SuitCurrent") or {}).get("name") or "").lower().split("_")[0]

        system = state.get("SystemName") or (law or {}).get("system") or self._label("system")
        station = state.get("StationName") or ""
        docked = bool(state.get("IsDocked")) or bool(flags & DOCKED)
        body = str(self.status.get("BodyName") or "")
        if station and docked:
            place = "Docked at " + station
        elif flags & SUPERCRUISE:
            place = "In supercruise"
        elif station:
            place = ("On foot at " if on_foot else "At ") + station
        elif body and (flags & LANDED or on_foot):
            place = ("On foot on " if on_foot else "Landed on ") + body
        elif body:
            place = "Near " + body
        else:
            place = "On foot" if on_foot else ""

        hidden = self.engine.state.get("hidden") or []
        view = {
            "name": name, "rank": rank, "ship": ship,
            "ship_type": "On foot" if on_foot else ship_type if ship_type != ship else "",
            "suit": self._label("suit"), "portrait": SUITS.get(suit, "") if on_foot else "",
            "system": system or "", "place": place, "law": law, "fight": bool(law and law["fight"]),
            "legal": self.status.get("LegalState") or "",
            "status": "" if "status" in hidden else self._label("status"),
            "update": "update" not in hidden, "update_ready": self._update_ready(),
            "carrier": self.engine.state.get("panel_carrier") or OWN,
        }
        if law:
            view["levels"], view["tips"] = self._levels(law, view["legal"])
        return view

    @staticmethod
    def _levels(law, legal):
        def tell(who, owed):
            number = level(*owed)
            text = "%s: %s" % (who, LEVELS[number])
            if any(owed):
                text += ", " + " and ".join(
                    "%s cr %s" % (format(v, ","), word) for v, word in zip(owed, ("bounty", "in fines")) if v
                )
            return number, text

        rows = [
            tell(law["faction"] or "Local faction", law["local"]),
            tell(law["power"], law["power_owed"]) if law["power"] else (0, "No power controls this system"),
            tell("Pilots' Federation", (law["pf"], 0)),
        ]
        cargo = legal == "IllegalCargo" or law["stolen"] > 0
        people = legal == "PassengerWanted" or law["wanted_passengers"] > 0
        rows.append((int(cargo), "Illegal cargo aboard" if cargo else "No illegal cargo"))
        rows.append((int(people), "Illegal passengers aboard" if people else "No illegal passengers"))
        return tuple(r[0] for r in rows), tuple(r[1] for r in rows)

    def _update_ready(self):
        widget = self.engine.edmc_widget("update_button")
        try:
            return widget is not None and str(widget.cget("state")) != "disabled"
        except tk.TclError:
            return False

    def _cooldown(self):
        app = getattr(sys.modules.get("__main__"), "app", None)
        try:
            return min(1.0, max(0.0, (float(app.capi_query_holdoff_time) - time.time()) / 60))
        except (AttributeError, TypeError, ValueError):
            return 0.0

    # -- look ------------------------------------------------------------------

    def _colors(self):
        c = self.widget

        def rgb(name):
            return tuple(v // 257 for v in c.winfo_rgb(name))

        def mix(a, b, share):
            return "#%02x%02x%02x" % tuple(round(x * share + y * (1 - share)) for x, y in zip(a, b))

        theme = self.engine._theme_color
        try:
            back = rgb(theme("background") or c.cget("background"))
            fore = rgb(theme("foreground") or "#000000")
        except tk.TclError:
            back, fore = (240, 240, 240), (0, 0, 0)
        dark = sum(back) < 384
        red = (255, 74, 28) if dark else (200, 52, 10)
        blue = (65, 199, 255) if dark else (0, 104, 168)
        return {
            "back": mix(back, back, 1), "text": mix(fore, fore, 1), "dim": mix(fore, back, 0.73),
            "soft": mix(fore, back, 0.55), "faint": mix(fore, back, 0.24), "tint": mix(fore, back, 0.07),
            "red": mix(red, red, 1), "red_dim": mix(red, back, 0.4),
            "unlit": mix(red, back, 0.22), "blue": mix(blue, blue, 1),
            "blue_dim": mix(blue, back, 0.3), "glass": "#000000" if dark else mix(fore, back, 0.12),
            "sun": "#ffab57" if dark else "#c56a00",
        }

    def _font(self, size, bold=False, caps=False):
        size = max(9, round(size * self.scale))
        key = (size, bold, caps)
        if key not in self.fonts:
            family = (self.caps or self.body) if caps else self.body
            heavy = bold or (caps and self.caps != "Euro Caps")
            self.fonts[key] = tkfont.Font(family=family, size=-size, weight="bold" if heavy else "normal")
        return self.fonts[key]

    def _text(self, x, y, text, size, color, side="w", bold=False, caps=False, room=None, tag=""):
        """Text standing on the line y. Too long for its room: smaller first, then shortened."""
        if caps:
            text = text.upper()
        font = self._font(size, bold, caps)
        if room is not None:
            limit, smallest = room * self.scale, size * 0.72
            while size > smallest and font.measure(text) > limit:
                size -= 0.5
                font = self._font(size, bold, caps)
            if font.measure(text) > limit:
                while text and font.measure(text + "\u2026") > limit:
                    text = text[:-1]
                text += "\u2026"
        self.widget.create_text(
            x * self.scale, y * self.scale + font.metrics("descent"), text=text, font=font, fill=color,
            anchor={"w": "sw", "e": "se", "c": "s"}[side], tags=tag,
        )
        return font.measure(text) / self.scale

    def _line(self, points, color, width=1.0):
        self.widget.create_line(
            [v * self.scale for v in points], fill=color, width=max(1, round(width * self.scale))
        )

    def _box(self, x, y, wide, high, fill, outline="", tag=""):
        k = self.scale
        self.widget.create_rectangle(
            round(x * k), round(y * k), round((x + wide) * k), round((y + high) * k),
            fill=fill, outline=outline, width=1 if outline else 0, tags=tag,
        )

    def _zone(self, x, y, wide, high, what, action, tip=""):
        k = self.scale
        self.zones.append((x * k, y * k, (x + wide) * k, (y + high) * k, what, action, tip))

    # -- drawing ---------------------------------------------------------------

    def _resized(self, _event):
        width = self.widget.winfo_width()
        if width <= 1:
            return
        self.scale = max(0.5, min(width / WIDE, self.unit / 15))
        high = round(HIGH * self.scale)
        if int(self.widget.cget("height")) != high:
            self.widget.configure(height=high)
        try:
            self.refresh(force=True)
        except Exception:
            self.engine._log.exception("Docking Bay UI could not draw the commander panel")

    def _draw(self):
        c, view, p = self.widget, self.view, self._colors()
        c.delete("all")
        c.configure(background=p["back"])
        self.zones = []
        self.colors = p
        k = self.scale
        w = max(WIDE, c.winfo_width() / k) if c.winfo_width() > 1 else WIDE

        self.head_key = None
        self.head_item = c.create_image(0, 0, anchor="nw")
        self._zone(9, 3, 66, 68, "edit", self.on_edit)
        self._text(92, 25, view["name"], 23, p["text"], caps=True, room=w - 100)
        x = 93
        if view["rank"]:
            x += self._text(x, 44, view["rank"], 13.5, p["blue"], bold=True) + 7
        used = self._text(w - 8, 44, view["ship_type"], 12.5, p["dim"], "e", room=150) if view["ship_type"] else 0
        used = self._text(x, 44, view["ship"], 13.5, p["text"], bold=True, room=w - 16 - used - x)
        if view["ship"]:
            self._zone(x, 31, used, 17, "ship", lambda: self._press("ship"))
        self._text(93, 61, view["suit"], 12.5, p["dim"], room=w - 101)

        self._line((0, 77, 186, 77, 192, 71, w, 71), p["faint"], 1.5)
        self._line((0, 77, 74, 77), p["blue"], 3)
        used = self._text(8, 98, view["system"] or "No system yet", 18.5, p["text"] if view["system"] else p["dim"],
                          caps=True, room=w - 48)
        if view["system"]:
            self._zone(8, 81, used, 20, "system", lambda: self._press("system"))
            self._copy_icon(w - 18, 93, view["system"], "copy system")
        used = self._text(9, 114, view["place"], 12.5, p["dim"], room=w - 48)
        if view["place"]:
            self._zone(9, 103, used, 15, "station", lambda: self._press("station"))
        self._line((0, 121, w, 121), p["faint"])

        if view["fight"]:
            self._draw_target(w, p, view["law"]["target"])
        else:
            self._draw_law(w, p)
            self._draw_carrier(w, p)

        self._line((0, 215, w, 215), p["faint"])
        right = w - 8
        if view["update"]:
            self._button(right - 76, 76, "Update", "update", self._update, p, view["update_ready"])
            c.create_rectangle(0, 0, 0, 0, fill=p["blue"], width=0, tags="cooldown")
            self.cooldown_at = right - 76
            right -= 82
        editing = self.engine._editing
        self._button(right - 98, 98, "Done" if editing else "Edit layout", "edit", self.on_edit, p, True)
        text, color, blinks = self._message(time.time())
        self._text(8, 236, text, 12, p[color], room=right - 98 - 14, tag="blink" if blinks else "")
        self._blink(time.time())

    def _button(self, x, wide, text, what, action, p, ready):
        lit = self.hot == what and ready
        self._box(x, 220, wide, 23, p["tint"], p["blue"] if lit else p["blue_dim"])
        self._text(x + wide / 2, 236.5, text, 14.5, p["blue"] if lit else p["text"] if ready else p["soft"], "c")
        if ready:
            self._zone(x, 218, wide, 27, what, action)

    def _copy_icon(self, x, y, text, what):
        p, k = self.colors, self.scale
        color = p["text"] if self.hot == what else p["blue"]
        width = max(1, round(1.4 * k))
        c = self.widget
        c.create_line([v * k for v in (x - 3, y - 3, x - 3, y - 7, x + 6, y - 7, x + 6, y + 3, x + 3, y + 3)], fill=color, width=width)
        c.create_rectangle((x - 6) * k, (y - 3) * k, (x + 3) * k, (y + 7) * k, outline=color, fill=p["back"], width=width)
        self._zone(x - 13, y - 13, 26, 26, what, lambda: self._copy(text), "Copy " + text)

    def _draw_law(self, w, p):
        law = self.view["law"]
        self._line((0, 173, w, 173), p["faint"])
        self._text(8, 136, "PILOTS' FEDERATION BOUNTY", 10.5, p["dim"], bold=True, room=w - 220)
        if law is None:
            self._text(8, 160, "Reading journal", 17, p["dim"], caps=True, room=220)
            return
        if law["pf"]:
            self._text(8, 161, format(law["pf"], ","), 25, p["red"], caps=True, room=w - 215)
        else:
            self._text(8, 161, "None", 21, p["dim"], caps=True)
        levels, left = self.view["levels"], w - 197
        self._draw_icons(left, levels, p)
        for number, tip in enumerate(self.view["tips"]):
            self._zone(left + number * 39, 124, 39, 30, "law%d" % number, None, tip)
        word = law_word(self.view["legal"])
        if not word:  # game not running: go by what is owed
            word = "HOSTILE" if law["pf"] else "WANTED" if law["local"][0] or law["power_owed"][0] else "CLEAN"
        bad = word != "CLEAN"
        if law["loose"]:
            word = "UNCONFIRMED CRIMES" if not bad else word + " + UNCONFIRMED"
            bad = True
        self._line((left, 155, w, 155), p["red_dim"] if bad else p["faint"])
        self._text(left + 97, 168, word, 13, p["red"] if bad else p["dim"], "c", caps=True, room=192)

    def _draw_icons(self, left, levels, p):
        """All five icons as one smooth picture, made again only when they change."""
        k = self.scale
        key = (levels, k, p["red"], p["unlit"], p["back"])
        if key != self.icons_key:
            size = (round(195 * k), round(30 * k))
            image = Image.new("RGB", (size[0] * SMOOTH, size[1] * SMOOTH), p["back"])
            for number, (kind, amount) in enumerate(zip(ICONS, levels)):
                draw_law(Pen(image, k * SMOOTH, 19.5 + number * 39, 15), kind, amount, p["red"], p["unlit"])
            self.icons = ImageTk.PhotoImage(image.resize(size, Image.LANCZOS), master=self.widget)
            self.icons_key = key
        self.widget.create_image(round(left * k), round(124 * k), anchor="nw", image=self.icons)

    def _draw_carrier(self, w, p):
        carriers = (self.view["law"] or {}).get("carriers") or {}
        tabs = [(OWN, "My carrier")] if OWN in carriers or SQUADRON not in carriers else []
        if SQUADRON in carriers:
            tabs.append((SQUADRON, "Squadron carrier"))
        picked = self.view["carrier"] if self.view["carrier"] in dict(tabs) else tabs[0][0]
        x = 8
        for kind, title in tabs:
            on = kind == picked
            lit = on or self.hot == kind
            wide = self._text(x, 187, title.upper(), 10.5, p["text"] if lit else p["dim"], bold=True)
            if on:
                self._box(x, 190.5, wide * 0.42, 2.5, p["blue"])
            if len(tabs) > 1:
                self._zone(x - 4, 175, wide + 8, 19, kind, lambda k=kind: self._pick_carrier(k))
            x += wide + 18
        carrier = carriers.get(picked)
        if carrier is None:
            self._text(8, 208, "No carrier seen yet" if self.view["law"] else "", 12.5, p["dim"])
            return
        self._text(w - 8, 187, carrier["name"], 11.5, p["dim"], "e", room=w - 16 - x)
        if carrier["next"]:
            where, target = "%s in %d min" % (carrier["next"], carrier["minutes"]), carrier["next"]
            self._text(8, 208, "Jumping to " + where, 14, p["sun"], bold=True, room=w - 50)
        else:
            target = carrier["system"]
            far = "You are here" if carrier["here"] else "" if carrier["ly"] is None else "%s ly" % format(round(carrier["ly"]), ",")
            used = self._text(w - 36, 208, far, 12.5, p["blue"] if carrier["here"] else p["dim"], "e") if far else 0
            self._text(8, 208, target or "Not known yet", 14, p["text"], bold=True, room=w - 52 - used)
        if target:
            self._copy_icon(w - 18, 204, target, "copy carrier")

    def _draw_target(self, w, p, target):
        self._box(0, 125, w, 86, p["tint"])
        self._box(0, 125, 4, 86, p["red"])
        if target is None:
            self._text(14, 150, "No target", 17, p["red"], caps=True)
            self._text(14, 174, "Target your attacker to see who it is", 12.5, p["dim"], room=w - 22)
            return
        name = target["name"] or "Unknown"
        if target["stage"] < 3:
            self._text(14, 150, "Scanning" if target["stage"] < 1 else name, 17, p["red"], caps=True, room=w - 22)
            self._text(14, 174, "Bounty and power appear when the scan finishes", 12.5, p["dim"], room=w - 22)
            return
        word, bad = law_word(target["status"]), target["status"] not in ("Clean", "None", "Unknown", "Lawless", "")
        color = p["red"] if bad else p["text"] if word == "CLEAN" else p["dim"]
        if target["bounty"]:
            self._text(w - 8, 147, word, 15, color, "e", caps=True, room=150)
            used = self._text(w - 8, 170, format(target["bounty"], ","), 22, p["red"], "e", caps=True, room=190)
        else:
            used = self._text(w - 8, 154, word, 21, color, "e", caps=True, room=150)
        self._text(14, 149, name, 19, p["text"], caps=True, room=w - 22 - 160)
        x = 14
        if target["rank"]:
            x += self._text(x, 167, target["rank"], 13.5, p["blue"], bold=True) + 6
        self._text(x, 167, target["ship"], 13, p["dim"], room=max(20, w - 16 - used - x))
        x = 14
        for title, value in (("POWER", target["power"]), ("SQUADRON", target["squadron"])):
            if value:
                self._text(x, 186, title, 10.5, p["dim"], bold=True)
                self._text(x, 203, value, 13.5, p["text"], bold=True, room=200)
                x = 220

    def _message(self, now):
        """The bottom left line: text, color name and whether it blinks."""
        tip = next((z[6] for z in self.zones if z[4] == self.hot and z[6]), "")
        if self.note and now < self.note_until:
            return self.note, "blue", False
        if tip:
            return tip, "blue", False
        if self.engine._editing:
            return "Drag the bars, then press Done", "dim", False
        if self.view.get("fight"):
            return "UNDER ATTACK", "red", True
        return self.view.get("status") or "", "dim", False

    def _blink(self, now):
        c, p, k = self.widget, self.colors, self.scale
        if self.moving:
            c.itemconfigure("blink", fill=p["red"] if int(now * 2.5) % 2 else p["red_dim"])
        if self.view.get("update"):
            left = round(self.cooldown_at * k)
            wide = round(76 * k * self._cooldown())
            c.coords("cooldown", left, round(241 * k), left + wide, round(243 * k) if wide else round(241 * k))
            c.itemconfigure("cooldown", state="normal" if wide else "hidden")

    def _draw_head(self, now):
        """The portrait with its two planets, as one smooth picture."""
        p, k = self.colors, self.scale
        turning = self.moving
        clock = now - self.born + 3.2 if turning else 3.2
        editing, own = self.engine._editing, self._own_picture(round(48 * k * SMOOTH))
        lit = editing or self.hot == "edit"
        key = (clock if turning else 0, lit, editing, k, tuple(p.values()), self.view["portrait"], id(own),
               bool(self.engine.state.get("panel_white")))
        if key == self.head_key:
            return
        size = (round(84 * k), round(74 * k))
        s = k * SMOOTH
        image = Image.new("RGB", (size[0] * SMOOTH, size[1] * SMOOTH), p["back"])
        pen = Pen(image, s, 42, 36)
        pen.circle(0, 0, 33, color=p["blue_dim"], width=1)
        c20, s20 = math.cos(math.radians(-20)), math.sin(math.radians(-20))
        orbit = [(40 * math.cos(a) * c20 - 13 * math.sin(a) * s20, 40 * math.cos(a) * s20 + 13 * math.sin(a) * c20)
                 for a in (i * math.pi / 24 for i in range(49))]
        pen.line(orbit, p["blue_dim"], 1)
        planets = []
        q = clock * 0.5
        planets.append((33 * math.cos(q), 33 * math.sin(q), 3, p["blue"], math.sin(q) > 0))
        q = clock * 0.8 + 2
        x, y = 40 * math.cos(q), 13 * math.sin(q)
        planets.append((x * c20 - y * s20, x * s20 + y * c20, 3.6, p["sun"], math.sin(q) > 0))
        for x, y, r, color, front in planets:
            if not front:
                pen.circle(x, y, r, fill=color)

        box = round(48 * s)
        if own is not None:
            face = own.copy()
        else:
            white = bool(self.engine.state.get("panel_white"))
            dark = p["glass"] == "#000000"
            main, soft = (("#f2f2f2", "#8c8c8c") if dark else ("#303030", "#909090")) if white else (p["text"], p["soft"])
            face = Image.new("RGB", (box, box), p["back"])
            inside = Pen(face, s * 0.54, -5.56, -5.56)
            suit = self.view["portrait"]
            if suit:
                draw_suit(inside, suit, 0 if lit else 0.5 * math.sin(clock * 0.7), clock, main, soft, p["back"], p["blue"])
            else:
                draw_helmet(inside, 0 if lit else 0.42 * math.sin(clock * 0.55), 0 if lit else 0.08 * math.sin(clock * 0.8),
                            main, soft, p["back"], p["glass"], lit)
        mask = Image.new("L", (box, box), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, box - 1, box - 1), fill=255)
        image.paste(face, (round(18 * s), round(12 * s)), mask)
        pen.circle(0, 0, 24.8, color=p["blue"], width=1.6)
        for x, y, r, color, front in planets:
            if front:
                pen.circle(x, y, r, fill=color)
        image = image.resize(size, Image.BILINEAR if turning else Image.LANCZOS)
        if self.head is None or (self.head.width(), self.head.height()) != size:
            self.head = ImageTk.PhotoImage(image, master=self.widget)
        else:
            self.head.paste(image)
        self.head_key = key
        c = self.widget
        c.itemconfigure(self.head_item, image=self.head)
        c.delete("face")
        if lit:
            if own is not None or self.view["portrait"]:
                self._box(20, 28, 44, 16, p["back"], tag="face")
            self._text(42, 40, "Done" if editing else "Edit", 11, p["blue"], "c", caps=True, tag="face")

    def _own_picture(self, box):
        path = self.engine.state.get("panel_picture") or ""
        key = (path, box)
        if key != self.picture_key:
            self.picture_key, self.picture = key, None
            if path:
                try:
                    with Image.open(path) as source:
                        image = source.convert("RGB")
                    side = min(image.size)
                    left, top = (image.width - side) // 2, (image.height - side) // 2
                    image = image.crop((left, top, left + side, top + side))
                    self.picture = image.resize((box, box), Image.LANCZOS)
                except Exception:
                    self.engine._log.warning("Docking Bay UI could not open the portrait picture %s", path)
        return self.picture

    # -- mouse -------------------------------------------------------------------

    def _zone_at(self, event):
        for zone in reversed(self.zones):
            if zone[0] <= event.x <= zone[2] and zone[1] <= event.y <= zone[3]:
                return zone
        return None

    def _moved(self, event):
        self._point_at(self._zone_at(event))

    def _point_at(self, zone):
        what = zone[4] if zone else None
        if what == self.hot:
            return
        self.hot = what
        self.widget.configure(cursor="hand2" if zone and zone[5] else "")
        if self.view:
            self.refresh()

    def _clicked(self, event):
        zone = self._zone_at(event)
        if zone and zone[5]:
            zone[5]()

    def _say(self, text):
        self.note, self.note_until = text, time.time() + 1.8
        self.refresh()

    def _copy(self, text):
        self.widget.clipboard_clear()
        self.widget.clipboard_append(text)
        self._say("Copied " + text)

    def _pick_carrier(self, kind):
        self.engine.state["panel_carrier"] = kind
        self.engine.save()
        self.refresh(force=True)

    def _press(self, name, button=1, **where):
        """Hand a click to EDMC's own line, so its links and copy menu keep working."""
        widget = self.engine.edmc_widget(name)
        if widget is not None:
            widget.event_generate("<Button-%d>" % button, **where)

    def _menu(self, event):
        zone = self._zone_at(event)
        if zone and zone[4] in ("ship", "system", "station"):
            self._press(zone[4], 3, rootx=event.x_root, rooty=event.y_root)

    def _update(self):
        app = getattr(sys.modules.get("__main__"), "app", None)
        ask = getattr(app, "capi_request_data", None)
        if ask is not None and self._update_ready():
            ask()
            self.refresh(force=True)


def _ship_names():
    try:
        from edmc_data import ship_name_map
        return ship_name_map
    except Exception:
        return {}
