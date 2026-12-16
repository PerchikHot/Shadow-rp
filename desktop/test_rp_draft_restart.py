import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import rp_chat
import rp_storage

class DraftRestartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "chats.json"
        self.data = {"characters": {"A": {"messages": []}, "B": {"messages": []}}}
        guard = patch.object(rp_chat, "DATA", self.path)
        guard.start()
        self.addCleanup(guard.stop)

    def fresh(self, active):
        a = rp_chat.App.__new__(rp_chat.App)
        a.root = Mock()
        a.data = self.data
        a.active = active
        a._load_drafts()
        a.status = Mock()
        a.entry = Mock()
        a.entry.text = a.drafts.get(active, "")
        a.entry.get.side_effect = lambda *_: a.entry.text
        a.entry.delete.side_effect = lambda *_: setattr(a.entry, "text", "")
        a.entry.insert.side_effect = lambda _, value: setattr(a.entry, "text", value)
        return a

    def test_switch_and_restart_restore_text_without_creating_dialogue(self):
        a = self.fresh("A")
        a.entry.text = "Открываю дверь\nи слушаю.  "
        a._activate_character("B", remember=False)
        a.entry.text = "Проверяю мост"
        a._close()
        a.root.destroy.assert_called_once_with()
        b = self.fresh("B")
        self.assertEqual(b.entry.text, "Проверяю мост")
        b._activate_character("A", remember=False)
        self.assertEqual(b.entry.text, "Открываю дверь\nи слушаю.  ")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.data["characters"]["A"]["messages"], [])

    def test_cleared_draft_stays_cleared(self):
        a = self.fresh("A")
        a.entry.text = "черновик"
        a._flush_drafts()
        a.entry.text = ""
        a._flush_drafts()
        self.assertEqual(self.fresh("A").entry.text, "")

    def test_bad_sidecar_and_unknown_names_cannot_replace_history(self):
        rp_storage.save_drafts(self.path, {"A": "valid", "ghost": "unused"})
        self.assertEqual(rp_storage.load_drafts(self.path, self.data["characters"]), {"A":"valid"})
        self.path.with_name("drafts.json").write_bytes(b'{"A":42,"B":"safe"}')
        self.assertEqual(rp_storage.load_drafts(self.path, self.data["characters"]), {"B":"safe"})
        self.assertFalse(self.path.exists())


    def test_corrupt_unicode_in_one_draft_does_not_block_other_drafts(self):
        self.path.with_name("drafts.json").write_bytes(
            b'{"A":"\\ud800","B":"untouched"}')
        b = self.fresh("B")
        self.assertEqual(b.entry.text, "untouched")
        b.entry.text = "Сохраняемый черновик 🐉"
        self.assertIsNot(b._flush_drafts(), False)
        self.assertEqual(self.fresh("B").entry.text, "Сохраняемый черновик 🐉")
        self.assertEqual(self.fresh("A").entry.text, "")
