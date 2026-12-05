import copy
import sys
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import rp_chat
from rp_history import fresh_story_from_card
from rp_storage import load_data, save_data
from test_rp_scene_bookmarks import child


def sample():
    return {"characters": {"Проводник": {
        "description": "Показывает дорогу к маяку",
        "greeting": "Добрый вечер.",
        "appearance": "Синий плащ",
        "protocol": "Короткие реплики",
        "lorebook": "маяк => работает на солнечной энергии",
        "scenario": "Прошлая глава",
        "memory": "Старые события",
        "messages": [{"role": "user", "content": "Реплика старой истории."}],
    }}}


class FreshStoryTest(unittest.TestCase):
    def test_only_reusable_fields_copy_and_names_cannot_replace_original(self):
        raw = sample()
        original = copy.deepcopy(raw)
        candidate, name = fresh_story_from_card(raw, "Проводник", "  Другая глава  ")
        self.assertEqual(name, "Другая глава")
        draft = candidate["characters"][name]
        self.assertEqual(draft, {
            "description": "Показывает дорогу к маяку", "appearance": "Синий плащ",
            "greeting": "Добрый вечер.", "protocol": "Короткие реплики",
            "lorebook": "маяк => работает на солнечной энергии",
            "scenario": "", "memory": "", "messages": [],
        })
        draft["messages"].append({"role": "user", "content": "Новая реплика."})
        self.assertEqual(candidate["characters"]["Проводник"], original["characters"]["Проводник"])
        self.assertEqual(raw, original)
        for bad in ("   ", "ПРОВОДНИК", "X" * 101, "А\nБ"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                fresh_story_from_card(raw, "Проводник", bad)


@unittest.skipUnless(sys.platform == "win32", "Exercises the real Windows Tk controls")
class FreshStoryUITest(unittest.TestCase):
    def test_local_new_story_preserves_old_draft_and_chat_even_if_save_fails(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "chats.json"
            save_data(path, sample())
            before = path.read_bytes()
            with patch.object(rp_chat, "DATA", path), patch.object(rp_chat, "generate") as remote:
                root = tk.Tk()
                try:
                    app = rp_chat.App(root)
                    root.withdraw()
                    app.entry.insert("1.0", "Черновик исходного чата.")
                    action = child(root, tk.Button, "Новая история с персонажем")
                    with patch.object(rp_chat.simpledialog, "askstring", return_value=None):
                        action.invoke()
                    self.assertEqual(path.read_bytes(), before)
                    with patch.object(rp_chat.simpledialog, "askstring", return_value="Вторая глава"):
                        with patch.object(rp_chat, "save", side_effect=OSError("read only")), \
                                patch.object(rp_chat.messagebox, "showerror") as error:
                            action.invoke()
                        error.assert_called_once()
                        self.assertEqual(path.read_bytes(), before)
                        self.assertEqual(app.active, "Проводник")
                        action.invoke()
                    self.assertEqual(app.active, "Вторая глава")
                    self.assertEqual(app.entry.get("1.0", "end-1c"), "")
                    self.assertIn("Добрый вечер.", app.history.get("1.0", "end-1c"))
                    self.assertNotIn("Реплика старой истории.", app.history.get("1.0", "end-1c"))
                    saved = load_data(path)[0]["characters"]
                    self.assertEqual(saved["Проводник"], sample()["characters"]["Проводник"])
                    self.assertEqual(saved["Вторая глава"]["messages"], [])
                    self.assertEqual(saved["Вторая глава"]["memory"], "")
                    app._activate_character("Проводник")
                    self.assertEqual(app.entry.get("1.0", "end-1c"), "Черновик исходного чата.")
                    remote.assert_not_called()
                finally:
                    root.destroy()
