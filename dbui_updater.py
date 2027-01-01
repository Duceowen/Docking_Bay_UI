"""Self-update Docking Bay UI from GitHub releases.

Self-contained: no Side-Kick helpers. The check runs off the Tk thread.
Network failures stay silent and never break the plugin.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile

GITHUB_REPO = "Duceowen/Docking_Bay_UI"
LATEST_URL = "https://api.github.com/repos/%s/releases/latest" % GITHUB_REPO
USER_AGENT = "Docking-Bay-UI-updater"
ZIP_ASSET_NAME = "Docking_Bay_UI.zip"
REQUIRED_MEMBER = "load.py"
USER_FILES = ("layout.json", "commander.json", "commander.json.new")
MAX_ZIP_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 40 * 1024 * 1024
MAX_MEMBERS = 500
CHECK_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 60
POLL_MS = 200

logger = logging.getLogger("docking_bay_ui.updater")

_started = False


def plugin_logger():
    """EDMC's plugin logger when it is available, otherwise a plain logger."""
    try:
        import EDMCLogging
        return EDMCLogging.get_plugin_logger("Docking Bay UI")
    except Exception:
        return logger


def normalize_version(version):
    """Strip a leading v and surrounding space from a tag or version string."""
    text = str(version or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:].strip()
    return text


def version_key(version):
    """Numeric parts of a version, padded so 1.6 and 1.6.0 compare equal."""
    parts = [int(n) for n in re.findall(r"\d+", normalize_version(version))]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(remote, installed):
    """True when remote is a strictly newer version than installed."""
    remote_key = version_key(remote)
    installed_key = version_key(installed)
    if not any(remote_key) or not any(installed_key):
        return False
    return remote_key > installed_key


def plain_notes(body):
    """Release notes as plain text, without HTML wrappers or install steps."""
    text = str(body or "")
    text = re.sub(r"(?is)<details>.*?<summary>.*?</summary>", "", text)
    text = re.sub(r"(?is)</details>", "", text)
    text = re.sub(r"(?is)<[^>]+>", "", text)
    lines, skipping = [], False
    for line in text.splitlines():
        heading = re.match(r"#+\s+(.+?)\s*#*$", line)
        if heading:
            skipping = heading[1].lower().startswith("install")
            line = heading[1]
        stripped = line.strip()
        if stripped.lower().startswith("install:"):
            skipping = True
        if skipping:
            continue
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"^(\s*)[-*]\s+", "\\1\u2022 ", line)
        lines.append(re.sub(r"\*\*|`", "", line).rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def pick_zip_asset(release):
    """Return the release zip asset, preferring Docking_Bay_UI.zip."""
    assets = release.get("assets") if isinstance(release, dict) else None
    if not isinstance(assets, list):
        return None
    named = None
    first_zip = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        url = asset.get("browser_download_url")
        name = str(asset.get("name") or "")
        if not url or not name.lower().endswith(".zip"):
            continue
        if first_zip is None:
            first_zip = asset
        if name == ZIP_ASSET_NAME:
            named = asset
            break
    return named or first_zip


def _http_get(url, timeout):
    """GET a URL and return the response body. Raises on HTTP or network errors."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json, application/octet-stream, */*",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        status = getattr(response, "status", None) or response.getcode()
        if status is not None and int(status) >= 400:
            raise urllib.error.HTTPError(url, int(status), "HTTP error", response.headers, None)
        data = response.read(MAX_ZIP_BYTES + 1)
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError("download is larger than the updater allows")
    return data


class Update:
    """A GitHub release newer than the installed plugin."""

    def __init__(self, version, notes, download_url, plugin_dir):
        self.version = version
        self.notes = notes
        self.download_url = download_url
        self.plugin_dir = os.path.abspath(str(plugin_dir))

    def install(self, fetch=None):
        """Download the release zip and install it over the plugin folder."""
        getter = fetch or _http_get
        plugin_logger().info("Docking Bay UI update: fetching %s", self.download_url)
        payload = getter(self.download_url, DOWNLOAD_TIMEOUT)
        install_zip_bytes(payload, self.plugin_dir)
        plugin_logger().info("Docking Bay UI update %s installed", self.version)


def find_update(installed_version, plugin_dir, fetch=None):
    """Return an Update if GitHub has a newer release, else None. Blocking.

    Any failure returns None so a missing network or a rate limit cannot
    break plugin startup.
    """
    getter = fetch or _http_get
    try:
        raw = getter(LATEST_URL, CHECK_TIMEOUT)
        if isinstance(raw, bytes):
            release = json.loads(raw.decode("utf-8"))
        elif isinstance(raw, str):
            release = json.loads(raw)
        else:
            release = raw
        if not isinstance(release, dict):
            return None
        version = normalize_version(release.get("tag_name") or release.get("name") or "")
        if not is_newer(version, installed_version):
            return None
        asset = pick_zip_asset(release)
        if asset is None:
            return None
        url = asset.get("browser_download_url")
        if not url:
            return None
        notes = plain_notes(release.get("body") or "")
        return Update(version, notes, url, plugin_dir)
    except Exception as exc:
        plugin_logger().debug("Docking Bay UI update check failed: %s", exc)
        return None


def _member_name(name):
    """Normalize a zip member path to forward slashes without a leading slash."""
    text = str(name or "").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def archive_prefix(names):
    """Top-level folder shared by every member, or '' when files sit at the root."""
    cleaned = [_member_name(name) for name in names if _member_name(name)]
    if not cleaned:
        return ""
    first = cleaned[0].split("/", 1)[0]
    if not first:
        return ""
    nested = False
    for name in cleaned:
        if name == first or name == first + "/":
            nested = True
            continue
        if name.startswith(first + "/"):
            nested = True
            continue
        return ""
    if nested and any(name.startswith(first + "/") and name != first + "/" for name in cleaned):
        return first + "/"
    return ""


def _is_unsafe_member(name):
    """True when a zip member would escape the extract folder."""
    text = _member_name(name)
    parts = [part for part in text.split("/") if part and part != "."]
    if any(part == ".." for part in parts):
        return True
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return True
    return False


def _skip_member(name):
    """True for archive junk that should not land in the plugin folder."""
    text = _member_name(name)
    lowered = text.lower()
    if lowered.startswith("__macosx/") or lowered == "__macosx":
        return True
    base = os.path.basename(text.rstrip("/"))
    return base in (".ds_store", "thumbs.db")


def validate_archive(archive):
    """Raise ValueError when the zip is not a Docking Bay UI release."""
    names = archive.namelist()
    if not names:
        raise ValueError("release zip is empty")
    if len(names) > MAX_MEMBERS:
        raise ValueError("release zip has too many files")
    total = 0
    prefix = archive_prefix(names)
    found_load = False
    for info in archive.infolist():
        name = info.filename
        if _is_unsafe_member(name):
            raise ValueError("release zip has an unsafe path: %s" % name)
        if info.file_size < 0:
            raise ValueError("release zip has an invalid file size")
        total += int(info.file_size or 0)
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("release zip is too large to install")
        relative = _member_name(name)
        if prefix and relative.startswith(prefix):
            relative = relative[len(prefix):]
        if relative == REQUIRED_MEMBER:
            found_load = True
    if not found_load:
        raise ValueError("release zip does not contain load.py")
    bad = archive.testzip()
    if bad is not None:
        raise ValueError("release zip is corrupt: %s" % bad)
    return prefix


def _safe_target(base, relative):
    """Join relative onto base and reject paths that escape base."""
    root = os.path.abspath(base)
    target = os.path.abspath(os.path.join(root, relative))
    if target != root and not target.startswith(root + os.sep):
        raise ValueError("refusing to write outside the plugin folder: %s" % relative)
    return target


def _extract_archive(archive, prefix, destination):
    """Extract archive members into destination, stripping a top-level folder."""
    os.makedirs(destination, exist_ok=True)
    for info in archive.infolist():
        name = info.filename
        if _skip_member(name) or _is_unsafe_member(name):
            continue
        relative = _member_name(name)
        if prefix:
            if relative == prefix.rstrip("/") or relative == prefix:
                continue
            if not relative.startswith(prefix):
                continue
            relative = relative[len(prefix):]
        if not relative or relative.endswith("/"):
            if relative:
                os.makedirs(_safe_target(destination, relative.rstrip("/")), exist_ok=True)
            continue
        if os.path.basename(relative) in USER_FILES:
            continue
        target = _safe_target(destination, relative)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with archive.open(info, "r") as source, open(target, "wb") as handle:
            shutil.copyfileobj(source, handle)


def _copy_tree(source, destination):
    """Copy every file and folder from source into destination."""
    source = os.path.abspath(source)
    destination = os.path.abspath(destination)
    os.makedirs(destination, exist_ok=True)
    for root, dirs, files in os.walk(source):
        relative_root = os.path.relpath(root, source)
        target_root = destination if relative_root == "." else os.path.join(destination, relative_root)
        os.makedirs(target_root, exist_ok=True)
        for folder in dirs:
            os.makedirs(os.path.join(target_root, folder), exist_ok=True)
        for name in files:
            shutil.copy2(os.path.join(root, name), os.path.join(target_root, name))


def _restore_backup(plugin_dir, backup_dir):
    """Put the plugin folder back the way it was before the install."""
    plugin_dir = os.path.abspath(plugin_dir)
    backup_dir = os.path.abspath(backup_dir)
    if not os.path.isdir(backup_dir):
        return
    wanted = set()
    for root, dirs, files in os.walk(backup_dir):
        relative_root = os.path.relpath(root, backup_dir)
        for name in files:
            relative = name if relative_root == "." else os.path.join(relative_root, name)
            wanted.add(os.path.normpath(relative))
        for name in dirs:
            relative = name if relative_root == "." else os.path.join(relative_root, name)
            wanted.add(os.path.normpath(relative))
    for root, dirs, files in os.walk(plugin_dir, topdown=False):
        relative_root = os.path.relpath(root, plugin_dir)
        for name in files:
            relative = name if relative_root == "." else os.path.join(relative_root, name)
            if os.path.normpath(relative) not in wanted:
                try:
                    os.remove(os.path.join(root, name))
                except OSError:
                    pass
        if relative_root != ".":
            try:
                os.rmdir(root)
            except OSError:
                pass
    _copy_tree(backup_dir, plugin_dir)


def _preserve_user_files(backup_dir, plugin_dir, installed_relatives):
    """Copy user files from the backup back into the plugin folder."""
    backup_dir = os.path.abspath(backup_dir)
    plugin_dir = os.path.abspath(plugin_dir)
    installed = {os.path.normpath(path) for path in installed_relatives}
    for root, dirs, files in os.walk(backup_dir):
        relative_root = os.path.relpath(root, backup_dir)
        for name in files:
            relative = name if relative_root == "." else os.path.join(relative_root, name)
            relative = os.path.normpath(relative)
            base = os.path.basename(relative)
            keep = base in USER_FILES or relative not in installed
            if not keep:
                continue
            source = os.path.join(backup_dir, relative)
            target = os.path.join(plugin_dir, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)


def _installed_relatives(staging_dir):
    """Relative paths of files extracted from the release zip."""
    relatives = []
    staging_dir = os.path.abspath(staging_dir)
    for root, dirs, files in os.walk(staging_dir):
        relative_root = os.path.relpath(root, staging_dir)
        for name in files:
            relative = name if relative_root == "." else os.path.join(relative_root, name)
            relatives.append(os.path.normpath(relative))
    return relatives


def install_zip_bytes(payload, plugin_dir):
    """Validate, back up, extract, preserve user files, and roll back on failure."""
    if not payload:
        raise ValueError("release zip is empty")
    plugin_dir = os.path.abspath(str(plugin_dir))
    if not os.path.isdir(plugin_dir):
        raise ValueError("plugin folder is missing")
    work = tempfile.mkdtemp(prefix="dbui-update-")
    backup_dir = os.path.join(work, "backup")
    staging_dir = os.path.join(work, "staging")
    zip_path = os.path.join(work, "release.zip")
    try:
        with open(zip_path, "wb") as handle:
            handle.write(payload)
        if not zipfile.is_zipfile(zip_path):
            raise ValueError("download is not a zip file")
        with zipfile.ZipFile(zip_path) as archive:
            prefix = validate_archive(archive)
            _extract_archive(archive, prefix, staging_dir)
        if not os.path.isfile(os.path.join(staging_dir, REQUIRED_MEMBER)):
            raise ValueError("extracted release is missing load.py")
        _copy_tree(plugin_dir, backup_dir)
        try:
            _copy_tree(staging_dir, plugin_dir)
            _preserve_user_files(backup_dir, plugin_dir, _installed_relatives(staging_dir))
        except Exception:
            _restore_backup(plugin_dir, backup_dir)
            raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install_zip_file(zip_path, plugin_dir):
    """Install a release zip already on disk. Used by tests and install()."""
    with open(zip_path, "rb") as handle:
        payload = handle.read(MAX_ZIP_BYTES + 1)
    if len(payload) > MAX_ZIP_BYTES:
        raise ValueError("download is larger than the updater allows")
    install_zip_bytes(payload, plugin_dir)


def _run_in_background(widget, work, done):
    """Call work() on a thread, then done(result, error) on the Tk thread."""
    results = queue.Queue()

    def _worker():
        try:
            results.put((work(), None))
        except Exception as exc:
            results.put((None, exc))

    def _poll():
        try:
            if widget is not None and not widget.winfo_exists():
                return
        except Exception:
            return
        try:
            result, error = results.get_nowait()
        except queue.Empty:
            try:
                widget.after(POLL_MS, _poll)
            except Exception:
                return
            return
        try:
            done(result, error)
        except Exception:
            plugin_logger().exception("Docking Bay UI update callback failed")

    threading.Thread(target=_worker, daemon=True, name="Docking Bay UI update").start()
    try:
        widget.after(POLL_MS, _poll)
    except Exception:
        plugin_logger().debug("Docking Bay UI could not schedule the update check")


def _toplevel_of(widget):
    """The window that owns this widget, or the widget itself."""
    if widget is None:
        return None
    try:
        return widget.winfo_toplevel()
    except Exception:
        return widget


def _window_is_topmost(window) -> bool:
    if window is None:
        return False
    try:
        return bool(int(window.attributes("-topmost")))
    except Exception:
        return False


def _front_dialog_parent(launcher):
    """Raise the launcher into the topmost band and return it as the dialog parent.

    Tk message boxes follow their owner. If EDMC or another plugin window is
    always-on-top, a normal owner leaves the confirmation behind that window.
    The caller must restore the launcher with _restore_dialog_parent().
    """
    owner = _toplevel_of(launcher)
    previous = _window_is_topmost(owner)
    if owner is not None:
        try:
            owner.lift()
            owner.attributes("-topmost", True)
            owner.update_idletasks()
        except Exception:
            pass
    return owner if owner is not None else launcher, previous


def _restore_dialog_parent(owner, previous):
    if owner is None:
        return
    try:
        owner.attributes("-topmost", previous)
        owner.update_idletasks()
    except Exception:
        pass


def _raise_prompt_window(window, launcher):
    """Keep the download window in front of EDMC and any always-on-top overlay."""
    owner = _toplevel_of(launcher)
    try:
        if owner is not None and owner.winfo_viewable():
            window.transient(owner)
    except Exception:
        pass

    def _raise(_event=None):
        try:
            if not window.winfo_exists():
                return
            window.attributes("-topmost", True)
            window.lift()
            window.focus_force()
        except Exception:
            pass

    try:
        window.bind("<Map>", _raise, add="+")
        window.after_idle(_raise)
        window.after(50, _raise)
    except Exception:
        pass
    _raise()
    return window


def _when_viewable(parent, callback, tries=25):
    """Wait until EDMC's window is on screen before showing the update prompt."""
    try:
        if parent is None or not parent.winfo_exists():
            return
    except Exception:
        return
    owner = _toplevel_of(parent)
    try:
        ready = owner is not None and owner.winfo_exists() and owner.winfo_viewable()
    except Exception:
        ready = False
    if ready or tries <= 0:
        callback()
        return
    try:
        parent.after(200, lambda: _when_viewable(parent, callback, tries - 1))
    except Exception:
        callback()


def _ask_install(parent, update):
    """Show release notes and ask whether to install. False when declined."""
    import tkinter as tk
    from tkinter import messagebox

    notes = update.notes or "No release notes were published."
    message = (
        "New Docking Bay UI update available! (%s)\n"
        "If you choose to install it, EDMC will close so the new files can load.\n\n"
        "%s\n\nInstall?"
    ) % (update.version, notes)
    owner, previous = _front_dialog_parent(parent)
    try:
        return bool(messagebox.askyesno("Docking Bay UI", message, parent=owner))
    except tk.TclError:
        return False
    finally:
        _restore_dialog_parent(owner, previous)


def _show_info(parent, text):
    import tkinter as tk
    from tkinter import messagebox

    owner, previous = _front_dialog_parent(parent)
    try:
        messagebox.showinfo("Docking Bay UI", text, parent=owner)
    except tk.TclError:
        pass
    finally:
        _restore_dialog_parent(owner, previous)


def _quit_edmc(parent):
    """Ask EDMC to shut down the same way Side-Kick does."""
    try:
        parent.winfo_toplevel().event_generate("<<Quit>>")
    except Exception:
        plugin_logger().exception("Docking Bay UI could not ask EDMC to quit")


def _offer(parent, update):
    """Ask to install, then download on a worker thread."""
    if not _ask_install(parent, update):
        return

    waiting = None
    try:
        import tkinter as tk
        waiting = tk.Toplevel(parent)
        waiting.title("Docking Bay UI")
        waiting.resizable(False, False)
        tk.Label(waiting, text="Downloading and installing update, please wait…", padx=24, pady=16).pack()
        _raise_prompt_window(waiting, parent)
    except Exception:
        waiting = None

    def _installed(_result, error):
        if waiting is not None:
            try:
                waiting.destroy()
            except Exception:
                pass
        if error:
            plugin_logger().error("Docking Bay UI update failed", exc_info=error)
            _show_info(parent, "Update failed. Check the EDMC log for details.")
            return
        _show_info(parent, "Update installed. EDMC will now close.")
        _quit_edmc(parent)

    _run_in_background(parent, update.install, _installed)


def check_for_update(parent, installed_version, plugin_dir):
    """Start a silent background check and offer a newer release if one exists."""
    global _started
    if _started:
        return
    _started = True
    if parent is None or not plugin_dir:
        return

    def _checked(update, error):
        if error:
            plugin_logger().debug("Docking Bay UI update check failed: %s", error)
            return
        if update:
            def _show():
                try:
                    _offer(parent, update)
                except Exception:
                    plugin_logger().exception("Docking Bay UI could not offer the update")

            _when_viewable(parent, _show)

    try:
        _run_in_background(
            parent,
            lambda: find_update(installed_version, plugin_dir),
            _checked,
        )
    except Exception:
        plugin_logger().debug("Docking Bay UI could not start the update check")
