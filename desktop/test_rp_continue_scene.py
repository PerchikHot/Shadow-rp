"""Scene continuation should never masquerade as dialogue or consume a draft."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch

import rp_chat


class ContinueSceneTest(TestCase):
    def setUp(self):
        self.scene = [{"role": "user", "content": "Where is the bridge?"},
                      {"role": "assistant", "content": "A bell rings upstream."}]
        self.item = {"messages": self.scene, "greeting": ""}
        self.app = rp_chat.App.__new__(rp_chat.App)
        self.app.active = "Guide"
        self.app.data = {"characters": {"Guide": self.item}}
        self.app.pending = 0
        self.app._reply_workers = set()
        self.app._request_reply = Mock()
        self.app.entry = Mock()

    def test_continue_has_own_action_and_leaves_draft_and_history(self):
        original = deepcopy(self.scene)
        self.assertTrue(hasattr(self.app, "continue_scene"), "CONTINUE_ACTION_MISSING")
        self.app.continue_scene()
        self.app._request_reply.assert_called_once_with("Guide", self.item, continue_scene=True)
        self.assertEqual(self.app.entry.mock_calls, [])
        self.assertEqual(self.scene, original)

    def test_unanswered_player_turn_is_retry_only_and_pending_is_blocked(self):
        self.scene.pop()
        self.app.continue_scene()
        self.app._request_reply.assert_not_called()
        self.app.retry_last()
        self.app._request_reply.assert_called_once_with("Guide", self.item)
        self.app._request_reply.reset_mock()
        self.scene.append({"role": "assistant", "content": "The doors open."})
        self.app.pending = 1
        self.app.continue_scene()
        self.app._request_reply.assert_not_called()

    def test_greeting_can_anchor_a_scene_but_empty_card_cannot(self):
        self.scene.clear()
        self.app.continue_scene()
        self.app._request_reply.assert_not_called()
        self.item["greeting"] = "The rain starts."
        self.app.continue_scene()
        self.app._request_reply.assert_called_once_with("Guide", self.item, continue_scene=True)

    def test_transport_directive_does_not_affect_regular_replies(self):
        before = deepcopy(self.scene)
        with patch.object(rp_chat, "chat_completion", return_value="Scene text") as send:
            rp_chat.generate("http://localhost:1234/v1", "", "test", "Guide", self.scene,
                             continue_scene=True)
            continuation = send.call_args.args[3]
            rp_chat.generate("http://localhost:1234/v1", "", "test", "Guide", self.scene)
            normal = send.call_args.args[3]
            self.assertEqual(continuation[:-1], normal)
            self.assertEqual(continuation[-1], {"role": "user", "content": rp_chat.CONTINUE_SCENE})
            self.assertIn("Do not speak, decide, or act for the player", continuation[-1]["content"])
            self.assertEqual(self.scene, before)


    def test_continuation_result_saves_only_when_same_scene_is_still_current(self):
        from rp_reply_safety import can_apply_reply, card_context

        context = card_context(self.item)
        self.assertTrue(can_apply_reply(self.scene, deepcopy(self.scene), context, context,
                                        continue_scene=True))
        self.assertFalse(can_apply_reply(self.scene, deepcopy(self.scene), context, context))
        self.assertFalse(can_apply_reply(self.scene, self.scene[:-1], context, context,
                                         continue_scene=True))
        self.assertFalse(can_apply_reply(self.scene, deepcopy(self.scene), context,
                                         card_context({**self.item, "scenario": "New scene"}),
                                         continue_scene=True))
        self.assertFalse(can_apply_reply(self.scene[:-1], self.scene[:-1], context, context,
                                         continue_scene=True))
        self.assertFalse(can_apply_reply([], [], context, context, continue_scene=True))
        greeting = card_context({"greeting": "A bell rings."})
        self.assertTrue(can_apply_reply([], [], greeting, greeting, continue_scene=True))
