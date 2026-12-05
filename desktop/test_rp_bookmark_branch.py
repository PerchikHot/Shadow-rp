import copy
import sys
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import rp_chat
from rp_bookmarks import create_bookmark, save_bookmarks
from rp_history import branch_from_saved_turn
from rp_storage import load_data, save_data
from test_rp_scene_bookmarks import child


def sample():
    return {"characters": {"Проводник": {
        "description": "Показывает дорогу к маяку", "memory": "Позднее событие",
        "messages": [
            {"role": "user", "content": "Осматриваю берег."},
            {"role": "assistant", "content": "Слева горит маяк."},
            {"role": "user", "content": "Иду к причалу."},
        ],
    }}}


class BookmarkBranchTest(unittest.TestCase):
    def test_assistant_turn_and_prefix_survive_independently(self):
        source = sample()
        backup = copy.deepcopy(source)
        candidate, name = branch_from_saved_turn(source, "Проводник", 1)
        original = candidate["characters"]["Проводник"]
        branch = candidate["characters"][name]
        self.assertEqual(branch["messages"], original["messages"][:2])
        self.assertEqual(branch["messages"][-1]["role"], "assistant")
        self.assertEqual(branch["memory"], "")
        self.assertEqual(original["memory"], "Позднее событие")
        branch["messages"][0]["content"] = "Другая версия."
        self.assertEqual(original["messages"][0], backup["characters"]["Проводник"]["messages"][0])
        self.assertEqual(source, backup)


@unittest.skipUnless(sys.platform == "win32", "Exercise the real Windows Tk controls")
class BookmarkBranchUITest(unittest.TestCase):
    def test_bookmarks_can_fork_exact_saved_reply_without_touching_original_or_sending(self):
        with TemporaryDirectory() as directory:
            data = Path(directory) / "chats.json"
            save_data(data, sample())
            original = load_data(data)[0]
            marks = [create_bookmark(original["characters"], "Проводник", i, label)
                     for i, label in ((1, "Сцена у маяка"), (2, "Причал"))]
            save_bookmarks(data, marks)
            with patch.object(rp_chat, "DATA", data), patch.object(rp_chat, "generate") as generate:
                root = tk.Tk()
                try:
                    app = rp_chat.App(root)
                    root.withdraw()
                    child(root, tk.Button, "Закладки сцен").invoke()
                    popup = child(root, tk.Toplevel)
                    listing = child(popup, tk.Listbox)
                    button = child(popup, tk.Button, "Начать новую ветку отсюда")
                    listing.selection_set(0, 1)
                    with patch.object(rp_chat.messagebox, "askyesno") as confirm:
                        button.invoke()
                    confirm.assert_not_called()

                    listing.selection_clear(0, "end")
                    mark_row = next(i for i in range(listing.size())
                                    if "Сцена у маяка" in listing.get(i))
                    listing.selection_set(mark_row)
                    with patch.object(rp_chat.messagebox, "askyesno", return_value=False):
                        button.invoke()
                    self.assertEqual(load_data(data)[0], original)

                    def changed_during_confirmation(*_args, **_kwargs):
                        app.data["characters"]["Проводник"]["messages"][1]["content"] = "Старая метка."
                        return True

                    with patch.object(rp_chat.messagebox, "askyesno",
                                      side_effect=changed_during_confirmation):
                        button.invoke()
                    self.assertEqual(load_data(data)[0], original)
                    app.data = copy.deepcopy(original)
                    with patch.object(rp_chat.messagebox, "askyesno", return_value=True):
                        button.invoke()
                    stored = load_data(data)[0]
                    self.assertEqual(stored["characters"]["Проводник"],
                                     original["characters"]["Проводник"])
                    name = "Проводник (ветка 2)"
                    self.assertEqual(app.active, name)
                    self.assertEqual(len(stored["characters"][name]["messages"]), 2)
                    self.assertEqual(stored["characters"][name]["messages"][-1]["content"],
                                     "Слева горит маяк.")
                    self.assertEqual(stored["characters"][name]["memory"], "")
                    generate.assert_not_called()
                finally:
                    root.destroy()
