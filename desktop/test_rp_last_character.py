"""Only the explicit character choice survives a restart, not draft text."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

import rp_chat
import rp_storage


class LastCharacterTests(unittest.TestCase):
    def setUp(self):
        self.data = {"characters": {
            "Город": {"messages": [{"role": "user", "content": "Первая история"}]},
            "Лес": {"messages": [{"role": "user", "content": "Вторая история"}]},
        }}

    def start(self):
        with patch.object(rp_chat, "tk", MagicMock()) as tk_widgets, patch.object(
            rp_chat, "scrolledtext", MagicMock()
        ), patch.object(rp_chat, "load_data", return_value=(self.data, False)):
            tk_widgets.StringVar.return_value.get.return_value = ""
            return rp_chat.App(MagicMock())

    def test_explicit_choice_is_reopened_over_normal_restart(self):
        # Keep even the restart test in an isolated in-memory filesystem.
        files = {}
        selected_path = Path("/isolated/shadow-rp-selection.json")
        data_path = Mock()
        data_path.with_name.return_value = selected_path
        data_path.parent = Mock()

        def read(p, *_):
            if p not in files:
                raise FileNotFoundError(p)
            return io.BytesIO(files[p])

        with patch.object(rp_chat, "DATA", data_path), patch.object(
            rp_storage.Path, "open", read
        ), patch.object(rp_storage.Path, "mkdir"), patch.object(
            rp_storage, "_atomic_write", side_effect=lambda path, value: files.update({path: value})
        ):
            first = self.start()
            self.assertEqual(first.active, "Город")
            first.entry.get.return_value = "Не сохранять черновик"
            first.characters.curselection.return_value = (1,)
            first.characters.get.return_value = "Лес"
            first.select(None)
            self.assertEqual(self.start().active, "Лес")
        self.assertEqual(set(files), {selected_path})
        self.assertEqual(json.loads(files[selected_path]), "Лес")
        self.assertEqual(self.data["characters"]["Город"]["messages"][0]["content"], "Первая история")
        self.assertEqual(self.data["characters"]["Лес"]["messages"][0]["content"], "Вторая история")

    def test_bad_or_missing_selection_falls_back_without_rewriting_history(self):
        with tempfile.TemporaryDirectory() as directory:
            main = Path(directory) / "chats.json"
            prefs = Path(directory) / "last-character.json"
            main.write_bytes(b"untouched test data")
            with patch.object(rp_chat, "DATA", main):
                self.assertEqual(self.start().active, "Город")
                for bad_value in (b"\xff", b"[]", b'{"missing":true}', b'"missing"', b" " * 2048):
                    prefs.write_bytes(bad_value)
                    self.assertEqual(self.start().active, "Город")
                self.assertEqual(main.read_bytes(), b"untouched test data")
                rp_storage.remember_last_character(main, "Лес")
                self.assertEqual(prefs.read_text(encoding="utf-8"), '"Лес"')
                self.assertEqual(self.start().active, "Лес")
                self.data["characters"].pop("Лес")
                self.assertEqual(self.start().active, "Город")
                self.data["characters"].clear()
                self.assertIsNone(self.start().active)

    def test_active_chat_redraw_keeps_old_text_visible_but_follows_at_the_end(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            rp_chat, "DATA", Path(directory) / "chats.json"
        ):
            app = self.start()
            app.history.yview.return_value = (0.20, 0.40)
            app.history.index.return_value = "23.4"
            self.data["characters"]["Город"]["messages"].append(
                {"role": "assistant", "content": "Новая реплика"})
            app.history.see.reset_mock()
            app.refresh()
            top_queries = [call for call in app.history.index.call_args_list if call.args == ("@0,0",)]
            self.assertEqual(len(top_queries), 1)
            app.history.yview.assert_called_with("23.4")
            app.history.see.assert_not_called()

            app.history.yview.return_value = (0.70, 1.0)
            app.refresh()
            app.history.see.assert_called_once_with("end")

            app.history.see.reset_mock()
            app.history.index.reset_mock()
            app.history.yview.return_value = (0.1, 0.2)
            app._activate_character("Лес", remember=False)
            app.refresh()
            self.assertFalse(any(call.args == ("@0,0",)
                                 for call in app.history.index.call_args_list))
            app.history.see.assert_called_once_with("end")

    def test_write_failure_does_not_prevent_switching(self):
        with patch.object(rp_chat, "DATA", Path("/isolated/chats.json")), patch.object(
            rp_storage.Path, "open", side_effect=OSError("test read error")
        ), patch.object(rp_storage.Path, "mkdir"), patch.object(
            rp_storage, "_atomic_write", side_effect=OSError("test write error")
        ):
            app = self.start()
            app.entry.get.return_value = "Черновик Города"
            app.characters.curselection.return_value = (1,)
            app.characters.get.return_value = "Лес"
            app.select(None)
        self.assertEqual(app.active, "Лес")
        self.assertEqual(app.drafts["Город"], "Черновик Города")


if __name__ == "__main__":
    unittest.main()
