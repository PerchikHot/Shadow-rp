"""Headless tests for RP dialogue search and non-destructive rewind."""
import unittest
from rp_history import search_dialogue, rewind_to_user_turn, branch_from_user_turn
from rp_backup import validate_backup


def sample():
    return {"characters": {
        "Алиса": {"description": "Пилот", "scenario": "Космос",
                  "memory": "Старая сцена",
                  "messages": [
                      {"role": "user", "content": "Встреча у маяка"},
                      {"role": "assistant", "content": "Я помню маяк"},
                      {"role": "user", "content": "Отправляемся к звёздам"},
                      {"role": "assistant", "content": "Полетели!"}]},
        "Боб": {"description": "Друг", "messages": [
            {"role": "user", "content": "Не меняй меня"}]}}}


class HistoryTests(unittest.TestCase):
    def test_branch_from_bookmark_avoids_equivalent_existing_name(self):
        from rp_history import branch_from_saved_turn
        data = sample()
        data["characters"]["Алёна"] = data["characters"].pop("Алиса")
        previous = "АЛЕ\u0308НА (ветка 2)"
        data["characters"][previous] = {"messages": []}
        new, name = branch_from_saved_turn(data, "Алёна", 1)
        self.assertEqual(name, "Алёна (ветка 3)")
        self.assertIn(previous, new["characters"])
        self.assertEqual(len(new["characters"][name]["messages"]), 2)
        self.assertEqual(len(data["characters"]["Алёна"]["messages"]), 4)

    def test_fresh_story_rejects_equivalent_name_without_renaming_original(self):
        from rp_history import fresh_story_from_card
        data = sample()
        data["characters"]["Алёна"] = data["characters"].pop("Алиса")
        with self.assertRaisesRegex(ValueError, "Такое имя уже занято"):
            fresh_story_from_card(data, "Алёна", "АЛЕ\u0308НА")
        new, created_name = fresh_story_from_card(data, "Алёна", "Алена")
        self.assertIn("Алена", new["characters"])
        self.assertEqual(list(data["characters"]), ["Боб", "Алёна"])

    def test_long_matching_phrase_is_not_clipped_by_leading_context(self):
        term = 'Поворот ' + 'у маяка ' * 17 + 'конец'
        messages = [{'role': 'user', 'content': 'начало ' * 40 + term + ' дальше'}]
        preview = search_dialogue(messages, term)[0][2]
        self.assertIn(term, preview)
        self.assertLessEqual(len(preview), 162)

    def test_speaker_filter_accepts_whitespace_separators(self):
        messages = sample()['characters']['Алиса']['messages']
        for sep in ('\t', '\u00a0', '  '):
            with self.subTest(separator=sep):
                self.assertEqual([x[0] for x in search_dialogue(messages, 'ROLE:ИГРОК' + sep + 'МАЯК')], [0])

    def test_search_normalizes_canonically_equivalent_yo_without_editing_history(self):
        composed = "Подъём начинается"
        decomposed = "Подъе\u0308м начинается"
        dialogue = [
            {"role": "user", "content": ("Straße " * 45) + decomposed},
            {"role": "assistant", "content": composed},
            {"role": "assistant", "content": "Подъем начинается"},
        ]
        for query in ("ПОДЪЁМ", "подъе\u0308м"):
            with self.subTest(query=query):
                hits = search_dialogue(dialogue, query)
                self.assertEqual([(i, r) for i, r, _ in hits],
                                 [(1, "assistant"), (0, "user")])
                self.assertIn(composed, hits[1][2])
                self.assertLessEqual(len(hits[1][2]), 162)
        self.assertEqual([i for i, _, _ in search_dialogue(
            dialogue, "role:игрок подъём")], [0])
        self.assertTrue(dialogue[0]["content"].endswith(decomposed))

    def test_search_is_case_insensitive_recent_first_and_bounded(self):
        messages = sample()["characters"]["Алиса"]["messages"]
        self.assertEqual([x[0] for x in search_dialogue(messages, "МАЯК")], [1, 0])
        self.assertEqual([x[0] for x in search_dialogue(messages, "")], [3, 2, 1, 0])
        self.assertEqual(len(search_dialogue(messages, "", limit=2)), 2)
        self.assertEqual(search_dialogue(messages, "несуществующее"), [])

    def test_search_can_filter_speaker_without_changing_transcript(self):
        messages = sample()["characters"]["Алиса"]["messages"]
        original = [dict(item) for item in messages]
        self.assertEqual([x[0] for x in search_dialogue(messages, "role:player маяк")], [0])
        self.assertEqual([x[0] for x in search_dialogue(messages, "role:character маяк")], [1])
        self.assertEqual([x[0] for x in search_dialogue(messages, "role:игрок")], [2, 0])
        self.assertEqual([x[0] for x in search_dialogue(messages, "role:assistant")], [3, 1])
        self.assertEqual(search_dialogue(messages, "role:player несуществующее"), [])
        with self.assertRaises(ValueError):
            search_dialogue(messages, "role:admin маяк")
        self.assertEqual(messages, original)

    def test_long_scene_search_preview_contains_the_matching_event(self):
        scene = "Начало сцены. " + "тихий лес " * 30 + (
            "СИНИЙ ПОРТАЛ открылся ") + "далеко " * 40
        result = search_dialogue([{"role": "assistant", "content": scene}],
                                 "синий портал")
        self.assertEqual(len(result), 1)
        self.assertIn("СИНИЙ ПОРТАЛ", result[0][2])
        self.assertLessEqual(len(result[0][2]), 162)
        self.assertTrue(result[0][2].startswith("…"))
        self.assertTrue(result[0][2].endswith("…"))

    def test_search_preview_handles_casefold_expanding_unicode(self):
        # Each ß adds one position in casefolded text. Search previews
        # must slice the original string, not the expanded index.
        scene = ("Straße " * 100) + "СИНИЙ МАЯК" + (" конец" * 20)
        matches = search_dialogue([{"role": "assistant", "content": scene}], "синий маяк")
        self.assertEqual(len(matches), 1)
        self.assertIn("СИНИЙ МАЯК", matches[0][2])
        self.assertLessEqual(len(matches[0][2]), 162)
        self.assertEqual(len(search_dialogue([{"role": "user", "content": "Straße"}], "STRASSE")), 1)

    def test_rewind_keeps_player_turn_and_other_characters(self):
        original = sample()
        updated = rewind_to_user_turn(original, "Алиса", 2)
        self.assertEqual(len(updated["characters"]["Алиса"]["messages"]), 3)
        self.assertEqual(updated["characters"]["Алиса"]["messages"][-1]["role"], "user")
        self.assertEqual(updated["characters"]["Алиса"]["memory"], "Старая сцена")
        self.assertEqual(updated["characters"]["Боб"], validate_backup(original)["characters"]["Боб"])
        self.assertEqual(len(original["characters"]["Алиса"]["messages"]), 4)

    def test_rejects_assistant_turn_missing_character_and_last_turn(self):
        for character, index in [("Алиса", 1), ("Алиса", -1),
                                 ("Алиса", 4), ("Неизвестный", 0),
                                 ("Боб", 0), ("Алиса", True)]:
            with self.subTest(character=character, index=index):
                with self.assertRaises(ValueError):
                    rewind_to_user_turn(sample(), character, index)

    def test_branch_keeps_original_and_clears_future_pinned_memory(self):
        original = sample()
        result, name = branch_from_user_turn(original, "Алиса", 2)
        self.assertEqual(name, "Алиса (ветка 2)")
        self.assertEqual(len(result["characters"][name]["messages"]), 3)
        self.assertEqual(result["characters"][name]["messages"][-1]["role"], "user")
        self.assertEqual(result["characters"][name]["scenario"], "Космос")
        self.assertEqual(result["characters"][name]["memory"], "")
        self.assertEqual(result["characters"]["Алиса"]["memory"], "Старая сцена")
        self.assertEqual(len(result["characters"]["Алиса"]["messages"]), 4)
        self.assertEqual(original, sample())
        self.assertEqual(validate_backup(result), result)

    def test_branch_names_unique_and_invalid_turns_rejected(self):
        data = sample()
        first, first_name = branch_from_user_turn(data, "Алиса", 0)
        second, second_name = branch_from_user_turn(first, "Алиса", 2)
        self.assertNotEqual(first_name, second_name)
        self.assertIn("Алиса (ветка 3)", second["characters"])
        for character, index in (("Алиса", 1), ("Алиса", -1),
                                 ("Алиса", True), ("Боб", 0),
                                 ("Неизвестный", 0)):
            with self.subTest(character=character, index=index):
                with self.assertRaises(ValueError):
                    branch_from_user_turn(data, character, index)

    def test_rejects_invalid_search_limits_and_input(self):
        for query, limit in [("x" * 201, 50), ("a", 0), ("a", 101)]:
            with self.assertRaises(ValueError):
                search_dialogue([], query, limit)
        with self.assertRaises(ValueError):
            search_dialogue(None, "test")


if __name__ == "__main__":
    unittest.main()
