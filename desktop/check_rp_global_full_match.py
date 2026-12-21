"""Regression check for the Windows global-history excerpt without starting Tk."""
import ast
import sys
import unittest
from pathlib import Path
from unicodedata import normalize

ROOT = Path(__file__).resolve().parent
SOURCES = {"normalize": normalize}
def load(path, name):
    node = next(n for n in ast.parse(path.read_text(encoding="utf-8")).body
                if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), SOURCES)

def results(phrase, prefix="К"*80, suffix=" Ю"*100, query=None, role="user"):
    text = prefix + phrase + suffix
    data = {"Вейрион": {"messages": [{"role": role, "content": text}]}}
    hits = SOURCES["search_all_stories"](data, phrase if query is None else query)
    assert data["Вейрион"]["messages"][0]["content"] == text
    return hits

class GlobalSearchTest(unittest.TestCase):
    def test_entire_match(self):
        phrase = "маяк" + "ф"*130 + "печать"
        self.assertIn(phrase, results(phrase)[0][3], "complete match missing")

    def test_maximum(self):
        self.assertEqual(len(results("а"*200)[0][3]), 200)

    def test_expanding_unicode(self):
        phrase = "ß" + "ж"*129 + "я"
        self.assertIn(phrase, results(phrase, prefix="ß"*55, query="ss"+"ж"*129+"я")[0][3])

    def test_russian_filter(self):
        self.assertEqual(results("маяк", query="role:персонаж маяк"), [])
        self.assertEqual(results("маяк", query="role:игрок маяк")[0][:3], ("Вейрион", 0, "user"))

    def test_distinct_yo(self):
        self.assertEqual(results("ё", query="е", suffix=""), [])

    def test_saved_line_breaks_and_tabs_match_phrase(self):
        phrase = "серебряный\n\t   маяк\u00a0вдали"
        hits = results(phrase, prefix="Тихо. ", query="role:игрок серебряный маяк вдали")
        self.assertEqual(len(hits), 1)
        self.assertIn("серебряный маяк вдали", hits[0][3])
        self.assertEqual(results(phrase, prefix="Тихо. ", query="role:персонаж серебряный маяк вдали"), [])

    def test_query_whitespace_matches_normal_saved_phrase(self):
        hits = results("крайний мост", prefix="Фон. ", query="крайний\t  мост")
        self.assertIn("крайний мост", hits[0][3])

    def test_role_filter_does_not_consume_phrase_budget(self):
        phrase = "я" * 200
        hits = results(phrase, query="role:игрок " + phrase, prefix="", suffix="")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][3], phrase)

    def test_repeated_whitespace_does_not_consume_phrase_budget(self):
        self.assertEqual(len(results("ночной маяк", query="ночной" + " " * 220 + "маяк", prefix="")), 1)

    def test_over_limit_with_role_and_raw_cap(self):
        self.assertEqual(results("а" * 201, query="role:игрок " + "а" * 201), [])
        self.assertEqual(results("ночной маяк", query="ночной" + " " * 1024 + "маяк"), [])

    def test_over_limit(self):
        self.assertEqual(results("маяк", query="маяк"+"я"*197), [])

if __name__ == "__main__":
    path = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else ROOT / "rp_chat.py"
    load(ROOT / "rp_history.py", "parse_search_query")
    try:
        load(path, "_global_search_query")
    except StopIteration:
        pass # Baseline regression check.
    load(path, "search_all_stories")
    unittest.main()
