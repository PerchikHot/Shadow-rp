import unittest

from rp_memory import exchange_at, pin_last_exchange


class HistoryPinTests(unittest.TestCase):
    def test_both_sides_of_a_selected_exchange_resolve_to_that_pair(self):
        old = [{"role": "user", "content": "Маяк"}, {"role": "assistant", "content": "Карта"}]
        recent = [{"role": "user", "content": "Позднее"}, {"role": "assistant", "content": "Готово"}]
        history = old + recent
        for index in (0, 1):
            self.assertEqual(exchange_at(history, index), old)
            note = pin_last_exchange("", exchange_at(history, index))
            self.assertNotIn("Позднее", note)
        self.assertEqual(history, old + recent)

    def test_rejects_greetings_continuations_and_unanswered_turns_without_pair(self):
        dialogue = [{"role": "assistant", "content": "Вступление"},
                    {"role": "user", "content": "Игрок"},
                    {"role": "assistant", "content": "Ответ"},
                    {"role": "assistant", "content": "Развитие"},
                    {"role": "user", "content": "Без ответа"}]
        for index in (-1, 0, 3, 4, 5, True):
            with self.subTest(index=index), self.assertRaises(ValueError):
                exchange_at(dialogue, index)
        self.assertEqual(exchange_at(dialogue, 2), dialogue[1:3])
