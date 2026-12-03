import unittest
from unittest.mock import Mock, patch

import rp_chat


class DraftIsolationTests(unittest.TestCase):
    def setUp(self):
        # Draft tests must never write an actual desktop profile.
        remember = patch.object(rp_chat, "remember_last_character")
        remember.start()
        self.addCleanup(remember.stop)
        self.app = rp_chat.App.__new__(rp_chat.App)
        self.app.root = Mock()
        self.app.active = "Город"
        self.app.pending = 0
        self.app.data = {"characters": {
            "Город": {"messages": [{"role": "user", "content": "Старая сцена"}]},
        }}
        self.app.drafts = {}
        self.app.refresh = Mock()
        self.app.characters = Mock()
        self.app.characters.curselection.return_value = (0,)
        self.app.characters.get.return_value = "Город"
        self.entry = Mock()
        self.entry.text = "Черновик только для Города"
        self.entry.get.side_effect = lambda *_: self.entry.text
        self.entry.delete.side_effect = lambda *_: setattr(self.entry, "text", "")
        self.entry.insert.side_effect = lambda _, value: setattr(self.entry, "text", value)
        self.app.entry = self.entry

    def test_creating_character_does_not_send_previous_draft(self):
        self.app._request_reply = Mock()
        with patch.object(rp_chat, "save") as save, patch.object(
            rp_chat.simpledialog, "askstring", return_value="Лес"
        ):
            self.app.add()
            self.assertEqual(self.app.active, "Лес")
            self.app.send()
        self.assertEqual(self.entry.text, "")
        self.app._request_reply.assert_not_called()
        self.assertEqual(self.app.data["characters"]["Лес"]["messages"], [])
        self.assertEqual(self.app.data["characters"]["Город"]["messages"],
                         [{"role": "user", "content": "Старая сцена"}])
        save.assert_called_once()
        self.app.select(None)
        self.assertEqual(self.entry.text, "Черновик только для Города")
        self.assertEqual(self.entry.edit_reset.call_count, 2)

    def test_failed_add_keeps_current_composer_and_history(self):
        with patch.object(rp_chat, "save", side_effect=OSError("test I/O")), patch.object(
            rp_chat.simpledialog, "askstring", return_value="Лес"
        ), patch.object(rp_chat.messagebox, "showerror") as warning:
            self.app.add()
        warning.assert_called_once()
        self.assertEqual(self.app.active, "Город")
        self.assertNotIn("Лес", self.app.data["characters"])
        self.assertEqual(self.entry.text, "Черновик только для Города")


if __name__ == "__main__":
    unittest.main()
