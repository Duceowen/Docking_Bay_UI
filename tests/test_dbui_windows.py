"""Stacking helpers for Docking Bay UI windows. Run: python3 -m unittest discover tests"""

from __future__ import annotations

import os
import sys
import time
import tkinter as tk
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import dbui_windows  # noqa: E402


class WindowStackingTest(unittest.TestCase):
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
        while time.time() < deadline and dbui_windows.window_is_topmost(window) != wanted:
            window.update()
            time.sleep(0.01)
        self.assertEqual(dbui_windows.window_is_topmost(window), wanted)

    def test_child_does_not_inherit_topmost(self):
        self.root.attributes("-topmost", True)
        self._wait_topmost(self.root, True)
        child = tk.Toplevel(self.root)
        child.update()
        self.assertTrue(dbui_windows.window_is_topmost(self.root))
        self.assertFalse(dbui_windows.window_is_topmost(child))

    def test_raise_owned_window_is_transient_and_topmost(self):
        self.root.attributes("-topmost", True)
        self._wait_topmost(self.root, True)
        child = tk.Toplevel(self.root)
        child.geometry("160x80+60+60")
        dbui_windows.raise_owned_window(child, self.root)
        self._wait_topmost(child, True)
        self.assertEqual(str(child.transient()), str(self.root))

    def test_front_dialog_parent_restores_launcher_topmost(self):
        self.assertFalse(dbui_windows.window_is_topmost(self.root))
        with dbui_windows.front_dialog_parent(self.root) as owner:
            self.assertIs(owner, self.root)
            self._wait_topmost(self.root, True)
        self._wait_topmost(self.root, False)

    def test_front_dialog_parent_keeps_an_already_topmost_launcher(self):
        self.root.attributes("-topmost", True)
        self._wait_topmost(self.root, True)
        with dbui_windows.front_dialog_parent(self.root):
            self.assertTrue(dbui_windows.window_is_topmost(self.root))
        self._wait_topmost(self.root, True)


if __name__ == "__main__":
    unittest.main()
