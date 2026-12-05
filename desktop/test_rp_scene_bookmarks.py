import copy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from rp_bookmarks import (create_bookmark, load_bookmarks, resolve_bookmark,
                          save_bookmarks, set_bookmark)
import rp_chat
from rp_storage import save_data


def fixture():
    return {"characters": {"Вейрион": {"description": "", "scenario": "", "memory": "",
        "messages": [{"role": "user", "content": "Идём к мосту."},
                     {"role": "assistant", "content": "Там светит 🌙 маяк."},
                     {"role": "user", "content": "Подойду ближе."}]}}}


class SceneBookmarkTests(unittest.TestCase):
    def test_exact_anchor_survives_appends_but_not_replacement_or_rewind(self):
        characters = fixture()["characters"]
        name = "Вейрион"
        mark = create_bookmark(characters, name, 1, " Ночной   мост ")
        self.assertEqual(mark.label, "Ночной мост")
        changed = copy.deepcopy(characters)
        changed[name]["messages"].append({"role": "assistant", "content": "Продолжение"})
        self.assertEqual(resolve_bookmark(changed, mark), 1)
        changed[name]["messages"][0]["content"] = "Совсем другое начало."
        self.assertIsNone(resolve_bookmark(changed, mark))
        characters[name]["messages"].pop()
        characters[name]["messages"].pop()
        self.assertIsNone(resolve_bookmark(characters, mark))

    def test_file_stores_only_metadata_and_rename_replaces_matching_anchor(self):
        characters = fixture()["characters"]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "chats.json"
            save_data(path, fixture())
            chats_before = path.read_bytes()
            mark = create_bookmark(characters, "Вейрион", 1, "Первая сцена")
            rename = create_bookmark(characters, "Вейрион", 1, "Вторая сцена")
            marks = set_bookmark(set_bookmark([], mark), rename)
            save_bookmarks(path, marks)
            self.assertEqual(load_bookmarks(path), [rename])
            file = path.with_name("scene-bookmarks.json")
            self.assertNotIn("маяк", file.read_text(encoding="utf-8"))
            self.assertEqual(path.read_bytes(), chats_before)
            file.write_bytes(b"invalid")
            self.assertEqual(load_bookmarks(path), [])
            self.assertEqual(file.read_bytes(), b"invalid")


def child(widget, cls, text=None):
    for element in widget.winfo_children():
        if isinstance(element, cls) and (text is None or element.cget("text") == text):
            return element
        result = child(element, cls, text)
        if result is not None:
            return result
    return None


@unittest.skipUnless(sys.platform == "win32", "Exercise the real Windows Tk controls")
class SceneBookmarkUITest(unittest.TestCase):
    def test_real_search_bookmark_restart_exact_jump_and_removal(self):
        with TemporaryDirectory() as directory, patch.object(
                rp_chat, "DATA", Path(directory) / "chats.json"):
            save_data(rp_chat.DATA, fixture())
            original = rp_chat.DATA.read_bytes()
            root = tk.Tk()
            try:
                app = rp_chat.App(root)
                root.withdraw()
                app.global_history_search()
                popup = child(root, tk.Toplevel)
                child(popup, tk.Entry).insert(0, "МАЯК")
                listing = child(popup, tk.Listbox)
                self.assertEqual(listing.size(), 1)
                listing.selection_set(0)
                with patch.object(rp_chat.simpledialog, "askstring", return_value="Ночная сцена"):
                    child(popup, tk.Button, "Поставить закладку").invoke()
                self.assertEqual(len(app.scene_bookmarks), 1)
            finally:
                root.destroy()

            root = tk.Tk()
            try:
                app = rp_chat.App(root)
                root.withdraw()
                child(root, tk.Button, "Закладки сцен").invoke()
                popup = child(root, tk.Toplevel)
                listing = child(popup, tk.Listbox)
                self.assertIn("Ночная сцена", listing.get(0))
                listing.selection_set(0)
                child(popup, tk.Button, "Перейти к закладке").invoke()
                start, _end = app.history.tag_ranges("jump_target")
                self.assertEqual(str(start), app._turn_positions[1])
                child(root, tk.Button, "Закладки сцен").invoke()
                popup = child(root, tk.Toplevel)
                child(popup, tk.Listbox).selection_set(0)
                child(popup, tk.Button, "Убрать закладку").invoke()
                self.assertEqual(load_bookmarks(rp_chat.DATA), [])
                self.assertEqual(rp_chat.DATA.read_bytes(), original)
            finally:
                root.destroy()
