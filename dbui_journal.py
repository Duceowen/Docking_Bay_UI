"""Docking Bay UI - what the commander panel knows.

Follows the game's journal files on a background thread and keeps track of
bounties, fines, carriers and the current target. It only reads the journal.

The game never writes a running total of what a commander owes, so this adds up
the crimes since the Law & Disorder update. The total and the place reached in
the journal are kept in commander.json, so a restart only reads what is new.
"""

from __future__ import annotations

import calendar
import copy
import json
import logging
import math
import os
import re
import threading
import time

logger = logging.getLogger("docking_bay_ui.journal")

CACHE = "commander.json"
CACHE_VERSION = 1
FIRST_DAY = "2026-12-09"  # Law & Disorder: crimes before this follow other rules
_NAME = re.compile(r"Journal\.(\d{4}-\d\d-\d\d)T\d+\.\d+\.log")
_EVENT = re.compile(rb'"event"\s*:\s*"(\w+)"')

ATTACK_SECONDS = 120  # how long one hit counts as being under attack
DANGER_SECONDS = 600  # and with the game's own "in danger" light still on
MAX_PLACES = 4000

OWN, SQUADRON = "FleetCarrier", "SquadronCarrier"

LEVELS = ("clean", "fines only", "low", "medium", "high", "extreme")


def level(bounty, fine=0):
    """The game's crime level, 0 to 5, for one faction, power or the Pilots' Federation.

    The game shares the level only when a bounty is paid off. These limits fit
    every payoff seen so far.
    """
    if bounty <= 0:
        return 1 if fine > 0 else 0
    for number, limit in ((2, 500_000), (3, 10_000_000), (4, 40_000_000)):
        if bounty < limit:
            return number
    return 5


def when(stamp):
    try:
        return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return 0


def _blank_commander():
    return {"pf": 0, "owed": {}, "loose": {}, "carriers": {}}


def _blank():
    return {
        "version": CACHE_VERSION, "folder": "", "file": "", "offset": 0,
        "name": "", "commanders": {}, "places": {},
        "system": "", "station": "", "faction": "", "power": "", "ships": {},
        "stolen": 0, "wanted_passengers": 0,
        "target": None, "attacked": 0,
    }


class Ledger:
    """Turns journal events into the numbers on the panel. No files, no threads."""

    def __init__(self, data=None):
        self.data = data or _blank()

    @property
    def me(self):
        return self.data["commanders"].setdefault(self.data["name"], _blank_commander())

    def feed(self, entry):
        handler = getattr(self, "on_" + str(entry.get("event")), None)
        if handler is not None:
            handler(entry)

    # -- who and where ----------------------------------------------------

    def on_Commander(self, e):
        self.data["name"] = e.get("Name") or ""

    def on_LoadGame(self, e):
        self.data["name"] = e.get("Commander") or self.data["name"]
        self._ship_name(e)
        self._calm()
        self.data["stolen"] = self.data["wanted_passengers"] = 0

    def on_Loadout(self, e):
        self._ship_name(e)

    def _ship_name(self, e):
        if e.get("Ship") and e.get("Ship_Localised"):
            self.data["ships"][e["Ship"].lower()] = e["Ship_Localised"]

    def on_Location(self, e):
        self._arrive(e)

    def on_FSDJump(self, e):
        self._calm()
        self._arrive(e)

    def on_CarrierJump(self, e):
        self._arrive(e)
        for carrier in self.me["carriers"].values():
            if carrier.get("id") and carrier["id"] == e.get("MarketID"):
                carrier.update(system=e.get("StarSystem", ""), next="", leaves=0)

    def _arrive(self, e):
        data = self.data
        data["system"] = e.get("StarSystem") or ""
        data["station"] = (e.get("StationName") or "") if e.get("Docked") else ""
        faction = e.get("SystemFaction")
        data["faction"] = (faction.get("Name") or "") if isinstance(faction, dict) else ""
        data["power"] = e.get("ControllingPower") or ""
        spot = e.get("StarPos")
        if data["system"] and isinstance(spot, list) and len(spot) == 3:
            places = data["places"]
            places.pop(data["system"], None)
            places[data["system"]] = [round(v, 2) for v in spot]
            while len(places) > MAX_PLACES:
                del places[next(iter(places))]

    def on_Docked(self, e):
        self.data["station"] = e.get("StationName") or ""
        self._calm()

    def on_Undocked(self, _e):
        self.data["station"] = ""

    def on_SupercruiseEntry(self, _e):
        self._calm()

    def on_Shutdown(self, _e):
        self._calm()

    def _calm(self):
        """Away from the fight. Crimes nobody scanned are forgotten there."""
        self.data["target"] = None
        self.data["attacked"] = 0
        self.me["loose"] = {}

    # -- the law ----------------------------------------------------------

    def _add(self, book, place, bounty, fine):
        owed = book.setdefault("%s|%s" % (place.get("Type"), place.get("Name")), [0, 0])
        owed[0] += int(bounty or 0)
        owed[1] += int(fine or 0)

    def on_CommitCrime(self, e):
        for place in e.get("Jurisdictions") or []:
            bounty, fine = place.get("Bounty"), place.get("Fine")
            if place.get("Type") == "PilotsFederation":
                self.me["pf"] += int(bounty or 0)
            else:
                self._add(self.me["owed" if place.get("Confirmed") else "loose"], place, bounty, fine)

    def on_CrimeConfirm(self, e):
        for place in e.get("Jurisdictions") or []:
            if place.get("Type") == "PilotsFederation":
                continue
            self._add(self.me["owed"], place, place.get("ConfirmedBounty"), place.get("ConfirmedFine"))
            self.me["loose"].pop("%s|%s" % (place.get("Type"), place.get("Name")), None)

    def on_CrimeBountyPayoff(self, e):
        for place in e.get("Jurisdictions") or []:
            if place.get("Type") == "PilotsFederation":
                self.me["pf"] = 0
            else:
                self.me["owed"].pop("%s|%s" % (place.get("Type"), place.get("Name")), None)

    def on_Died(self, _e):
        self._calm()
        self.me["pf"] = 0
        self.me["owed"] = {}

    def on_Cargo(self, e):
        if e.get("Vessel", "Ship") == "Ship" and (e.get("Inventory") is not None):
            self.data["stolen"] = sum(int(i.get("Stolen") or 0) for i in e["Inventory"])

    def on_Passengers(self, e):
        self.data["wanted_passengers"] = sum(
            int(p.get("Count") or 0) for p in e.get("Manifest") or [] if p.get("Wanted")
        )

    # -- carriers ---------------------------------------------------------

    def _carrier(self, e):
        kind = SQUADRON if e.get("CarrierType") == SQUADRON else OWN
        carrier = self.me["carriers"].setdefault(
            kind, {"id": 0, "name": "", "system": "", "next": "", "leaves": 0}
        )
        if e.get("CarrierID") and e["CarrierID"] != carrier["id"]:
            carrier.update(id=e["CarrierID"], name="")
        return carrier

    def on_CarrierLocation(self, e):
        self._carrier(e).update(system=e.get("StarSystem") or "", next="", leaves=0)

    def on_CarrierJumpRequest(self, e):
        self._carrier(e).update(next=e.get("SystemName") or "", leaves=when(e.get("DepartureTime")))

    def on_CarrierJumpCancelled(self, e):
        self._carrier(e).update(next="", leaves=0)

    def on_CarrierStats(self, e):
        self._carrier(e)["name"] = e.get("Name") or ""

    def on_CarrierNameChanged(self, e):
        self._carrier(e)["name"] = e.get("Name") or ""

    # -- fights -----------------------------------------------------------

    def on_UnderAttack(self, e):
        if e.get("Target") == "You":
            self.data["attacked"] = when(e.get("timestamp"))

    def on_ShipTargeted(self, e):
        if not e.get("TargetLocked"):
            self.data["target"] = None
            return
        amount = int(e.get("GlobalBounty") or e.get("Bounty") or 0)
        if not amount:
            amount = int(e.get("LocalUnconfirmedFactionBounty") or 0) + int(
                e.get("LocalUnconfirmedPowerBounty") or 0
            )
        self.data["target"] = {
            "stage": int(e.get("ScanStage") or 0),
            "name": e.get("PilotName_Localised") or e.get("PilotName") or "",
            "rank": e.get("PilotRank") or "",
            "ship": e.get("Ship_Localised") or str(e.get("Ship") or "").replace("_", " ").title(),
            "status": e.get("LegalStatus") or "",
            "bounty": amount,
            "power": e.get("Power") or "",
            "squadron": e.get("SquadronID") or "",
        }

    # -- what the panel shows ----------------------------------------------

    def view(self, now=None, danger=False):
        now = time.time() if now is None else now
        data, me = self.data, copy.deepcopy(self.me)
        local = me["owed"].get("Faction|" + data["faction"], [0, 0]) if data["faction"] else [0, 0]
        power = me["owed"].get("Power|" + data["power"], [0, 0]) if data["power"] else [0, 0]
        carriers = {}
        here = data["places"].get(data["system"])
        for kind, carrier in me["carriers"].items():
            system, coming, left = carrier["system"], "", 0
            if carrier["next"]:
                left = carrier["leaves"] - now
                if left > 0:
                    coming = carrier["next"]
                else:
                    system = carrier["next"]  # it has gone; the game confirms this at the next login
            spot = data["places"].get(system)
            carriers[kind] = {
                "name": carrier["name"], "system": system, "next": coming,
                "minutes": max(1, math.ceil(left / 60)) if coming else 0,
                "here": bool(system) and system == data["system"],
                "ly": math.dist(here, spot) if here and spot else None,
            }
        since = now - data["attacked"] if data["attacked"] else None
        return {
            "name": data["name"], "system": data["system"], "station": data["station"],
            "faction": data["faction"], "power": data["power"],
            "pf": me["pf"], "local": local, "power_owed": power,
            "loose": sum(b + f for b, f in me["loose"].values()),
            "stolen": data["stolen"], "wanted_passengers": data["wanted_passengers"],
            "carriers": carriers, "ships": dict(data["ships"]),
            "fight": since is not None and since < (DANGER_SECONDS if danger else ATTACK_SECONDS),
            "target": dict(data["target"]) if data["target"] else None,
        }


# Skipping every other line keeps the first read short.
_WANTED = {name[3:].encode() for name in dir(Ledger) if name.startswith("on_")} | {b"Fileheader"}


class Follower:
    """Reads the journal files on its own thread, each time EDMC reports something new."""

    def __init__(self, plugin_dir, folder, log=logger):
        self.path = os.path.join(str(plugin_dir), CACHE)
        self.folder = str(folder or "")
        self.log = log
        self.ready = False
        self.changes = 0
        self._lock = threading.Lock()
        self._news = threading.Event()
        self._stopping = False
        self._ledger = Ledger(self._load())
        self._skip = False  # inside a journal of the old Horizons 3.8 game
        self._thread = threading.Thread(target=self._run, name="Docking Bay journal", daemon=True)
        self._thread.start()
        self._news.set()

    def poke(self):
        self._news.set()

    def view(self, danger=False):
        with self._lock:
            return self._ledger.view(danger=danger)

    def stop(self):
        self._stopping = True
        self._news.set()
        self._thread.join(2)

    def _run(self):
        while True:
            self._news.wait()
            self._news.clear()
            if self._stopping:
                break
            try:
                self.read_new()
                if not self.ready:
                    self._save()
            except Exception:
                self.log.exception("Docking Bay UI could not read the journal")
            self.ready = True
            self.changes += 1
        self._save()

    def read_new(self):
        data = self._ledger.data
        for name in self._files(data["file"]):
            if self._stopping:
                return
            if name != data["file"]:
                with self._lock:
                    data["file"], data["offset"] = name, 0
                self._skip = False
            with open(os.path.join(self.folder, name), "rb") as handle:
                handle.seek(data["offset"])
                chunk = handle.read()
            whole = chunk[: chunk.rfind(b"\n") + 1]
            if not whole:
                continue
            entries = []
            for line in whole.splitlines():
                found = _EVENT.search(line)
                if found is None or found.group(1) not in _WANTED:
                    continue
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    continue
            with self._lock:
                for entry in entries:
                    if entry.get("event") == "Fileheader":
                        self._skip = str(entry.get("gameversion", "")).startswith("3.")
                    elif not self._skip:
                        if entry.get("event") == "Cargo" and "Inventory" not in entry:
                            entry = self._cargo_file(entry)
                        try:
                            self._ledger.feed(entry)
                        except Exception:
                            self.log.exception("Docking Bay UI could not use a journal entry")
                data["offset"] += len(whole)

    def _cargo_file(self, entry):
        """The game writes most cargo lists to their own file, holding only the latest."""
        try:
            with open(os.path.join(self.folder, "Cargo.json"), encoding="utf-8") as handle:
                latest = json.load(handle)
            if latest.get("timestamp") == entry.get("timestamp"):
                return latest
        except (OSError, ValueError):
            pass
        return entry

    def _files(self, after):
        """Journals from the one last read onwards, oldest first."""
        try:
            names = sorted(n for n in os.listdir(self.folder) if _NAME.fullmatch(n))
        except OSError:
            return []
        if after:
            return [n for n in names if n >= after]
        recent = [n for n in names if _NAME.fullmatch(n).group(1) >= FIRST_DAY]
        return recent or names[-3:]

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return None
        blank = _blank()
        if (
            not isinstance(data, dict) or data.get("version") != CACHE_VERSION
            or data.get("folder") != self.folder
            or any(type(data.get(key)) is not type(value) for key, value in blank.items() if key != "target")
            or not os.path.isfile(os.path.join(self.folder, data["file"] or "-"))
        ):
            return None
        data["target"] = None
        return data

    def _save(self):
        with self._lock:
            self._ledger.data["folder"] = self.folder
            text = json.dumps(self._ledger.data)
        try:
            with open(self.path + ".new", "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(self.path + ".new", self.path)
        except OSError:
            self.log.exception("Docking Bay UI could not save %s", CACHE)
