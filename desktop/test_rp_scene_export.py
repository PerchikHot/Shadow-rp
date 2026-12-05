import copy
import sys
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import rp_chat
from rp_bookmarks import create_bookmark, save_bookmarks
from rp_scene_export import scene_text, write_scene
from rp_storage import save_data
from test_rp_scene_bookmarks import child


def story():
    return {"Вейрион": {
        "description": "СЕКРЕТ КАРТОЧКИ", "memory": "НЕ ВЫВОДИТЬ ПАМЯТЬ",
        "messages": [{"role": "user", "content": "ПРЕДЫДУЩАЯ РЕПЛИКА"},
                     {"role": "assistant", "content": "Мост 🌙"},
                     {"role": "user", "content": "Вижу маяк\nИду ближе."},
                     {"role": "assistant", "content": "ПОСЛЕДУЮЩАЯ РЕПЛИКА"}],
    }}


class SceneExportTest(unittest.TestCase):
    def test_closed_range_keeps_only_selected_turns_and_handles_reverse_order(self):
        characters = story()
        name = "Вейрион"
        a = create_bookmark(characters, name, 1, "Начало")
        b = create_bookmark(characters, name, 2, "Конец")
        snapshot = copy.deepcopy(characters)
        first, last, raw = scene_text(characters, [b, a])
        self.assertEqual((2, 3), (first, last))
        text = raw.decode("utf-8")
        self.assertIn("Мост 🌙", text)
        self.assertIn("Вижу маяк\nИду ближе.", text)
        for hidden in ("ПРЕДЫДУЩАЯ", "ПОСЛЕДУЮЩАЯ", "СЕКРЕТ", "ПАМЯТЬ"):
            self.assertNotIn(hidden, text)
        self.assertEqual(snapshot, characters)
        self.assertEqual((2, 2), scene_text(characters, [a])[:2])

    def test_rejects_stale_or_cross_character_ranges_and_caps_size(self):
        characters = story()
        characters["Эйра"] = copy.deepcopy(characters["Вейрион"])
        a = create_bookmark(characters, "Вейрион", 1, "Начало")
        b = create_bookmark(characters, "Эйра", 1, "Конец")
        with self.assertRaisesRegex(ValueError, "одной истории"):
            scene_text(characters, [a, b])
        characters["Вейрион"]["messages"][0]["content"] = "Другая ветка."
        with self.assertRaisesRegex(ValueError, "не соответствует"):
            scene_text(characters, [a])
        characters["Вейрион"]["messages"][1]["content"] = "э" * (600 * 1024)
        large = create_bookmark(characters, "Вейрион", 1, "Длинная")
        with self.assertRaisesRegex(ValueError, "больше 1 МБ"):
            scene_text(characters, [large])

    def test_no_overwrite_and_cannot_write_in_profile(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            profile = path / "profile"
            profile.mkdir()
            with self.assertRaises(ValueError):
                write_scene(profile / "export.txt", profile, b"")
            dest = path / "export.txt"
            write_scene(dest, profile, b"first")
            with self.assertRaises(FileExistsError):
                write_scene(dest, profile, b"second")
            self.assertEqual(dest.read_bytes(), b"first")


@unittest.skipUnless(sys.platform == "win32", "Exercise the real Windows Tk controls")
class SceneExportUITest(unittest.TestCase):
    def test_real_bookmarks_dialog_saves_only_the_chosen_excerpt(self):
        with TemporaryDirectory() as directory:
            home = Path(directory)
            data = home / "profile" / "chats.json"
            data.parent.mkdir()
            output = home / "scene.txt"
            characters = story()
            marks = [create_bookmark(characters, "Вейрион", i, label)
                     for i, label in ((2, "Конец"), (1, "Начало"))]
            save_data(data, {"characters": characters})
            save_bookmarks(data, marks)
            original = data.read_bytes()
            with patch.object(rp_chat, "DATA", data):
                root = tk.Tk()
                try:
                    rp_chat.App(root)
                    root.withdraw()
                    child(root, tk.Button, "Закладки сцен").invoke()
                    popup = child(root, tk.Toplevel)
                    listing = child(popup, tk.Listbox)
                    listing.selection_set(0, 1)
                    action = child(popup, tk.Button, "Сохранить отрывок (.txt)")
                    with patch.object(rp_chat.filedialog, "asksaveasfilename",
                                      return_value=""):
                        action.invoke()
                    self.assertFalse(output.exists())
                    with patch.object(rp_chat.filedialog, "asksaveasfilename",
                                      return_value=str(output)) as dialog:
                        action.invoke()
                    self.assertIn("#2–#3", dialog.call_args.kwargs["title"])
                    excerpt = output.read_text(encoding="utf-8")
                    self.assertIn("Мост 🌙", excerpt)
                    self.assertIn("Вижу маяк", excerpt)
                    self.assertNotIn("ПРЕДЫДУЩАЯ", excerpt)
                    self.assertNotIn("ПОСЛЕДУЮЩАЯ", excerpt)
                    self.assertEqual(data.read_bytes(), original)
                finally:
                    root.destroy()
