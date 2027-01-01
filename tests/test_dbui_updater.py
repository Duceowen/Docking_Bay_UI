"""Tests for the Docking Bay UI updater. Run: python3 -m unittest discover tests"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import dbui_updater  # noqa: E402


def _zip_bytes(members):
    """Build a zip from {name: bytes or str}."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in members.items():
            if isinstance(content, str):
                content = content.encode("utf-8")
            archive.writestr(name, content)
    return buffer.getvalue()


def _plugin_tree(folder, extra=None):
    """A tiny installed plugin, plus optional user files."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "load.py"), "w", encoding="utf-8") as handle:
        handle.write("old-load\n")
    with open(os.path.join(folder, "dbui_version.py"), "w", encoding="utf-8") as handle:
        handle.write('__version__ = "1.5.0"\n')
    if extra:
        for name, content in extra.items():
            path = os.path.join(folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)


class VersionTest(unittest.TestCase):
    def test_strips_leading_v_and_compares(self):
        self.assertEqual(dbui_updater.normalize_version("v1.6.0"), "1.6.0")
        self.assertEqual(dbui_updater.normalize_version("V1.3.19"), "1.3.19")
        self.assertTrue(dbui_updater.is_newer("1.6.0", "1.5.1"))
        self.assertTrue(dbui_updater.is_newer("v1.6.0", "1.5.1"))
        self.assertFalse(dbui_updater.is_newer("1.6.0", "1.6.0"))
        self.assertFalse(dbui_updater.is_newer("v1.6.0", "1.6.0"))
        self.assertFalse(dbui_updater.is_newer("1.3.19", "1.6.0"))
        self.assertFalse(dbui_updater.is_newer("v1.3.19", "1.6.0"))
        self.assertTrue(dbui_updater.is_newer("1.6", "1.5.9"))
        self.assertFalse(dbui_updater.is_newer("1.6", "1.6.0"))


class NotesTest(unittest.TestCase):
    def test_plain_text_without_install_steps(self):
        body = (
            "<details>\n<summary><b>Release notes</b></summary>\n\n"
            "Docking Bay UI 1.6.0\n\n- New panel\n\n"
            "Install: extract Docking_Bay_UI.zip into your EDMC plugins folder.\n\n"
            "</details>"
        )
        notes = dbui_updater.plain_notes(body)
        self.assertIn("Docking Bay UI 1.6.0", notes)
        self.assertIn("New panel", notes)
        self.assertNotIn("Install:", notes)
        self.assertNotIn("<details>", notes)


class FindUpdateTest(unittest.TestCase):
    def _release(self, tag, url="https://example.test/Docking_Bay_UI.zip"):
        return {
            "tag_name": tag,
            "body": "Notes for %s" % tag,
            "assets": [
                {
                    "name": "Docking_Bay_UI.zip",
                    "browser_download_url": url,
                }
            ],
        }

    def test_uses_browser_download_url_when_newer(self):
        payload = json.dumps(self._release("v1.7.0", "https://cdn.example/asset.zip")).encode("utf-8")

        def fetch(url, timeout):
            self.assertEqual(url, dbui_updater.LATEST_URL)
            return payload

        update = dbui_updater.find_update("1.6.0", "/plugins/Docking_Bay_UI", fetch=fetch)
        self.assertIsNotNone(update)
        self.assertEqual(update.version, "1.7.0")
        self.assertEqual(update.download_url, "https://cdn.example/asset.zip")

    def test_same_or_older_release_is_ignored(self):
        def fetch_same(url, timeout):
            return json.dumps(self._release("1.6.0")).encode("utf-8")

        def fetch_old(url, timeout):
            return json.dumps(self._release("v1.3.19")).encode("utf-8")

        self.assertIsNone(dbui_updater.find_update("1.6.0", "/tmp/plugin", fetch=fetch_same))
        self.assertIsNone(dbui_updater.find_update("1.6.0", "/tmp/plugin", fetch=fetch_old))

    def test_network_failure_is_silent(self):
        def fetch(url, timeout):
            raise OSError("offline")

        self.assertIsNone(dbui_updater.find_update("1.6.0", "/tmp/plugin", fetch=fetch))

    def test_rate_limit_is_silent(self):
        def fetch(url, timeout):
            raise OSError("HTTP Error 403: rate limit")

        self.assertIsNone(dbui_updater.find_update("1.6.0", "/tmp/plugin", fetch=fetch))


class ArchiveTest(unittest.TestCase):
    def test_strips_top_level_folder(self):
        names = ["Docking_Bay_UI/", "Docking_Bay_UI/load.py", "Docking_Bay_UI/dbui_version.py"]
        self.assertEqual(dbui_updater.archive_prefix(names), "Docking_Bay_UI/")

    def test_root_files_are_not_stripped(self):
        names = ["load.py", "dbui_version.py"]
        self.assertEqual(dbui_updater.archive_prefix(names), "")

    def test_zip_slip_is_rejected(self):
        payload = _zip_bytes({"Docking_Bay_UI/load.py": "ok\n", "../escape.py": "nope\n"})
        with tempfile.TemporaryDirectory() as folder:
            plugin = os.path.join(folder, "Docking_Bay_UI")
            _plugin_tree(plugin)
            with self.assertRaises(ValueError):
                dbui_updater.install_zip_bytes(payload, plugin)
            self.assertFalse(os.path.exists(os.path.join(folder, "escape.py")))
            with open(os.path.join(plugin, "load.py"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "old-load\n")


class InstallTest(unittest.TestCase):
    def test_extracts_into_running_folder_and_keeps_user_files(self):
        payload = _zip_bytes(
            {
                "Docking_Bay_UI/load.py": "new-load\n",
                "Docking_Bay_UI/dbui_version.py": '__version__ = "1.7.0"\n',
                "Docking_Bay_UI/dbui_updater.py": "updater\n",
            }
        )
        with tempfile.TemporaryDirectory() as folder:
            plugin = os.path.join(folder, "RenamedPlugin")
            _plugin_tree(
                plugin,
                extra={
                    "layout.json": '{"order":["a"]}\n',
                    "commander.json": '{"bounty":1}\n',
                    "commander.json.new": '{"bounty":2}\n',
                    "notes.txt": "keep me\n",
                },
            )
            dbui_updater.install_zip_bytes(payload, plugin)
            self.assertFalse(os.path.isdir(os.path.join(plugin, "Docking_Bay_UI")))
            with open(os.path.join(plugin, "load.py"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "new-load\n")
            with open(os.path.join(plugin, "dbui_version.py"), encoding="utf-8") as handle:
                self.assertIn("1.7.0", handle.read())
            with open(os.path.join(plugin, "layout.json"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), '{"order":["a"]}\n')
            with open(os.path.join(plugin, "commander.json"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), '{"bounty":1}\n')
            with open(os.path.join(plugin, "commander.json.new"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), '{"bounty":2}\n')
            with open(os.path.join(plugin, "notes.txt"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "keep me\n")

    def test_zip_user_files_do_not_overwrite_layout(self):
        payload = _zip_bytes(
            {
                "load.py": "new-load\n",
                "layout.json": '{"stolen":true}\n',
            }
        )
        with tempfile.TemporaryDirectory() as folder:
            plugin = os.path.join(folder, "Docking_Bay_UI")
            _plugin_tree(plugin, extra={"layout.json": '{"mine":true}\n'})
            dbui_updater.install_zip_bytes(payload, plugin)
            with open(os.path.join(plugin, "layout.json"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), '{"mine":true}\n')

    def test_failed_install_rolls_back(self):
        payload = _zip_bytes({"Docking_Bay_UI/load.py": "new-load\n"})
        with tempfile.TemporaryDirectory() as folder:
            plugin = os.path.join(folder, "Docking_Bay_UI")
            _plugin_tree(plugin, extra={"layout.json": '{"keep":true}\n'})

            original = dbui_updater._copy_tree

            def boom(source, destination):
                if os.path.abspath(destination) == os.path.abspath(plugin) and os.path.basename(source) == "staging":
                    original(source, destination)
                    raise OSError("disk full")
                return original(source, destination)

            with mock.patch.object(dbui_updater, "_copy_tree", side_effect=boom):
                with self.assertRaises(OSError):
                    dbui_updater.install_zip_bytes(payload, plugin)
            with open(os.path.join(plugin, "load.py"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "old-load\n")
            with open(os.path.join(plugin, "layout.json"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), '{"keep":true}\n')

    def test_missing_load_py_is_rejected(self):
        payload = _zip_bytes({"Docking_Bay_UI/README.md": "no plugin\n"})
        with tempfile.TemporaryDirectory() as folder:
            plugin = os.path.join(folder, "Docking_Bay_UI")
            _plugin_tree(plugin)
            with self.assertRaises(ValueError):
                dbui_updater.install_zip_bytes(payload, plugin)
            with open(os.path.join(plugin, "load.py"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "old-load\n")


class PromptStackingTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("240x120+40+40")
        self.root.update()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _wait_topmost(self, window, wanted):
        deadline = time.time() + 1
        while time.time() < deadline and dbui_updater._window_is_topmost(window) != wanted:
            window.update()
            time.sleep(0.01)
        self.assertEqual(dbui_updater._window_is_topmost(window), wanted)

    def test_dialog_parent_is_the_toplevel_and_is_restored(self):
        frame = tk.Frame(self.root)
        frame.pack()
        self.root.update()
        owner, previous = dbui_updater._front_dialog_parent(frame)
        self.assertEqual(str(owner), str(self.root))
        self.assertFalse(previous)
        self._wait_topmost(self.root, True)
        dbui_updater._restore_dialog_parent(owner, previous)
        self._wait_topmost(self.root, False)

    def test_waiting_window_is_transient_and_topmost(self):
        waiting = tk.Toplevel(self.root)
        dbui_updater._raise_prompt_window(waiting, self.root)
        self._wait_topmost(waiting, True)
        self.assertEqual(str(waiting.transient()), str(self.root))


class LiveReleaseTest(unittest.TestCase):
    def test_github_latest_is_not_newer_than_local_version(self):
        from dbui_version import __version__

        update = dbui_updater.find_update(__version__, ROOT)
        if update is None:
            # Offline or already current: both are acceptable for this check.
            latest = None
            try:
                raw = dbui_updater._http_get(dbui_updater.LATEST_URL, 10)
                latest = json.loads(raw.decode("utf-8")).get("tag_name")
            except Exception:
                self.skipTest("GitHub is unreachable")
            self.assertFalse(dbui_updater.is_newer(latest, __version__))
            return
        self.fail("local %s should not be older than GitHub latest %s" % (__version__, update.version))

    def test_older_local_version_sees_the_published_zip(self):
        update = dbui_updater.find_update("1.5.0", ROOT)
        if update is None:
            try:
                dbui_updater._http_get(dbui_updater.LATEST_URL, 10)
            except Exception:
                self.skipTest("GitHub is unreachable")
            self.fail("GitHub should offer a release newer than 1.5.0")
        self.assertTrue(update.download_url.startswith("https://"))
        self.assertIn("Docking_Bay_UI.zip", update.download_url)
        payload = dbui_updater._http_get(update.download_url, 30)
        with tempfile.TemporaryDirectory() as folder:
            plugin = os.path.join(folder, "Docking_Bay_UI")
            _plugin_tree(plugin, extra={"layout.json": '{"live":true}\n'})
            dbui_updater.install_zip_bytes(payload, plugin)
            self.assertTrue(os.path.isfile(os.path.join(plugin, "load.py")))
            self.assertFalse(os.path.isdir(os.path.join(plugin, "Docking_Bay_UI")))
            with open(os.path.join(plugin, "layout.json"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), '{"live":true}\n')
            with open(os.path.join(plugin, "dbui_version.py"), encoding="utf-8") as handle:
                self.assertIn(update.version, handle.read())


if __name__ == "__main__":
    unittest.main()
