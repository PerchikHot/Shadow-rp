"""Exercise desktop chat recovery without Tk windows or model providers."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import rp_chat
from rp_storage import load_data, save_data


class ChatPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.app = rp_chat.App.__new__(rp_chat.App)
        self.app.active = "Guide"
        self.app.pending = 0
        self.app._active_reply_id = None
        self.app._reply_workers = set()
        self.card = {"messages": [], "description": "", "scenario": "", "memory": ""}
        self.app.data = {"characters": {"Guide": self.card}}
        self.app.entry = Mock()
        self.app.entry.get.return_value = "At the crossroads"
        self.app.drafts = {"Guide": "At the crossroads"}
        self.app.button = Mock()
        self.app.retry_button = Mock()
        self.app.stop_reply_button = Mock()
        self.app.status = Mock()
        self.app.refresh = Mock()

    def test_invalid_message_leaves_composer_intact_without_starting_reply(self):
        self.app.entry.get.return_value = "x" * 20001
        self.app._request_reply = Mock()
        with patch.object(rp_chat.messagebox, "showerror") as error:
            self.app.send()
        self.assertEqual(self.card["messages"], [])
        self.assertIn("Guide", self.app.drafts)
        self.app.entry.delete.assert_not_called()
        self.app._request_reply.assert_not_called()
        error.assert_called_once()

    def test_retry_after_rejected_send_saves_only_corrected_turn(self):
        self.app._request_reply = Mock()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chats.json"
            with patch.object(rp_chat, "DATA", path), patch.object(rp_chat.messagebox, "showerror"):
                self.app.entry.get.return_value = "x" * 20001
                self.app.send()
                self.app.entry.get.return_value = "At the crossroads"
                self.app.send()
            self.assertEqual(load_data(path)[0]["characters"]["Guide"]["messages"],
                             [{"role": "user", "content": "At the crossroads"}])
        self.app.entry.delete.assert_called_once()
        self.app._request_reply.assert_called_once_with("Guide", self.card)

    def test_reply_save_failure_unlocks_chat_and_keeps_last_user_turn(self):
        self.card["messages"].append({"role": "user", "content": "At the crossroads"})
        self.app.root = Mock()
        self.app.root.after.side_effect = lambda _, finish: finish()
        self.app.endpoint = Mock()
        self.app.model = Mock()
        self.app.key = Mock()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chats.json"
            save_data(path, self.app.data)
            with (
                patch.object(rp_chat, "DATA", path),
                patch.object(rp_chat, "save", side_effect=OSError("disk full")) as save,
                patch.object(rp_chat, "generate", return_value="Take the left path") as generate,
                patch.object(rp_chat.threading, "Thread") as worker,
                patch.object(rp_chat.messagebox, "showerror") as error,
            ):
                worker.side_effect = lambda *, target, daemon: Mock(start=target)
                self.app.retry_last()
                self.assertEqual(self.app.pending, 0)
                self.assertEqual(self.card["messages"], load_data(path)[0]["characters"]["Guide"]["messages"])
                self.app.button.config.assert_called_with(state="normal")
                self.assertEqual(self.card["messages"][-1]["role"], "user")
                error.assert_called_once()
                save.side_effect = lambda data: save_data(path, data)
                self.app.retry_last()
                self.assertEqual(generate.call_count, 2)
                self.assertEqual(load_data(path)[0]["characters"]["Guide"]["messages"],
                                 [{"role": "user", "content": "At the crossroads"},
                                  {"role": "assistant", "content": "Take the left path"}])


    def test_abandoned_answer_does_not_save_or_change_the_new_request(self):
        self.card["messages"].append({"role": "user", "content": "At the crossroads"})
        self.app.root = Mock()
        self.app.root.after.side_effect = lambda _, callback: callback()
        self.app.endpoint, self.app.model, self.app.key = Mock(), Mock(), Mock()
        queue = []
        with (
            patch.object(rp_chat.threading, "Thread",
                         side_effect=lambda *, target, daemon: Mock(start=lambda: queue.append(target))),
            patch.object(rp_chat, "generate", side_effect=["Abandoned result", "New answer"]),
            patch.object(rp_chat, "save") as save,
            patch.object(rp_chat.messagebox, "showerror") as error,
        ):
            self.app.retry_last()
            self.app.stop_waiting()
            self.assertEqual(self.app.pending, 0)
            self.assertEqual(len(self.card["messages"]), 1)
            self.app.retry_last()
            self.assertEqual(self.app.pending, 1)
            queue[0]()
            save.assert_not_called()
            self.assertEqual(self.app.pending, 1)
            self.assertEqual(len(self.card["messages"]), 1)
            error.assert_not_called()
            queue[1]()
            save.assert_called_once()
            self.assertEqual(self.app.pending, 0)
            self.assertEqual(self.card["messages"], [
                {"role": "user", "content": "At the crossroads"},
                {"role": "assistant", "content": "New answer"},
            ])

    def test_abandoned_errors_are_silent_and_workers_stay_bounded(self):
        self.card["messages"].append({"role": "user", "content": "At the crossroads"})
        self.app.root = Mock()
        self.app.root.after.side_effect = lambda _, callback: callback()
        self.app.endpoint, self.app.model, self.app.key = Mock(), Mock(), Mock()
        queue = []
        with (
            patch.object(rp_chat.threading, "Thread",
                         side_effect=lambda *, target, daemon: Mock(start=lambda: queue.append(target))),
            patch.object(rp_chat, "generate", side_effect=TimeoutError("test timeout")),
            patch.object(rp_chat.messagebox, "showerror") as error,
        ):
            self.app.retry_last()
            self.app.stop_waiting()
            self.app.retry_last()
            self.app.stop_waiting()
            self.app.retry_last()
            self.assertEqual(len(queue), 2)
            self.app.button.config.assert_called_with(state="disabled")
            queue[0]()
            error.assert_not_called()
            self.app.retry_last()
            self.assertEqual(len(queue), 3)
            self.assertEqual(len(self.card["messages"]), 1)


if __name__ == "__main__":
    unittest.main()
