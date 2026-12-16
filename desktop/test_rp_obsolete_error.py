"""Obsolete provider failures must not interrupt a different scene."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import rp_chat
from rp_storage import load_data


class ImmediateWorker:
    def __init__(self, *, target, daemon):
        self.target = target

    def start(self):
        self.target()


class ObsoleteErrorTest(TestCase):
    def run_reply(self, reply, change=None):
        item = {"description": "Guide", "scenario": "The bridge", "messages": [
            {"role": "user", "content": "Where is it?"},
            {"role": "assistant", "content": "Across the water."},
        ]}
        app = rp_chat.App.__new__(rp_chat.App)
        app.active = "Guide"
        app.data = {"characters": {"Guide": item}}
        app.pending = 0
        app._reply_workers = set()
        app._active_reply_id = None
        app.button = Mock()
        app.stop_reply_button = Mock()
        app.status = Mock()
        app.refresh = Mock()
        app.entry = Mock()
        app.endpoint = Mock(get=lambda: "http://localhost:1234/v1")
        app.model = Mock(get=lambda: "fixture")
        app.key = Mock(get=lambda: "")
        callbacks = []
        app.root = SimpleNamespace(after=lambda _delay, cb: callbacks.append(cb))
        prior = deepcopy(item["messages"])

        def generate(*_args, **_kwargs):
            if isinstance(reply, Exception):
                raise reply
            return reply

        with TemporaryDirectory() as tmp, patch.object(rp_chat, "DATA", Path(tmp) / "story.json"), \
             patch.object(rp_chat.threading, "Thread", ImmediateWorker), \
             patch.object(rp_chat, "generate", side_effect=generate), \
             patch.object(rp_chat.messagebox, "showerror") as error:
            rp_chat.save(app.data)
            app.continue_scene()
            self.assertEqual(app.pending, 1)
            self.assertEqual(len(callbacks), 1)
            if change == "edit":
                item["scenario"] = "Another scene"
                rp_chat.save(app.data)
            elif change == "remove":
                app.data["characters"].pop("Guide")
                rp_chat.save(app.data)
            elif change == "switch":
                app.data["characters"]["Other"] = {"messages": []}
                app.active = "Other"
                rp_chat.save(app.data)
            before_callback = rp_chat.DATA.read_bytes()
            callbacks[0]()
            self.assertEqual(app.pending, 0)
            self.assertFalse(app._reply_workers)
            self.assertIsNone(app._active_reply_id)
            self.assertEqual(app.entry.mock_calls, [])
            status = app.status.config.call_args.kwargs["text"]
            if change == "switch":
                self.assertEqual(load_data(rp_chat.DATA)[0]["characters"]["Other"]["messages"], [])
                expected = prior if isinstance(reply, Exception) else prior + [{"role": "assistant", "content": reply}]
                self.assertEqual(load_data(rp_chat.DATA)[0]["characters"]["Guide"]["messages"], expected)
                self.assertEqual(status, "Готово", "OTHER_STORY_ERROR_VISIBLE")
                error.assert_not_called()
            elif change:
                self.assertEqual(rp_chat.DATA.read_bytes(), before_callback)
                self.assertIn("устарел", status, "STALE_PROVIDER_ERROR_INTERRUPTS_NEW_SCENE")
                error.assert_not_called()
            elif isinstance(reply, Exception):
                self.assertEqual(rp_chat.DATA.read_bytes(), before_callback)
                self.assertIn("Ошибка подключения", status)
                error.assert_called_once()
            else:
                self.assertEqual(status, "Готово")
                self.assertEqual(load_data(rp_chat.DATA)[0]["characters"]["Guide"]["messages"],
                                 prior + [{"role": "assistant", "content": reply}])
                error.assert_not_called()

    def test_edited_or_removed_scene_ignores_an_obsolete_failure(self):
        for change in ("edit", "remove"):
            with self.subTest(change=change):
                self.run_reply(OSError("Provider timed out"), change)

    def test_live_failure_can_still_be_retried(self):
        self.run_reply(OSError("Provider timed out"))

    def test_current_continuation_saves_only_assistant_turn(self):
        self.run_reply("A lantern lights up.")

    def test_inactive_story_errors_do_not_interrupt_active_story(self):
        self.run_reply(OSError("Provider timed out"), "switch")

    def test_inactive_story_success_still_saves_to_its_original_history(self):
        self.run_reply("A lantern lights up.", "switch")
