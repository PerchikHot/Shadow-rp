"""Exercise actual read-only search controls with synthetic stories on Windows."""
import copy
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import rp_chat


def children(widget):
    for child in widget.winfo_children():
        yield child
        yield from children(child)


@unittest.skipUnless(sys.platform == "win32", "Requires the CI desktop")
class StoryJumpTests(unittest.TestCase):
    def test_current_story_search_jumps_during_wait_and_does_not_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "chats.json"
            fixture = {"characters": {
                "Альфа": {"messages": [
                    {"role": "user", "content": "Старая сцена 🧭\nИ ещё одна строка 👩‍🚀"},
                    {"role": "assistant", "content": "НУЖНАЯ РЕПЛИКА"},
                    {"role": "user", "content": "Не цель"},
                ]},
                "Бета": {"messages": [{"role": "assistant", "content": "Другая история"}]},
            }}
            rp_chat.save_data(target, fixture)
            before = target.read_bytes()
            with patch.object(rp_chat, "DATA", target):
                root = tk.Tk()
                try:
                    root.withdraw()
                    app = rp_chat.App(root)
                    app._activate_character("Альфа")
                    app.refresh()
                    snapshot = copy.deepcopy(app.data)
                    app.pending = 1
                    app.history_tools()
                    dialog = next(x for x in root.winfo_children() if isinstance(x, tk.Toplevel))
                    widgets = list(children(dialog))
                    query = next(x for x in widgets if isinstance(x, tk.Entry))
                    query.insert(0, "нужная реплика")
                    listing = next(x for x in widgets if isinstance(x, tk.Listbox))
                    self.assertEqual(listing.size(), 1)
                    listing.selection_set(0)
                    go = next(x for x in widgets if isinstance(x, tk.Button)
                              and x.cget("text") == "Перейти к реплике")
                    go.invoke()
                    self.assertFalse(dialog.winfo_exists())
                    mark = app.history.index("insert")
                    self.assertIn("НУЖНАЯ РЕПЛИКА", app.history.get(mark, f"{mark} lineend"))
                    self.assertEqual(str(app.history.tag_ranges("jump_target")[0]), mark)
                    self.assertEqual(app.data, snapshot)
                    self.assertEqual(target.read_bytes(), before)
                    self.assertFalse(app._show_history_turn("Альфа", 99))
                    self.assertTrue(app._show_history_turn("Бета", 0))
                    mark = app.history.index("insert")
                    self.assertIn("Другая история", app.history.get(mark, f"{mark} lineend"))
                    self.assertEqual(target.read_bytes(), before)
                finally:
                    root.destroy()


if __name__ == "__main__":
    unittest.main()
